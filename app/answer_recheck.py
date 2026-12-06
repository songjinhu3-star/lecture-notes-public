"""Answer-only revisions with immutable audit records and stable quiz identities."""
import copy
import json
import time
from .store import dumps,digest,uid
from .providers import SCHEMAS,obj,arr,STR
from .quiz import question_id,validate_interactive
from .answer_sources import pool,retrieve,query_for,citations,link,RULES

SCHEMAS['answer_recheck']=obj(reviews=arr(obj(question_id=STR,answer=STR,explanation=STR,
    accepted_answers=arr(STR),correct_choice_ids=arr(STR),rubric=STR,
    answer_status={'type':'string','enum':['confirmed','review']},
    evidence=arr(obj(source_id=STR,quote=STR)))))
FIELDS=('answer','explanation','accepted_answers','correct_choice_ids','rubric','answer_status')


def initialize(store):
    store.execute('''CREATE TABLE IF NOT EXISTS answer_rechecks(
        id TEXT PRIMARY KEY,job_id TEXT NOT NULL,question_id TEXT NOT NULL,review_job_id TEXT NOT NULL,
        status TEXT NOT NULL,before_json TEXT NOT NULL,after_json TEXT,evidence TEXT NOT NULL,error TEXT,created REAL NOT NULL)''')


def pending(store):
    result=[]
    for row in store.all("SELECT u.page_id,u.result,j.id job_id,j.course_id FROM units u JOIN jobs j ON j.id=u.job_id JOIN courses c ON c.id=j.course_id WHERE j.kind='examples' AND j.status IN ('complete','partial') AND c.deleted=0 AND u.result IS NOT NULL ORDER BY j.created,u.ordinal"):
        for q in json.loads(row['result']).get('questions',[]):
            if q.get('answer_status')=='review':result.append({**row,'question':q,'question_id':question_id(q)})
    return result


def apply(store,item,update,evidence,review_id):
    old=item['question'];qid=item['question_id'];refs=citations(update['evidence'],evidence)
    if update['answer_status']=='confirmed' and not refs:raise ValueError('정답 확정에 필요한 강의·스크립트 인용이 없습니다.')
    if not update['answer'].strip() or not update['explanation'].strip():raise ValueError('재검토 답안 또는 해설이 비어 있습니다.')
    new={**old,**{k:update[k] for k in FIELDS},'stable_id':qid,'answer_sources':refs,'answer_reviewed_at':time.time()}
    validate_interactive(new)
    with store.connect(True) as c:
        if not c.execute("SELECT 1 FROM jobs WHERE id=? AND status IN ('complete','partial')",(item['job_id'],)).fetchone():raise ValueError('문제 모음 상태가 바뀌어 답안을 덮어쓰지 않았습니다.')
        for source in evidence:
            if not c.execute("SELECT 1 FROM files WHERE id=? AND course_id=? AND status='ready'",(source['file_id'],item['course_id'])).fetchone():raise ValueError('검토 중 근거 자료가 변경되었습니다.')
        row=c.execute('SELECT result FROM units WHERE job_id=? AND page_id=?',(item['job_id'],item['page_id'])).fetchone()
        result=json.loads(row['result']);found=False
        for index,q in enumerate(result.get('questions',[])):
            if question_id(q)==qid:
                if q!=old:raise ValueError('검토 중 답안이 변경되어 덮어쓰지 않았습니다.')
                result['questions'][index]=new;found=True;break
        if not found:raise ValueError('기존 문제를 찾을 수 없습니다.')
        c.execute('UPDATE units SET result=? WHERE job_id=? AND page_id=?',(dumps(result),item['job_id'],item['page_id']))
        # A later resume must not restore the old answer from a completed batch.
        for step in c.execute("SELECT stage,value FROM steps WHERE job_id=? AND page_id=? AND status='complete' AND value IS NOT NULL",(item['job_id'],item['page_id'])).fetchall():
            value=json.loads(step['value']);changed=False
            if not isinstance(value,dict):continue
            for index,q in enumerate(value.get('questions',[])):
                if question_id(q)==qid:value['questions'][index]=new;changed=True
            if changed:c.execute('UPDATE steps SET value=? WHERE job_id=? AND page_id=? AND stage=?',(dumps(value),item['job_id'],item['page_id'],step['stage']))
        for source in evidence:c.execute('INSERT OR IGNORE INTO job_files VALUES(?,?,?)',(item['job_id'],source['file_id'],source['kind']))
        c.execute("UPDATE answer_rechecks SET status='complete',after_json=?,error=NULL WHERE id=?",(dumps(new),review_id))
    return new


