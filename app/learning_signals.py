"""Group graded attempts by distinct question, never diagnose ability from one miss."""
import json

def learning_summary(store,scope):
    if client := getattr(store,'classroom_client',None):
        return client.call('practice',cid=scope)
    rows=store.all('''SELECT j.id job_id,c.name course,COALESCE(t.title,'예제') title,a.question_id,a.verdict,a.answer FROM quiz_attempts a JOIN jobs j ON j.id=a.job_id JOIN courses c ON c.id=j.course_id LEFT JOIN job_titles t ON t.job_id=j.id WHERE c.deleted=0 AND j.status!='deleted' AND (?='' OR c.id=?) AND a.status='graded' AND a.verdict IN ('correct','incorrect') ORDER BY a.created,a.id''',(scope,scope));groups={}
    for r in rows:
        g=groups.setdefault(r['job_id'],{'course':r['course'],'set':r['title'],'qs':{}});q=g['qs'].setdefault(r['question_id'],[0,'']);q[0]+=r['verdict']=='incorrect';q[1]='다시 맞힘' if r['verdict']=='correct' and q[0] else '정답' if r['verdict']=='correct' else '모르겠어요' if json.loads(r['answer'])=={'unknown':True} else '반복 오답' if q[0]>1 else '첫 오답'
    out=[]
    for g in groups.values():
        from collections import Counter
        counts=Counter(x[1] for x in g['qs'].values());out.append({'course':g['course'],'set':g['set'],'distinct_questions':dict(counts),'signal':'복습 우선 후보' if counts['반복 오답']>=3 else '약점 판정 없음'})
    return out
