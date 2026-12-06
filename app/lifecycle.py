"""Durable cancellation and explicit, dependency-aware file removal."""
import json
import time
from pathlib import Path

from .control import Cancelled, UNAVAILABLE
from .store import digest, dumps

ACTIVE = ('queued','running','cancelling')
FINISHED = ('complete','partial')
POLICIES = {
    'exam': '기출 원본과 유형 분석을 삭제합니다. 앞으로 만들 문제에는 이 자료를 참고하지 않습니다. 이미 만든 문제와 강의 필기, 요청 기록은 보존합니다.',
    'material': '원본과 추출·미리보기를 삭제합니다. 이 파일의 필기·요약·예제와 PDF의 해당 원본 쪽도 삭제됩니다. 묶음 작업의 다른 파일 결과는 유지됩니다. 원본 보존용 사본은 남기지 않습니다.',
    'script': '원본 스크립트와 전용 검색 구간을 삭제합니다. 이미 저장된 필기 본문·근거 인용문·검토 판정은 과거 결과로 남고, 근거 원본 삭제를 표시합니다. 다른 파일에도 있는 동일 구간은 그 파일을 근거로 유지됩니다.'
}
COMMON_POLICY = '공유 캐시는 남은 파일의 참조가 있을 때만 유지합니다. 요청 기록은 보존합니다. 별도로 만든 개선 전 백업이나 사용자가 내려받은 PDF는 이 삭제에 포함되지 않습니다.'


def backfill_segment_sources(store):
    """Recover duplicate-file ownership that the old schema did not record."""
    if store.one("SELECT 1 FROM app_meta WHERE key='segment_sources_v2'"):return
    from .documents import script_chunks
    import re
    for file in store.all("SELECT * FROM files WHERE kind='script' AND status='ready'"):
        chunks=script_chunks(file['path'])
        with store.connect(True) as c:
            for i,chunk in enumerate(chunks):
                sha=digest(re.sub(r'\s+',' ',chunk['text']).strip())
                row=c.execute('SELECT id FROM segments WHERE course_id=? AND sha=?',(file['course_id'],sha)).fetchone()
                if row:c.execute('INSERT OR IGNORE INTO segment_sources VALUES(?,?,?,?)',(row[0],file['id'],i,chunk['source']))
    store.execute("INSERT OR REPLACE INTO app_meta VALUES('segment_sources_v2','done')")


def _impact(c,file_id):
    row=c.execute('SELECT * FROM files WHERE id=?',(file_id,)).fetchone()
    if not row or row['status']=='deleted':raise ValueError('이미 삭제되었거나 존재하지 않는 파일입니다.')
    file=dict(row)
    jobs=[dict(r) for r in c.execute('SELECT j.id,j.kind,j.status,j.created FROM jobs j JOIN job_files d ON d.job_id=j.id WHERE d.file_id=? ORDER BY j.created',(file_id,))]
    pages=[r[0] for r in c.execute('SELECT id FROM pages WHERE file_id=?',(file_id,))]
    for j in jobs:
        j['affected_pages']=c.execute('SELECT COUNT(*) FROM units u JOIN pages p ON p.id=u.page_id WHERE u.job_id=? AND p.file_id=?',(j['id'],file_id)).fetchone()[0] if file['kind']=='material' else c.execute('SELECT COUNT(*) FROM units WHERE job_id=?',(j['id'],)).fetchone()[0]
        j['saved_pages']=c.execute("SELECT COUNT(*) FROM units WHERE job_id=? AND status IN ('complete','needs_review','no_notes')",(j['id'],)).fetchone()[0]
    return {'file':{k:file[k] for k in ('id','name','kind','status')},'jobs':jobs,'pages':len(pages),'active_jobs':[j['id'] for j in jobs if j['status'] in ACTIVE],'policy':POLICIES[file['kind']],'common_policy':COMMON_POLICY+' B 공부자료는 여러 원본과 해설이 연결된 한 세트이므로, 연결된 원본을 삭제하면 해당 B 세트 전체를 비웁니다. 다른 작업은 보존합니다.','token':digest([file_id,sorted(j['id'] for j in jobs),sorted(pages)])}