def run(store,gateway,progress=lambda x:None,items=None):
    initialize(store);items=pending(store) if items is None else items;pools={};completed=[]
    for offset in range(0,len(items),3):
        # Keep course boundaries strict even when batch boundaries cross jobs.
        batch=items[offset:offset+3]
        for cid,parent in dict.fromkeys((i['course_id'],i['job_id']) for i in batch):
            selected=[i for i in batch if i['course_id']==cid and i['job_id']==parent]
            if cid not in pools:pools[cid]=pool(store,cid)
            entries=[];audits=[]
            for index,item in enumerate(selected):
                evidence=retrieve(store,cid,[query_for(item['question'])],per_kind=6,max_chars=24000,rows=pools[cid])
                entries.append({'question_id':f'q{index+1}','question':item['question'],'answer_reference':evidence})
            rid=uid();cfg=store.settings();cfg['answer_review_parents']=list(dict.fromkeys(i['job_id'] for i in selected))
            store.execute("INSERT INTO jobs VALUES(?,?,'answer_review',?,'running',?,'정답만 강의자료·스크립트로 재검토',?,NULL)",(rid,cid,digest(['answer-review',rid]),dumps(cfg),time.time()))
            job=store.one('SELECT * FROM jobs WHERE id=?',(rid,))
            for item,entry in zip(selected,entries):
                aid=uid();audits.append(aid);link(store,rid,entry['answer_reference'])
                store.execute("INSERT INTO answer_rechecks VALUES(?,?,?,?, 'running',?,NULL,?,NULL,?)",(aid,item['job_id'],item['question_id'],rid,dumps(item['question']),dumps(entry['answer_reference']),time.time()))
            try:
                result=gateway.call(job,selected[0]['page_id'],'answers:recheck','answer_recheck',{
                    'version':'answer-recheck.2','items':entries,'rules':RULES,
                    'task':'기존 문제는 바꾸지 않고 답안과 해설만 다시 검토한다. 각 question_id에 정확히 하나씩 답한다. '
                    'question.exam_part가 있으면 그 답란만 답한다. 선택지 ID는 기존 choices의 ID를 사용한다. '
                    '강의자료와 스크립트를 모두 읽고 교수님 설명을 바탕으로 판단한다. 문제에 주어진 분석 조건과 계산도 활용한다. '
                    '근거로 답이 확정되면 confirmed, 모호하거나 근거가 부족하면 review. confirmed일 때 evidence에 실제 사용한 source_id와 그 원문에서 연속된 짧은 인용(10~150자)을 최소 하나 넣는다. '
                    '인용은 원문 그대로이며 중간을 생략하거나 문장을 합치지 않는다. 가능하면 강의자료와 스크립트 양쪽 근거를 제시한다. '
                    '객관식 correct_choice_ids는 실제 정답을 연결한다. 확정 불가능하면 빈 배열. 직접 쓰는 문제에는 확실한 동의어 정답만 accepted_answers에 포함한다. '
                    '해설에서 무엇을 확인해 기존 보류를 해소했는지 또는 왜 남겼는지 설명하고 파일명·쪽/구간을 표시한다. 원문과 보충 추론을 구분한다.'})
                updates=result.get('reviews',[]);by_id={r['question_id']:r for r in updates}
                if len(updates)!=len(selected) or set(by_id)!={e['question_id'] for e in entries}:raise ValueError('재검토 응답이 문항을 누락하거나 중복했습니다.')
                for item,entry,aid in zip(selected,entries,audits):
                    updated=apply(store,item,by_id[entry['question_id']],entry['answer_reference'],aid)
                    completed.append(updated);progress({'question_id':item['question_id'],'answer_status':updated['answer_status']})
                store.execute("UPDATE jobs SET status='complete' WHERE id=?",(rid,))
            except Exception as e:
                store.execute("UPDATE jobs SET status='failed',error=? WHERE id=?",(str(e)[:400],rid))
                store.execute("UPDATE answer_rechecks SET status='failed',error=? WHERE review_job_id=? AND status='running'",(str(e)[:400],rid))
                raise
    return completed
