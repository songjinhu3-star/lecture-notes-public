"""Build a fresh, course-scoped study snapshot; never expose paths or credentials."""
import json
import re
from collections import Counter
from .quiz import question_id


def score(query,text):
    terms=set(re.findall(r'[a-z0-9]+|[가-힣]{2,}',query.lower()))
    text=text.lower()
    return sum(len(t) for t in terms if t in text)


def context_for(store,cid,query,screen=None):
    course=store.one('SELECT name FROM courses WHERE id=? AND deleted=0',(cid,))
    if not course:raise ValueError('과목을 찾을 수 없습니다.')
    files=store.all("SELECT id,name,kind,status FROM files WHERE course_id=? AND status NOT IN ('deleted','deleting','delete_requested','delete_failed') ORDER BY created",(cid,))
    stars={(r['job_id'],r['question_id']) for r in store.all("SELECT s.job_id,s.question_id FROM quiz_stars s JOIN jobs j ON j.id=s.job_id WHERE j.course_id=? AND j.status<>'deleted'",(cid,))}
    pages=store.all("SELECT p.id,p.file_id,p.number,p.data,f.name FROM pages p JOIN files f ON f.id=p.file_id WHERE f.course_id=? AND f.status='ready' ORDER BY f.created,p.number",(cid,))
    page_map={p['id']:p for p in pages}
    attempts=store.all("SELECT a.job_id,a.question_id,a.answer,a.verdict,a.feedback,a.status,a.created FROM quiz_attempts a JOIN jobs j ON j.id=a.job_id WHERE j.course_id=? AND j.status<>'deleted' ORDER BY a.created,a.id",(cid,))
    history={}
    for a in attempts:history.setdefault((a['job_id'],a['question_id']),[]).append(a)
    units=store.all("SELECT u.page_id,u.notes,u.result,u.ordinal,j.id job_id,j.kind,j.created FROM units u JOIN jobs j ON j.id=u.job_id WHERE j.course_id=? AND j.status<>'deleted' AND u.status<>'deleted' AND (u.notes IS NOT NULL OR u.result IS NOT NULL) ORDER BY j.created DESC,u.ordinal",(cid,))
    excerpts=[];questions=[];wrong=[];stats=Counter()
    for p in pages:
        text=json.loads(p['data']).get('text','')
        excerpts.append({'source':f"{p['name']} · {p['number']+1}쪽",'text':text,'page_id':p['id']})
    for u in units:
        p=page_map.get(u['page_id']);r=json.loads(u['result'] or '{}')
        if u['kind']=='notes' and p:
            ns=[n['text'] for n in json.loads(u['notes'] or '[]') if not n.get('source_deleted')]
            if ns:excerpts.append({'source':f"저장된 필기 · {p['name']} · {p['number']+1}쪽",'text':'\n'.join(ns),'page_id':p['id']})
        if u['kind']=='summary' and r.get('notebook') and not r.get('source_deleted') and set(r.get('input_page_ids',[]))<=set(page_map):
            excerpts.append({'source':'저장된 요점정리 '+str(r.get('number','')),'text':json.dumps(r['notebook'],ensure_ascii=False),'page_id':u['page_id']})
        if u['kind']!='examples':continue
        for index,q in enumerate(r.get('questions',[])):
            if not q.get('source_page_ids') or not set(q['source_page_ids'])<=set(page_map):continue
            qid=question_id(q);hs=history.get((u['job_id'],qid),[])
            graded=[a for a in hs if a['status']=='graded' and a['verdict'] in ('correct','incorrect')]
            latest=graded[-1] if graded else None
            stats[latest['verdict'] if latest else 'unanswered']+=1
            entry={'job_id':u['job_id'],'question_id':qid,'question':q['question'],'choices':q.get('choices',[]),
                   'answer':q['answer'],'explanation':q['explanation'],
                   'starred':(u['job_id'],qid) in stars,'ever_wrong':any(a['verdict']=='incorrect' for a in graded),
                   'response_type':q.get('response_type'),'correct_choice_ids':q.get('correct_choice_ids',[]),
                   'accepted_answers':q.get('accepted_answers',[]),'rubric':q.get('rubric',''),
                   'answer_status':q.get('answer_status','confirmed'),'format':q.get('format',''),'exam_part':q.get('exam_part',''),
                   'sources':[f"{page_map[pid]['name']} · {page_map[pid]['number']+1}쪽" for pid in q['source_page_ids']],
                   'latest_grade':latest['verdict'] if latest else None,
                   'attempts':[{'answer':json.loads(a['answer']),'verdict':a['verdict'],'status':a['status'],'feedback':a['feedback'],'created':a['created']} for a in hs]}
            questions.append(entry)
            if any(a['verdict']=='incorrect' for a in graded):
                wrong.append(entry);stats['ever_wrong']+=1
    scripts=store.all("SELECT s.text,f.name,ss.source FROM segments s JOIN segment_sources ss ON ss.segment_id=s.id JOIN files f ON f.id=ss.file_id WHERE f.course_id=? AND f.status='ready' ORDER BY f.created,ss.ordinal",(cid,))
    excerpts.extend({'source':f"{r['name']} · {r['source']}",'text':r['text']} for r in scripts)
    selected_screen=None;image_page=None
    if screen:
        if screen.get('question_id'):
            selected_screen=next((q for q in questions if q['job_id']==screen.get('job_id') and q['question_id']==screen['question_id']),None)
            if selected_screen:selected_screen={'kind':'현재 문제',**selected_screen}
        elif any(u['kind']=='summary' and u['job_id']==screen.get('job_id') and u['page_id']==screen.get('page_id') for u in units):
            u=next(u for u in units if u['kind']=='summary' and u['job_id']==screen.get('job_id') and u['page_id']==screen.get('page_id'))
            r=json.loads(u['result'] or '{}')
            if not r.get('source_deleted') and set(r.get('input_page_ids',[]))<=set(page_map):
                selected_screen={'kind':'현재 요점정리','text':json.dumps(r.get('notebook',{}),ensure_ascii=False)[:18000]}
        elif screen.get('page_id') in page_map:
            p=page_map[screen['page_id']];image_page=p['id']
            selected_screen={'kind':'현재 원본 페이지','source':f"{p['name']} · {p['number']+1}쪽",'text':json.loads(p['data']).get('text','')[:14000]}
        if screen.get('selected_text') and selected_screen:
            selected_screen['selected_text']=str(screen['selected_text'])[:3000]
    excerpts.sort(key=lambda e:(e.get('page_id')==image_page,score(query,e['source']+' '+e['text'])),reverse=True)
    # Clip around a query match, keeping long PDFs bounded and sources explicit.
    chosen=[];budget=24000
    for e in excerpts[:14]:
        if not e['text'].strip():continue
        text=e['text'];terms=re.findall(r'[a-zA-Z0-9]+|[가-힣]{2,}',query)
        match=next((text.lower().find(t.lower()) for t in terms if t.lower() in text.lower()),0)
        start=max(0,match-350);snippet=text[start:start+min(2400,budget)]
        chosen.append({'source':e['source'],'text':snippet,'excerpt':len(snippet)<len(text)});budget-=len(snippet)
        if budget<=0:break
    wrong.sort(key=lambda q:score(query,q['question']),reverse=True)
    starred=[q for q in questions if q['starred']]
    snapshot={'course':course['name'],'files':files,'quiz_stats':dict(stats),'wrong_questions':wrong,
              'wrong_questions_shown':len(wrong),'wrong_questions_total':len(wrong),
              'current_wrong_questions_total':stats['incorrect'],
              'starred_questions':starred,'starred_questions_shown':len(starred),'starred_questions_total':len(starred),
              'quiz_records_complete':True,
              'study_excerpts':chosen,'screen':selected_screen,
              'limits':'현재 과목의 열람 가능한 과거 오답·별표 문제와 저장된 풀이 기록은 개수 제한 없이 전부 포함. wrong_questions와 starred_questions에 모두 있는 문제는 job_id와 question_id로 중복 제거한다. latest_grade=incorrect가 현재 오답이며 과거 오답과 구분한다. 강의자료는 질문 관련 텍스트 발췌이며 전체 파일 정독 아님. 삭제된 문제·원본과 저장되지 않은 답안은 포함하지 않음.'}
    return snapshot,image_page