def deletion_impact(store,file_id):
    with store.connect() as c:return _impact(c,file_id)


def request_cancel(store,job_id):
    with store.connect(True) as c:
        job=c.execute('SELECT status FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not job or job[0]=='deleted':raise ValueError('작업을 찾을 수 없습니다.')
        if job[0] in FINISHED or job[0]=='cancelled':return {'status':job[0]}
        c.execute("UPDATE jobs SET status='cancelling',error=NULL WHERE id=?",(job_id,))
        # No transmission occurred for these reservations. The sender rechecks
        # both this state and the job under the same SQLite transaction.
        c.execute("UPDATE calls SET state='not_sent',error='전송 전 취소: 예약 해제' WHERE job_id=? AND state='reserved' AND sent_at IS NULL",(job_id,))
    return {'status':'cancelling','message':'이미 보낸 요청의 상태를 기록한 뒤 취소합니다.'}


def finalize_cancellations(store):
    with store.connect(True) as c:
        for row in c.execute("SELECT id FROM jobs WHERE status='cancelling'").fetchall():
            if c.execute("SELECT 1 FROM calls WHERE job_id=? AND state='reserved'",(row[0],)).fetchone():continue
            c.execute("UPDATE units SET status='cancelled' WHERE job_id=? AND status IN ('pending','running','failed')",(row[0],))
            c.execute("UPDATE jobs SET status='cancelled',error=NULL WHERE id=? AND status='cancelling'",(row[0],))


def resume_job(store,job_id):
    if store.one("SELECT 1 FROM jobs WHERE id=? AND kind='study'",(job_id,)):raise ValueError("제거된 B 기능의 작업은 재개할 수 없습니다.")
    with store.connect(True) as c:
        return resume_in_transaction(c,job_id)


def resume_in_transaction(c,job_id):
    job=c.execute('SELECT status,kind,config FROM jobs WHERE id=?',(job_id,)).fetchone()
    if not job or job[0]=='deleted':raise ValueError('작업을 찾을 수 없습니다.')
    if job[0]=='cancelling':raise ValueError('현재 응답 정리가 끝난 뒤 재개할 수 있습니다.')
    if job[0] in ('queued','running','complete','partial'):return {'ok':True}
    if c.execute("SELECT 1 FROM job_files d JOIN files f ON f.id=d.file_id WHERE d.job_id=? AND f.status IN ('delete_requested','deleting','delete_failed','deleted')",(job_id,)).fetchone():
        raise ValueError('사용한 파일이 삭제되었거나 삭제 중입니다. 남은 자료를 선택해 새 작업을 만들어 주세요.')
    cfg = json.loads(job['config'])
    configured = json.loads(c.execute('SELECT value FROM settings WHERE id=1').fetchone()[0])
    legacy = cfg.get('provider') in ('gemini', 'openai') or (cfg.get('provider') == 'chatgpt' and cfg.get('chatgpt_account_id') != 'pi-local-chatgpt')
    if legacy or (cfg.get('provider') == 'chatgpt' and not cfg.get('detail_model') and configured.get('detail_model')):
        from .engine import task_settings
        current = task_settings(configured, job['kind'])
        if not all(current.get(k) for k in ('screen_model', 'detail_model', 'review_model')):
            raise ValueError('모델 설정에서 Pi 구독 모델을 선택한 뒤 작업을 재개하세요.')
        if c.execute("SELECT 1 FROM calls WHERE job_id=? AND state IN ('reserved','unknown')", (job_id,)).fetchone():
            raise ValueError('완료 여부가 확인되지 않은 이전 요청이 있습니다. 기록을 확인한 뒤 필요한 부분만 새 작업으로 시작하세요.')
        cfg.update({k: current[k] for k in ('provider','chatgpt_account_id','screen_model','detail_model','review_model')})
        c.execute('UPDATE jobs SET config=? WHERE id=?', (dumps(cfg), job_id))
    c.execute("UPDATE steps SET attempts=0 WHERE job_id=? AND status='failed' AND stage LIKE 'questions:item:%'",(job_id,))
    c.execute("UPDATE units SET status='pending',error=NULL WHERE job_id=? AND status IN ('failed','cancelled')",(job_id,))
    c.execute("UPDATE jobs SET status='queued',error=NULL WHERE id=?",(job_id,))
    return {'ok':True}


def delete_saved_job(store,job_id):
    """Delete one saved output, keeping source files and immutable receipts."""
    with store.asset_lock,store.connect(True) as c:
        job=c.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not job:raise ValueError('작업을 찾을 수 없습니다.')
        if job['status']=='deleted':return {'ok':True}
        if job['status'] in ACTIVE or c.execute("SELECT 1 FROM calls WHERE job_id=? AND state='reserved'",(job_id,)).fetchone():
            raise ValueError('실행 중인 작업은 먼저 취소하고 응답 정리가 끝난 뒤 삭제하세요.')
        if c.execute("SELECT 1 FROM quiz_attempts WHERE job_id=? AND status='pending'",(job_id,)).fetchone():
            raise ValueError('답안 채점이 끝난 뒤 문제 모음을 삭제하세요.')
        c.execute('DELETE FROM quiz_attempts WHERE job_id=?',(job_id,))
        c.execute('DELETE FROM quiz_stars WHERE job_id=?',(job_id,))
        # Only the app-owned export for this exact job can be removed.
        if not all(ch in '0123456789abcdef' for ch in job_id) or len(job_id)!=32:
            raise ValueError('잘못된 작업 ID입니다.')
        target=(store.root/'exports'/(job_id+'.pdf')).resolve()
        if not target.is_relative_to(store.root/'exports'):raise ValueError('내보내기 경로 오류')
        target.unlink(missing_ok=True)
        for book in ('concepts','problems','solutions'):
            (store.root/'exports'/(job_id+'-'+book+'.pdf')).unlink(missing_ok=True)
        c.execute('DELETE FROM steps WHERE job_id=?',(job_id,))
        c.execute("UPDATE units SET status='deleted',stage='done',notes=NULL,result=NULL,error=NULL WHERE job_id=?",(job_id,))
        cfg=json.loads(job['config']);cfg.pop('base_notes',None);cfg.pop('exam_inventory',None)
        c.execute("UPDATE jobs SET status='deleted',config=?,fingerprint=?,error=NULL WHERE id=?",(dumps(cfg),digest(['deleted-job',job_id,job['fingerprint']]),job_id))
        c.execute('DELETE FROM job_files WHERE job_id=?',(job_id,))
    return {'ok':True,'message':'저장된 결과를 삭제했습니다. 원본 자료와 사용 기록은 보존했습니다.'}


def request_delete(store,file_id,token,cancel_related=False):
    with store.connect(True) as c:
        existing=c.execute('SELECT status FROM file_deletions WHERE file_id=?',(file_id,)).fetchone()
        if existing:
            if existing[0]=='failed':
                c.execute("UPDATE file_deletions SET status='pending',error=NULL,updated=? WHERE file_id=?",(time.time(),file_id))
                c.execute("UPDATE files SET status='delete_requested',error=NULL WHERE id=?",(file_id,))
            return {'status':'deleted' if existing[0]=='complete' else 'delete_requested'}
        impact=_impact(c,file_id)
        if token!=impact['token']:raise ValueError('관련 작업이 바뀌었습니다. 삭제 영향을 다시 확인해 주세요.')
        if impact['active_jobs'] and not cancel_related:raise ValueError('사용 중인 작업이 있습니다. 관련 작업 취소 후 삭제를 선택하세요.')
        file=dict(c.execute('SELECT * FROM files WHERE id=?',(file_id,)).fetchone())
        page_ids=[r[0] for r in c.execute('SELECT id FROM pages WHERE file_id=?',(file_id,))]
        job_ids=[j['id'] for j in impact['jobs']]
        paths=[p for p in (file['path'],file['pdf']) if p]
        paths += [str(store.root/'renders'/(pid+'.png')) for pid in page_ids]
        paths += [str(store.root/'exports'/(jid+suffix+'.pdf')) for jid in job_ids for suffix in ('','-concepts','-problems','-solutions')]
        # Do not remove a physical object owned by another retained file.
        shared={str(Path(p).resolve()) for r in c.execute("SELECT path,pdf FROM files WHERE id<>? AND status<>'deleted'",(file_id,)) for p in r if p}
        paths=sorted({str(Path(p).resolve()) for p in paths if str(Path(p).resolve()) not in shared})
        for p in paths:
            if not Path(p).is_relative_to(store.root):raise ValueError('데이터 폴더 밖 파일은 자동 삭제하지 않습니다.')
        manifest={'paths':paths,'page_ids':page_ids,'job_ids':job_ids,'kind':file['kind'],'name':file['name'],'policy':impact['policy'],'common_policy':COMMON_POLICY+' B 공부자료는 여러 원본과 해설이 연결된 한 세트이므로, 연결된 원본을 삭제하면 해당 B 세트 전체를 비웁니다. 다른 작업은 보존합니다.'}
        now=time.time()
        c.execute("INSERT INTO file_deletions VALUES(?,'pending','records',?,NULL,?,?)",(file_id,dumps(manifest),now,now))
        c.execute("UPDATE files SET status='delete_requested',error=NULL WHERE id=?",(file_id,))
        for j in impact['jobs']:
            if j['status'] not in FINISHED and j['status']!='cancelled':
                c.execute("UPDATE jobs SET status='cancelling',error=NULL WHERE id=?",(j['id'],))
                c.execute("UPDATE calls SET state='not_sent',error='파일 삭제로 전송 전 취소' WHERE job_id=? AND state='reserved' AND sent_at IS NULL",(j['id'],))
    return {'status':'delete_requested'}


def _clean_retired_study(c,jid):
    # Compatibility cleanup only; the retired feature cannot create or resume work.
    if not c.execute("SELECT 1 FROM jobs WHERE id=? AND kind='study'",(jid,)).fetchone():return
    c.execute("UPDATE units SET result=NULL,status=CASE WHEN status='deleted' THEN status ELSE 'no_notes' END WHERE job_id=?",(jid,))
    c.execute("DELETE FROM steps WHERE job_id=?",(jid,))
    c.execute("UPDATE jobs SET status='partial' WHERE id=? AND status<>'deleted'",(jid,))


def _clean_records(store,file_id,m):
    with store.connect(True) as c:
        if m['kind'] in ('material','exam'):
            # Questions may cite several source pages. Remove affected questions
            # even when their result is stored on a surviving page in the group.
            removed=set(m['page_ids'])
            for jid in m['job_ids']:_clean_retired_study(c,jid)
            for pid in removed:c.execute('DELETE FROM study_analysis WHERE page_id=?',(pid,))
            for jid in m['job_ids']:
                retained=[]
                for u in c.execute('SELECT page_id,result FROM units WHERE job_id=? AND result IS NOT NULL',(jid,)).fetchall():
                    result=json.loads(u['result'])
                    if (result.get('notebook') or result.get('exam_types')) and removed.intersection(result.get('input_page_ids',[])):
                        c.execute("UPDATE units SET result=NULL,status='no_notes',error='원본 삭제로 관련 요점정리가 삭제되었습니다.' WHERE job_id=? AND page_id=?",(jid,u['page_id']))
                        c.execute("DELETE FROM steps WHERE job_id=? AND page_id=? AND stage LIKE 'notebook:%'",(jid,u['page_id']))
                    if 'questions' in result:
                        from .quiz import question_id
                        for q in result['questions']:
                            if removed.intersection(q['source_page_ids']):
                                c.execute('DELETE FROM quiz_attempts WHERE job_id=? AND question_id=?',(jid,question_id(q)))
                                c.execute('DELETE FROM quiz_stars WHERE job_id=? AND question_id=?',(jid,question_id(q)))
                        result['questions']=[q for q in result['questions'] if not removed.intersection(q['source_page_ids'])]
                        if u['page_id'] in removed:retained.extend(result['questions'])
                        c.execute('UPDATE units SET result=? WHERE job_id=? AND page_id=?',(dumps(result),jid,u['page_id']))
                if retained:
                    survivor=next((u for u in c.execute('SELECT page_id,result FROM units WHERE job_id=? ORDER BY ordinal',(jid,)) if u['page_id'] not in removed),None)
                    if survivor:
                        result=json.loads(survivor['result'] or '{}')
                        result['questions']=retained+result.get('questions',[])
                        c.execute('UPDATE units SET result=? WHERE job_id=? AND page_id=?',(dumps(result),jid,survivor['page_id']))
                c.execute("DELETE FROM steps WHERE job_id=? AND stage LIKE 'questions:%'",(jid,))
            for pid in m['page_ids']:
                c.execute("UPDATE units SET notes=NULL,result=NULL,status='deleted',error='원본 파일 삭제로 이 페이지 결과가 삭제되었습니다.' WHERE page_id=?",(pid,))
                c.execute('DELETE FROM steps WHERE page_id=?',(pid,))
                c.execute('DELETE FROM pages WHERE id=?',(pid,))
            for jid in m['job_ids']:
                row=c.execute('SELECT config FROM jobs WHERE id=?',(jid,)).fetchone()
                if row:
                    cfg=json.loads(row[0])
                    cfg['exam_profile']=[t for t in cfg.get('exam_profile',[]) if t.get('file_id')!=file_id]
                    if cfg.get('summary_study') is not None or cfg.get('summary_exam_sources'):
                        cfg.pop('summary_study',None)
                        cfg['summary_exam_sources']=[x for x in cfg.get('summary_exam_sources',[]) if x['file_id']!=file_id]
                        c.execute("DELETE FROM steps WHERE job_id=? AND stage LIKE 'notebook:%'",(jid,))
                    for owner in list(cfg.get('exam_inventory',{})):
                        if owner in removed:cfg['exam_inventory'].pop(owner)
                        else:cfg['exam_inventory'][owner]=[item for item in cfg['exam_inventory'][owner] if not removed.intersection(item['source_page_ids'])]
                    for key in ('base_notes','page_options'):
                        for pid in m['page_ids']:cfg.get(key,{}).pop(pid,None)
                    for owner in list(cfg.get('question_plan',{})):
                        if owner in removed:cfg['question_plan'].pop(owner)
                        else:cfg['question_plan'][owner]['page_ids']=[p for p in cfg['question_plan'][owner]['page_ids'] if p not in removed]
                    c.execute('UPDATE jobs SET config=? WHERE id=?',(dumps(cfg),jid))
                    c.execute("UPDATE jobs SET status='partial' WHERE id=? AND status='complete'",(jid,))
        else:
            # Transcript-dependent output is invalid for new work after removal.
            # Pure shared visual caches have no transcript dependency.
            for entry in c.execute('SELECT key FROM cache_inputs WHERE file_id=?',(file_id,)).fetchall():
                c.execute('DELETE FROM cache WHERE key=?',(entry[0],))
                c.execute('DELETE FROM cache_inputs WHERE key=?',(entry[0],))
                c.execute('DELETE FROM cache_refs WHERE key=?',(entry[0],))
            source_ids=[r[0] for r in c.execute('SELECT segment_id FROM segment_sources WHERE file_id=?',(file_id,))]
            c.execute('DELETE FROM segment_sources WHERE file_id=?',(file_id,))
            removed=[]
            for sid in source_ids:
                other=c.execute("SELECT s.* FROM segment_sources s JOIN files f ON f.id=s.file_id WHERE s.segment_id=? AND f.status='ready' ORDER BY f.created LIMIT 1",(sid,)).fetchone()
                if other:c.execute('UPDATE segments SET file_id=?,ordinal=?,source=? WHERE id=?',(other['file_id'],other['ordinal'],other['source'],sid))
                else:
                    c.execute('DELETE FROM segments WHERE id=?',(sid,));removed.append(sid)
            for u in c.execute('SELECT job_id,page_id,notes FROM units WHERE notes IS NOT NULL').fetchall():
                notes=json.loads(u['notes']);changed=False
                for n in notes:
                    if n.get('source_file_id')==file_id:
                        n.update(source_deleted=True,source_file_name=m['name']);changed=True
                if changed:c.execute('UPDATE units SET notes=? WHERE job_id=? AND page_id=?',(dumps(notes),u['job_id'],u['page_id']))
            for jid in m['job_ids']:
                row=c.execute('SELECT config FROM jobs WHERE id=?',(jid,)).fetchone()
                if not row:continue
                _clean_retired_study(c,jid)
                for unit in c.execute('SELECT page_id,result FROM units WHERE job_id=? AND result IS NOT NULL',(jid,)).fetchall():
                    result=json.loads(unit['result'])
                    if result.get('notebook'):
                        result['source_deleted']=True
                        c.execute('UPDATE units SET result=? WHERE job_id=? AND page_id=?',(dumps(result),jid,unit['page_id']))
                cfg=json.loads(row[0]);cfg['segment_ids']=[sid for sid in cfg.get('segment_ids',[]) if sid not in removed]
                for notes in cfg.get('base_notes',{}).values():
                    for n in notes:
                        if n.get('source_file_id')==file_id:n.update(source_deleted=True,source_file_name=m['name'])
                c.execute('UPDATE jobs SET config=? WHERE id=?',(dumps(cfg),jid))
                c.execute("DELETE FROM steps WHERE job_id=? AND stage IN ('align','generate','review')",(jid,))
        keys=[r[0] for r in c.execute('SELECT key FROM cache_refs WHERE file_id=?',(file_id,))]
        c.execute('DELETE FROM cache_refs WHERE file_id=?',(file_id,))
        for key in keys:
            if not c.execute('SELECT 1 FROM cache_refs WHERE key=?',(key,)).fetchone():
                c.execute('DELETE FROM cache WHERE key=?',(key,));c.execute('DELETE FROM cache_inputs WHERE key=?',(key,))
        c.execute("UPDATE file_deletions SET phase='files',updated=? WHERE file_id=?",(time.time(),file_id))


def process_deletions(store):
    with store.asset_lock:return _process_deletions(store)


def _process_deletions(store):
    finalize_cancellations(store)
    request=store.one("SELECT * FROM file_deletions WHERE status IN ('pending','running') ORDER BY created LIMIT 1")
    if not request:return False
    fid=request['file_id'];m=json.loads(request['manifest'])
    if store.one("SELECT 1 FROM jobs j JOIN job_files f ON f.job_id=j.id WHERE f.file_id=? AND j.status IN ('queued','running','cancelling')",(fid,)):return False
    if store.one("SELECT 1 FROM quiz_attempts a JOIN job_files f ON f.job_id=a.job_id WHERE f.file_id=? AND a.status='pending'",(fid,)):return False
    try:
        store.execute("UPDATE file_deletions SET status='running',updated=? WHERE file_id=?",(time.time(),fid))
        store.execute("UPDATE files SET status='deleting' WHERE id=?",(fid,))
        if request['phase']=='records':_clean_records(store,fid,m)
        for name in m['paths']:
            target=Path(name).resolve()
            if not target.is_relative_to(store.root) or target==store.root:raise ValueError('허용 범위를 벗어난 파일 경로')
            if target.is_file():target.unlink()
            elif target.exists():raise ValueError('예상과 다른 디렉터리 경로')
        with store.connect(True) as c:
            # Retain a tombstone for usage/history, but release upload dedup so
            # the same bytes can later be uploaded as a NEW file identity.
            old=c.execute('SELECT sha FROM files WHERE id=?',(fid,)).fetchone()
            c.execute("UPDATE files SET status='deleted',path='',pdf=NULL,error=NULL,sha=? WHERE id=?",(digest(['deleted',fid,old[0]]),fid))
            c.execute("UPDATE file_deletions SET status='complete',phase='done',error=NULL,updated=? WHERE file_id=?",(time.time(),fid))
    except Exception as e:
        message='삭제가 일부 완료되지 않았습니다. 파일 사용 상태를 확인한 뒤 삭제 재시도를 누르세요. ('+type(e).__name__+')'
        store.execute("UPDATE file_deletions SET status='failed',error=?,updated=? WHERE file_id=?",(message,time.time(),fid))
        store.execute("UPDATE files SET status='delete_failed',error=? WHERE id=?",(message,fid))
    return True
