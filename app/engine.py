import json,math,re,threading,time
from collections import Counter
from .documents import blank_image,crop_png,ingest
from .visuals import plan_visuals,crop_bundle,elements_from_analysis,area,VISION_VERSION
from .quality import validate_notes,local_review,review_payload
from .providers import Gateway,Blocked,RequestNotSent,ProviderFailure,PROMPT_VERSION
from .control import Cancelled,check_job,UNAVAILABLE
from .lifecycle import process_deletions,finalize_cancellations
from .blanks import with_blank_answers
from .store import dumps,digest,uid,find_saved_job

TERMINAL=('complete','no_notes','needs_review','deleted')
PIPELINE_VERSION='2026-09-26.original-notes.3'

def task_settings(cfg,kind):
    cfg=dict(cfg)
    models=cfg.pop('subscription_task_models',{})
    if cfg.get('provider')=='chatgpt' and models.get(kind):
        cfg.update(dict.fromkeys(('screen_model','detail_model','review_model'),models[kind]))
    return cfg

def grams(text):
    terms=[]
    for word in re.findall(r'[a-zA-Z0-9_]+|[가-힣]+',text.lower()):
        terms.append(word)
        if re.search('[가-힣]',word):terms.extend(word[i:i+2] for i in range(len(word)-1))
    return Counter(terms)

def candidates_for(page_text,segments,preceding=None,limit=6):
    q=grams(page_text);df=Counter(t for s in segments for t in set(grams(s['text'])));ranked=[];n=len(segments)
    for s in segments:
        terms=grams(s['text'])
        score=sum(min(3,q[t])*math.log(1+(n+1)/(df[t]+1))*min(2,terms[t]) for t in q if t in terms)/math.sqrt(max(1,sum(terms.values())))
        if score<=0:continue
        if preceding and s['file_id']==preceding['file_id'] and preceding['ordinal']<=s['ordinal']<=preceding['ordinal']+2:score+=.5
        ranked.append((score,s))
    ranked.sort(key=lambda p:p[0],reverse=True)
    return [s for score,s in ranked[:limit]]

def useful_lines(data):
    return [r for r in data['lines'] if not (r['bbox'][1]>.91 and (re.search(r'Univ|Department|copyright|대학교',r['text'],re.I) or r['text'].strip().isdigit()))]

