"""Bind revision questions to their original, course-scoped source pages."""
import json
import re
from .store import dumps
from .quiz import question_id
from .providers import SCHEMAS,obj,arr,STR

SCHEMAS['review_question_targets']=obj(items=arr(obj(review_id=STR,focus=STR)))


def review_requested(instruction):
    """Require a request about missed questions, not distractor-writing advice."""
    text=re.sub(r'오답\s*(?:선택지|선지|보기)', '', instruction)
    for clause in re.split(r'[.!?;\n]',text):
        if re.search(r'오답\s*(?:복습|노트|문제)?\s*(?:은|는|을|를)?\s*(?:제외|빼고|말고|하지\s*말|아니라)',clause):
            continue
        if re.search(r'틀(?:린|렸던)\s*(?:문제|문항)|'
                     r'오답\s*(?:복습|노트)|'
                     r'오답(?:들)?\s*(?:만|위주|중심|기반)|'
                     r'오답(?:들)?(?:을|으로|에서)?\s*(?:다시|재출제|모아|골라|추려)|'
                     r'(?:내가|제가|내|제|기존|이전)\s*오답',clause):
            return True
    return False


def candidates(store,job,cfg):
    allowed=set(cfg['page_options']);history={}
    for a in store.all("SELECT a.job_id,a.question_id,a.verdict FROM quiz_attempts a JOIN jobs j ON j.id=a.job_id WHERE j.course_id=? AND j.status<>'deleted' AND a.created<=? AND a.status='graded' AND a.verdict IN ('correct','incorrect') ORDER BY a.created,a.id",(job['course_id'],job['created'])):
        history[(a['job_id'],a['question_id'])]=a['verdict']
    ready={p['id'] for p in store.all("SELECT p.id FROM pages p JOIN files f ON f.id=p.file_id WHERE f.course_id=? AND f.status='ready'",(job['course_id'],))}
    result=[]
    for row in store.all("SELECT u.result,j.id job_id FROM units u JOIN jobs j ON j.id=u.job_id WHERE j.course_id=? AND j.kind='examples' AND j.created<? AND j.status<>'deleted' AND u.result IS NOT NULL ORDER BY j.created DESC,u.ordinal",(job['course_id'],job['created'])):
        for q in json.loads(row['result']).get('questions',[]):
            qid=question_id(q);refs=q.get('source_page_ids',[])
            if history.get((row['job_id'],qid))!='incorrect' or not refs or not set(refs)<=allowed&ready:continue
            result.append({'review_id':row['job_id']+':'+qid,'question':q['question'],'answer':q['answer'],
                'explanation':q['explanation'],'source_page_ids':refs,'format':q.get('format','')})
    return result


def prepare(pipeline,job,unit,cfg):
    if cfg.get('review_question_plan') or cfg['question_settings'].get('source_mode')=='exam':return
    if not review_requested(job['instruction']):return
    store=pipeline.store;items=candidates(store,job,cfg)
    if not items:return
    ordinals={u['page_id']:u['ordinal'] for u in store.all('SELECT page_id,ordinal FROM units WHERE job_id=?',(job['id'],))}
    slots=[]
    for owner,group in sorted(cfg['question_plan'].items(),key=lambda pair:ordinals[pair[0]]):
        for offset in range(0,group['count'],4):
            stage=f'questions:{offset//4}'
            if store.one("SELECT 1 FROM steps WHERE job_id=? AND page_id=? AND stage=? AND status='complete'",(job['id'],owner,stage)):continue
            slots.append((owner,stage,min(4,group['count']-offset)))
    count=sum(n for _,_,n in slots)
    if not count:return
    previous=[q['question'] for u in store.all('SELECT result FROM units WHERE job_id=?',(job['id'],)) for q in json.loads(u['result'] or '{}').get('questions',[])]
    lookup={q['review_id']:q for q in items}
    def generate():
        result=pipeline.gateway.call(job,unit['page_id'],'questions:review-targets','review_question_targets',{
            'version':'review-targets.1','instruction':job['instruction'],'count':count,'completed_questions':previous,
            'wrong_questions':items,'task':'현재 요청의 오답 복습 대상을 연결한다. 이미 완성된 completed_questions는 보존한다. 그 문항들이 다룬 주제는 다시 선택하지 말고 남은 주제만 정확히 count개 고른다. '
            'instruction에 대상 목록과 제외 조건이 있으면 반드시 따른다. 각 항목에 실제 wrong_questions의 review_id와 출제할 핵심 focus를 쓴다. '
            '각 오답당 하나씩 요청이면 같은 review_id를 반복하지 않는다. 잘못된 모범 답안을 그대로 정답으로 확정하지 말고 원본으로 재검증하도록 focus에 명시한다. 새 개념이나 없는 ID를 만들지 마라.'})
        targets=result.get('items',[])
        if len(targets)!=count or any(t.get('review_id') not in lookup or not isinstance(t.get('focus'),str) or not t['focus'].strip() or len(t['focus'])>1500 for t in targets):
            raise ValueError('오답 복습 대상과 원본 출처를 연결하지 못했습니다.')
        if count<=len(items) and len({t['review_id'] for t in targets})!=count:raise ValueError('오답 복습 대상이 중복되었습니다.')
        return result
    targets=pipeline.step(job,unit['page_id'],'questions:review-targets',generate)['items']
    mapping={};index=0
    for owner,stage,n in slots:
        mapping.setdefault(owner,{})[stage]=[{**lookup[t['review_id']],'focus':t['focus']} for t in targets[index:index+n]];index+=n
    pipeline.check(job);cfg['review_question_plan']=mapping
    store.execute('UPDATE jobs SET config=? WHERE id=?',(dumps(cfg),job['id']));job['config']=dumps(cfg)


def batch_sources(store,job,cfg,owner,stage):
    targets=cfg.get('review_question_plan',{}).get(owner,{}).get(stage,[])
    if not targets:return [],[]
    ids=list(dict.fromkeys(pid for target in targets for pid in target['source_page_ids']))
    if not set(ids)<=set(cfg['page_options']):raise ValueError('오답의 출처가 선택한 범위를 벗어났습니다.')
    pages=store.all("SELECT p.*,f.name file_name FROM pages p JOIN files f ON f.id=p.file_id WHERE p.id IN ("+','.join('?' for _ in ids)+") AND f.course_id=? AND f.status='ready'",[*ids,job['course_id']])
    if len(pages)!=len(ids):raise ValueError('오답의 원본이 삭제되었거나 사용할 수 없습니다.')
    return targets,pages