class Pipeline:
    def __init__(self,store,gateway=None):
        self.store=store;self.gateway=gateway or Gateway(store);self.stop=threading.Event()

    def check(self,job):
        if self.stop.is_set():raise Cancelled('서버 종료 요청')
        self.store.check_job(job['id'])

    def step(self,job,page_id,stage,function):
        self.check(job)
        with self.store.connect(True) as c:
            check_job(c,job['id'])
            old=c.execute('SELECT * FROM steps WHERE job_id=? AND page_id=? AND stage=?',(job['id'],page_id,stage)).fetchone()
            if old and old['status']=='complete':return json.loads(old['value'])
            attempts=old['attempts'] if old else 0;cfg=json.loads(job['config'])
            if attempts>=cfg['max_attempts']:raise Blocked(f"{stage}: 최대 {cfg['max_attempts']}회 시도 후 중단했습니다. 마지막 원인: {old['error'] or '응답 검증 실패'}")
            c.execute("UPDATE units SET stage=?,status='running' WHERE job_id=? AND page_id=?",(stage,job['id'],page_id))
            c.execute("INSERT INTO steps(job_id,page_id,stage,status,attempts) VALUES(?,?,?,'running',?) ON CONFLICT(job_id,page_id,stage) DO UPDATE SET status='running',attempts=excluded.attempts,error=NULL",(job['id'],page_id,stage,attempts+1))
        try:value=function()
        except Cancelled:
            self.store.execute("UPDATE steps SET status='cancelled',attempts=MAX(0,attempts-1),error='중단 요청' WHERE job_id=? AND page_id=? AND stage=?",(job['id'],page_id,stage));raise
        except RequestNotSent as e:
            self.store.execute("UPDATE steps SET status='failed',attempts=MAX(0,attempts-1),error=? WHERE job_id=? AND page_id=? AND stage=?",(str(e)[:500],job['id'],page_id,stage));raise
        except Exception as e:
            message=str(e)[:500] if isinstance(e,(Blocked,ProviderFailure,ValueError)) else type(e).__name__+': 로컬 처리 실패'
            self.store.execute("UPDATE steps SET status='failed',error=? WHERE job_id=? AND page_id=? AND stage=?",(message,job['id'],page_id,stage));raise
        # A response received after cancel can preserve this checkpoint/receipt;
        # it cannot schedule the following step or resurrect the job status.
        self.store.execute("UPDATE steps SET status='complete',value=?,error=NULL WHERE job_id=? AND page_id=? AND stage=?",(dumps(value),job['id'],page_id,stage))
        return value

    def analyze_visuals(self,job,page,data):
        if page['visual_mode']=='exclude':return [{'excluded':True,'reason':'사용자 시각 분석 제외'}]
        file=self.store.one('SELECT * FROM files WHERE id=?',(page['file_id'],))
        if page['visual_mode']=='include' and not data['visuals']:
            data['visuals']=[{'id':page['id']+':manual','kind':'page','bbox':[0,0,1,1],'decision':'detail'}]
        plan,native=plan_visuals(file['pdf'],page['number'],data)
        self.step(job,page['id'],'visual_plan',lambda:plan)
        records=[{'skipped':True,**item} for item in plan['skipped']]
        body_text='\n'.join(r['text'] for r in useful_lines(data) if r['bbox'][1]>.18)
        for region in plan['regions']:
            self.check(job);vid=region['id']
            def select():
                # Screen the actual asset, not a composited page under its box.
                im=native.get(vid) or crop_bundle(file['pdf'],page['number'],region['bbox'],700)[0]
                if blank_image(im):return {'needed':False,'reason':'로컬 단색 배경'}
                if region.get('decision')=='detail' or page['visual_mode']=='include' or (not region.get('repeated') and area(region['bbox'])>.1 and len(body_text)<100):
                    return {'needed':True,'reason':'본문 시각 자료를 직접 분석: 별도 선별 요청 생략'}
                return self.gateway.call(job,page['id'],'screen:'+vid,'screen',{'task':'Decide whether this asset contains a learning concept, formula, code, chart or diagram. Ignore decorative branding. Small size is not a reason to exclude. A purely decorative asset is not learning content. One short reason.','version':VISION_VERSION},[im],role='screen')
            selection=self.step(job,page['id'],'screen:'+vid,select)
            record={'region_id':vid,'kind':region['kind'],'bbox':region['bbox'],'selection':selection}
            if selection['needed']:
                im,transform=crop_bundle(file['pdf'],page['number'],region['bbox'])
                def analyze():
                    return self.gateway.call(job,page['id'],'visual:'+vid,'visual',{
                        'task':'Extract learning concepts/relations and precise internal LABEL, CODE, FORMULA, AXIS or LEGEND locations. For a process diagram, return a separate element for EACH stage label, e.g. testing and maintenance. Boxes tightly surround the text/meaningful component, NOT entire columns or the whole image. box_2d=[ymin,xmin,ymax,xmax] normalized to 0..1000 in THIS cropped image. Use exact legible labels. Do not invent unreadable text. Confidence 0..1; uncertain text/location goes in uncertain. Prefer supplied extracted text anchors when available; locate missing image labels. Ignore school names, background and decorative character descriptions. At most 24 elements, 6 short concepts/relations, no repeated prose. observed_title/section are literal if visible, otherwise empty.',
                        'version':VISION_VERSION,'page_title':page['title'],'extracted_text':[{'text':r['text'],'id':r['id']} for r in useful_lines(data)][:30]},[im])
                analysis=self.step(job,page['id'],'visual:'+vid,analyze)
                elements,errors=elements_from_analysis(region,analysis,transform,data['lines'])
                record.update(analysis=analysis,elements=elements,position_warnings=errors,crop_transform=transform)
            records.append(record)
        return records

    def finish(self,job,page_id,status,notes=None,result=None):
        with self.store.connect(True) as c:
            check_job(c,job['id'])
            c.execute("UPDATE units SET status=?,stage='done',error=NULL,notes=COALESCE(?,notes),result=COALESCE(?,result) WHERE job_id=? AND page_id=?",(status,dumps(notes) if notes is not None else None,dumps(result) if result is not None else None,job['id'],page_id))

    def process_unit(self,job,unit):
        self.check(job)
        page=self.store.one('SELECT * FROM pages WHERE id=?',(unit['page_id'],))
        if not page:raise Cancelled('원본 페이지가 삭제되었습니다.')
        data=json.loads(page['data']);cfg=json.loads(job['config']);page.update(cfg.get('page_options',{}).get(page['id'],{}))
        if job['kind']=='exam':
            from .exams import process
            return process(self,job,unit,cfg)
        if job['kind']=='summary' and cfg.get('summary_settings'):
            from .summaries import process
            return process(self,job,unit,cfg)
        if job['kind']=='examples' and cfg.get('question_settings'):
            from .questions import process
            return process(self,job,unit,cfg)
        if job['kind']!='notes':
            notes=[n for n in cfg['base_notes'].get(page['id'],[]) if not n.get('source_deleted')]
            if not notes:self.finish(job,page['id'],'no_notes',result={'text':'재사용할 검증된 필기가 없습니다.'});return
            kind=job['kind']
            short=[{'text':n['text'],'source':n['source'],'segment_id':n.get('segment_id','')} for n in notes]
            result=self.step(job,page['id'],kind,lambda:self.gateway.call(job,page['id'],kind,kind,{'task':'Summarize saved notes briefly in Korean.' if kind=='summary' else 'Write 1-2 short exercises with answers in Korean. Label new content AI 보충.','instruction':job['instruction'],'page_title':page['title'],'verified_notes':short}))
            if any(i<0 or i>=len(notes) for i in result['source_note_indices']):raise ValueError('보조 결과의 근거 필기 번호 오류')
            self.finish(job,page['id'],'complete',result=result);return
        if cfg.get('pipeline_version','').startswith('2026-09-26.original-notes.'):
            from .original_notes import process_original
            return process_original(self,job,page,data,cfg)
        records=self.step(job,page['id'],'visuals',lambda:self.analyze_visuals(job,page,data))
        data['elements']=[e for r in records for e in r.get('elements',[])]
        data['visuals'].extend({'id':r['region_id'],'kind':'group','bbox':r['bbox']} for r in records if r.get('kind')=='group')
        if page['visual_mode']=='include' and not data['visuals']:data['visuals']=[{'id':page['id']+':manual','kind':'page','bbox':[0,0,1,1]}]
        if data['scan']:
            observed=next((r['analysis'] for r in records if r.get('analysis',{}).get('observed_title')),None)
            if observed:
                page['title']=observed['observed_title'][:180];section=observed.get('observed_section','')[:180]
                self.store.execute("UPDATE pages SET title=?,chapter_auto=CASE WHEN ?<>'' THEN ? ELSE chapter_auto END WHERE id=?",(page['title'],section,section,page['id']))
        allowed=set(cfg['segment_ids'])
        segments=[s for s in self.store.all("SELECT s.* FROM segments s JOIN files f ON f.id=s.file_id WHERE s.course_id=? AND f.status='ready' ORDER BY f.created,s.ordinal",(job['course_id'],)) if s['id'] in allowed]
        preceding=None
        previous=self.store.one('SELECT notes FROM units WHERE job_id=? AND ordinal<? ORDER BY ordinal DESC LIMIT 1',(job['id'],unit['ordinal']))
        if previous:
            ids=[n.get('segment_id') for n in json.loads(previous['notes'] or '[]') if n.get('source')=='lecture']
            if ids:preceding=next((s for s in segments if s['id']==ids[-1]),None)
        descriptions=[r.get('analysis',{}) for r in records if r.get('analysis')]
        query=page['title']+'\n'+'\n'.join(r['text'] for r in useful_lines(data))+'\n'+dumps(descriptions)
        retrieved=candidates_for(query,segments,preceding,limit=cfg.get('retrieval_limit',6))
        limit=cfg.get('transcript_char_limit',6200);matched=[]
        for s in retrieved:
            if limit<=0:break
            matched.append({**s,'text':s['text'][:limit]});limit-=len(matched[-1]['text'])
        self.step(job,page['id'],'align',lambda:{'mode':'local_candidates','candidate_ids':[s['id'] for s in matched],'transmitted_chars':sum(len(s['text']) for s in matched),'reason':'관련 구간만 로컬 검색. 실제 연결과 근거는 생성 및 선택 검토에서 판단.'})
        neighbors=self.store.all('SELECT title,number FROM pages WHERE file_id=? AND number BETWEEN ? AND ? ORDER BY number',(page['file_id'],page['number']-1,page['number']+1))
        regions=[{k:r[k] for k in ('id','kind','text','bbox')} for r in useful_lines(data)]+[{k:e[k] for k in ('id','kind','label','bbox','confidence','uncertain')} for e in data['elements']]
        skipped={r['region_id'] for r in records if r.get('skipped')}
        whole=[{'id':v['id'],'kind':v['kind'],'bbox':v['bbox']} for v in data['visuals'] if v['id'] not in skipped]
        meaning=[{'concepts':a.get('concepts',a.get('observed',[])),'relations':a.get('relations',a.get('interpretation',[])),'uncertain':a.get('uncertain',[])} for a in descriptions]
        generated=self.step(job,page['id'],'generate',lambda:self.gateway.call(job,page['id'],'generate','generate',{
            'task':'Create 0-4 SHORT useful Korean marginal notes, normally 40-100 characters each. Preserve necessary conditions/exceptions; prefer short clauses/arrows instead of formal long prose. Prefer concise lecturer additions, no original-text repetition. Choose the exact INTERNAL element described, not a page title or entire diagram. target_label names that element. scope=element normally; whole is ONLY for a statement about the overall process. For text use exact quote and ZERO-BASED occurrence. For visual_element quote its literal label and occurrence=0. Whole visual quote is empty. Never invent IDs/coordinates. Lecturer notes need a supplied segment_id and ONE EXACT CONTIGUOUS substring from it supporting ALL claims. Never shorten evidence with ellipsis, join separated sentences, fix spelling, or insert punctuation. Keep intervening words if necessary; shorter NOTE is preferred to unsupported claims. Evidence length is allowed when needed. AI supplement must have empty segment_id/evidence. Do not duplicate visual descriptions, decoration or lecture summaries. No useful addition => empty notes.',
            'lecture_priority':'Retain lecturer-specific scope limits and coursework exemptions connected to this page. If such a qualification is present, include it briefly in the SAME related note; do not lose it while summarizing generic process descriptions. Use a longer contiguous evidence passage if needed to support both claims.',
            'instruction':job['instruction'],'page_title':page['title'],'neighbors':neighbors,'anchor_regions':regions,'whole_regions':whole,'visual_meaning':meaning,'transcript_candidates':[{'segment_id':s['id'],'text':s['text']} for s in matched]}))
        notes=validate_notes(data,generated['notes'],matched)
        self.store.execute('UPDATE units SET notes=? WHERE job_id=? AND page_id=?',(dumps(notes),job['id'],page['id']))
        if not notes:
            uncertainty=any(r.get('position_warnings') or r.get('analysis',{}).get('uncertain') for r in records)
            self.finish(job,page['id'],'needs_review' if uncertainty else 'no_notes',notes=[]);return
        pending=[]
        for i,n in enumerate(notes):
            if not local_review(n):pending.append(i)
        if pending:
            images=[];image_regions=[]
            review_notes=review_payload(notes,pending,matched)
            parents={a.get('parent_id') or a['id'] for i in pending for a in notes[i]['anchor_details'] if a.get('kind')!='text'}
            file=self.store.one('SELECT pdf FROM files WHERE id=?',(page['file_id'],))
            for r in records:
                if r.get('region_id') in parents and r.get('bbox'):
                    im,transform=crop_bundle(file['pdf'],page['number'],r['bbox'],1400)
                    image_index=len(images);images.append(im);t=transform['page_box']
                    image_regions.append({'image_index':image_index,'region_id':r['region_id'],'coordinate_system':'box_2d=[ymin,xmin,ymax,xmax] in 0..1000 of THIS image'})
                    for item in review_notes:
                        for anchor in item['anchors']:
                            if (anchor.get('parent_id') or anchor['id'])!=r['region_id']:continue
                            b=anchor.pop('bbox')
                            anchor.update(image_index=image_index,box_2d=[round(1000*(b[1]-t[1])/(t[3]-t[1])),round(1000*(b[0]-t[0])/(t[2]-t[0])),round(1000*(b[3]-t[1])/(t[3]-t[1])),round(1000*(b[2]-t[0])/(t[2]-t[0]))])
            review=self.step(job,page['id'],'review',lambda:self.gateway.call(job,page['id'],'review','review',{
                'task':'Audit ONLY supplied note indices. Check supporting evidence, conditions/exceptions/negation, relevance and utility. Separately judge position_correct: does the selected label/box identify the element actually explained? Valid coordinates alone are insufficient. Testing commentary on a page title, or maintenance commentary on an entire process, is wrong. For each visual anchor use image_index and box_2d=[ymin,xmin,ymax,xmax] normalized 0..1000 within that attached image. These coordinates are ALREADY converted to the crop; no page conversion is needed. Compare the tight box with the visible label. Text anchors have exact extracted glyph positions; judge their semantic relevance. Reject uncertain locations. Return booleans, <=80-character Korean reason and short correction advice (empty if none). No repeated text/evidence, no reasoning narrative.',
                'page_title':page['title'],'notes':review_notes,'image_regions':image_regions},images,role='review'))
            reviews={r['index']:r for r in review['reviews']}
            if set(reviews)!=set(pending) or len(review['reviews'])!=len(pending):raise ValueError('품질 검토가 요청한 필기를 누락하거나 중복했습니다.')
            for i in pending:
                n=notes[i];r=reviews[i];r['mode']='ai';n['review']=r
                # Legacy interrupted responses lack a position verdict and must
                # remain unverified rather than silently passing the new check.
                passed=not n['issues'] and not n['concerns'] and all(r.get(k,False) for k in ('supported','relevant','useful','position_correct'))
                n['status']='verified' if passed else 'needs_review'
                if not r.get('position_correct',False):n['boxes']=[]
        self.store.execute('UPDATE units SET notes=? WHERE job_id=? AND page_id=?',(dumps(notes),job['id'],page['id']))
        self.finish(job,page['id'],'complete' if all(n['status']=='verified' for n in notes) else 'needs_review',notes=notes)

    def create_job(self,course_id,page_ids,kind='notes',instruction='',base_job=None,question_settings=None,summary_settings=None,*,allow_source_only=False,on_job=None):
        from .questions import source_mode
        exam_only=kind=='examples' and source_mode(question_settings,instruction)=='exam'
        if not page_ids and not exam_only:raise ValueError('필기할 페이지를 선택하세요.')
        if kind not in ('notes','summary','examples','exam'):raise ValueError('지원하지 않는 작업입니다.')
        with self.store.asset_lock,self.store.connect(True) as c:
            cfg=task_settings(self.store.settings(),kind)
            pages=[dict(p) for p in c.execute("SELECT p.*,f.name file_name FROM pages p JOIN files f ON f.id=p.file_id WHERE f.course_id=? AND f.status='ready' ORDER BY f.created,f.id,p.number",(course_id,))]
            wanted=set(page_ids);allowed_kind='exam' if kind=='exam' or exam_only else 'material'
            allowed_files={r[0] for r in c.execute('SELECT id FROM files WHERE course_id=? AND kind=?',(course_id,allowed_kind))}
            if exam_only:
                subset=(question_settings or {}).get('exam_page_ids')
                wanted=set(subset) if subset is not None else {p['id'] for p in pages if p['file_id'] in allowed_files}
                if not wanted:raise ValueError('이 과목에 준비된 기출 자료가 없습니다. 시험 족보·경향에 기출을 먼저 올려 주세요.')
            chosen=[p for p in pages if p['id'] in wanted and p['file_id'] in allowed_files]
            if len(chosen)!=len(wanted):raise ValueError('선택 페이지가 이 과목에 없거나 삭제/처리 중입니다.')
            sources=[dict(s) for s in c.execute("SELECT s.id,s.file_id FROM segments s JOIN files f ON f.id=s.file_id WHERE s.course_id=? AND f.status='ready' ORDER BY s.id",(course_id,))]
            cfg['segment_ids']=[s['id'] for s in sources];cfg['pipeline_version']=PIPELINE_VERSION
            cfg['page_options']={p['id']:{'visual_mode':p['visual_mode'],'chapter_manual':p['chapter_manual']} for p in chosen}
            if exam_only:
                sources=[];cfg['segment_ids']=[];cfg['base_notes']={}
            if kind in ('summary','examples') and not exam_only:
                if not c.execute("SELECT 1 FROM jobs WHERE id=? AND course_id=? AND kind='notes' AND status<>'deleted'",(base_job,course_id)).fetchone():
                    if (not allow_source_only and kind!='summary') or base_job:raise ValueError('저장된 필기 작업을 먼저 선택하세요.')
                cfg['base_notes']={u['page_id']:[n for n in with_blank_answers(self.store,u['page_id'],json.loads(u['notes'] or '[]')) if n.get('status')=='verified' and not n.get('source_deleted')] for u in c.execute('SELECT * FROM units WHERE job_id=?',(base_job,))}
            if kind=='exam':
                cfg['exam_plan']={chosen[i]['id']:[p['id'] for p in chosen[i:i+3]] for i in range(0,len(chosen),3)}
                cfg['exam_version']='exam-patterns.1'
                cfg['segment_ids']=[]
            if kind=='summary':
                from .summaries import settings,plan
                cfg['summary_settings']=settings(summary_settings,len(chosen))
                cfg['summary_plan']=plan(chosen,cfg['summary_settings']['pages'])
                cfg['base_notes']={pid:ns for pid,ns in cfg['base_notes'].items() if pid in wanted}
                from .summary_study import snapshot
                cfg['summary_exam_sources']=snapshot(c,course_id,instruction,(summary_settings or {}).get('exam_page_ids'))
            if kind=='examples':
                from .questions import settings,plan
                cfg['answer_evidence_version']=1
                cfg['question_settings']=settings(question_settings,instruction)
                cfg['question_plan']=plan(chosen,cfg['question_settings']['count'] or 1)
                if cfg['question_settings'].get('formats') or cfg['question_settings'].get('request_priority'):
                    from .exams import profile
                    selected=set(cfg['question_settings'].get('formats',[]))
                    if cfg['question_settings'].get('request_priority'):
                        from .exams import FORMATS
                        selected=set(FORMATS)
                    cfg['exam_profile']=[item for t in profile(self.store,course_id)['types'] if t['format'] in selected for item in t['evidence']] if cfg['question_settings'].get('use_exam',True) else []
                cfg['base_notes']={pid:ns for pid,ns in cfg['base_notes'].items() if pid in wanted}
            page_ids = [p['id'] for p in chosen]
            fp, saved_id = find_saved_job(c, course_id, kind, instruction, cfg,
                lambda settings: digest([PROMPT_VERSION, course_id, kind, page_ids, settings, instruction]))
            if saved_id:
                if on_job: on_job(c, saved_id)
                return saved_id
            jid=uid();c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,NULL)',(jid,course_id,kind,fp,'queued',dumps(cfg),instruction,time.time()))
            for i,p in enumerate(chosen):
                snap={k:p[k] for k in ('id','file_id','number','title','width','height','file_name')}
                c.execute('INSERT INTO units(job_id,page_id,ordinal,page_snapshot) VALUES(?,?,?,?)',(jid,p['id'],i,dumps(snap)))
                c.execute("INSERT OR IGNORE INTO job_files VALUES(?,?,'material')",(jid,p['file_id']))
            if kind!='exam' and not exam_only:
                for s in sources:c.execute("INSERT OR IGNORE INTO job_files VALUES(?,?,'script')",(jid,s['file_id']))
            else:c.execute("UPDATE job_files SET kind='exam' WHERE job_id=?",(jid,))
            for item in cfg.get('exam_profile',[]):c.execute("INSERT OR IGNORE INTO job_files VALUES(?,?,'exam')",(jid,item['file_id']))
            for item in cfg.get('summary_exam_sources',[]):c.execute("INSERT OR IGNORE INTO job_files VALUES(?,?,'exam')",(jid,item['file_id']))
            if on_job: on_job(c,jid)
        return jid

    def tick(self):
        if process_deletions(self.store):return True
        file=self.store.one("SELECT f.* FROM files f JOIN courses c ON c.id=f.course_id WHERE f.status='pending' AND c.deleted=0 ORDER BY f.created LIMIT 1")
        if file:
            try:ingest(self.store,file)
            except Cancelled:pass
            except Exception as e:self.store.execute("UPDATE files SET status='failed',error=? WHERE id=? AND status NOT IN ('delete_requested','deleting','deleted')",(str(e)[:500] if isinstance(e,ValueError) else '추출 실패: '+type(e).__name__,file['id']))
            return True
        from .exams import ensure_job
        if ensure_job(self):return True
        with self.store.connect(True) as c:
            row=c.execute("SELECT j.* FROM jobs j JOIN courses c ON c.id=j.course_id WHERE j.status IN ('queued','running') AND j.kind IN ('notes','summary','examples','exam') AND c.deleted=0 ORDER BY j.created LIMIT 1").fetchone()
            if not row:return False
            job=dict(row);c.execute("UPDATE jobs SET status='running',error=NULL WHERE id=? AND status IN ('queued','running')",(job['id'],))
        unit=self.store.one("SELECT * FROM units WHERE job_id=? AND status='pending' ORDER BY ordinal LIMIT 1",(job['id'],))
        if unit:
            try:self.process_unit(job,unit)
            except Cancelled:
                finalize_cancellations(self.store);return True
            except Exception as e:
                current=self.store.one('SELECT status FROM jobs WHERE id=?',(job['id'],))
                if current['status'] in ('cancelling','cancelled','paused'):
                    finalize_cancellations(self.store);return True
                message=str(e)[:500] if isinstance(e,(Blocked,ProviderFailure,ValueError)) else '처리 실패: '+type(e).__name__
                self.store.execute("UPDATE units SET status='failed',error=? WHERE job_id=? AND page_id=?",(message,job['id'],unit['page_id']))
                if isinstance(e,Blocked):
                    self.store.execute("UPDATE jobs SET status='blocked',error=? WHERE id=? AND status='running'",(message,job['id']));return True
        with self.store.connect(True) as c:
            current=c.execute('SELECT status FROM jobs WHERE id=?',(job['id'],)).fetchone()[0]
            if current not in ('queued','running'):return True
            counts={r[0]:r[1] for r in c.execute('SELECT status,COUNT(*) FROM units WHERE job_id=? GROUP BY status',(job['id'],))}
            if not counts.get('pending') and not counts.get('running'):
                status='failed' if counts.get('failed') else 'partial' if counts.get('deleted') else 'complete'
                c.execute('UPDATE jobs SET status=? WHERE id=?',(status,job['id']))
        return True

    def run(self):
        while not self.stop.is_set():
            try:worked=self.tick()
            except Exception as e:
                # Per-file/job errors are persisted in tick; avoid a dead worker
                # after an unexpected scheduler/database failure.
                import logging
                logging.getLogger(__name__).error('Worker scheduling error: %s',type(e).__name__)
                self.stop.wait(2);continue
            if not worked:self.stop.wait(.5)
