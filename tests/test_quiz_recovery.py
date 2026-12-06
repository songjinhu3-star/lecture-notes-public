import json
import time
import pytest
from test_improvements import owned
from test_questions import completed_base
from test_quiz import fixture,Grader,answer
from app.quiz import validate_interactive,question_id
from app.store import uid,dumps
from app.engine import Pipeline
from app.providers import Blocked
from app.lifecycle import resume_job
from app.questions import bind_exam_items,validate_questions


@pytest.mark.parametrize('instruction',[
    '정답뿐 아니라 오답 선택지 판단에도 미설명 세부 지식이 필요하지 않도록 하라.',
    '오답 선지를 그럴듯하게 구성해줘. 객관식 80문제 만들어줘.',
    '오답 보기는 설명 범위 안에서 만들어줘.',
    '오답 복습 말고 새 문제를 만들어줘.',
    '오답은 제외하고 강의자료로 만들어줘.',
])
def test_distractor_advice_does_not_load_wrong_answer_history(monkeypatch,instruction):
    from app import review_questions
    assert not review_questions.review_requested(instruction)
    monkeypatch.setattr(review_questions,'candidates',lambda *a:pytest.fail('wrong-answer history must not be loaded'))
    review_questions.prepare(None,{'instruction':instruction},None,{'question_settings':{'source_mode':'material'}})


@pytest.mark.parametrize('instruction',[
    '오답 복습', '틀린 문제를 다시 만들어줘', '틀렸던 문항을 변형해줘',
    '오답만으로 10문제 만들어줘', '내가 오답으로 남긴 문제를 모아줘',
    '오답을 다시 출제해줘', '오답 위주로 만들어줘',
    '오답 선택지를 검증해줘. 그리고 내가 틀린 문제를 다시 출제해줘.',
])
def test_explicit_wrong_answer_review_still_detected(instruction):
    from app.review_questions import review_requested
    assert review_requested(instruction)


def test_shared_exam_stem_has_separate_ids_but_real_duplicates_still_rejected():
    items=[{'id':str(i),'question':'두 빈칸 ( )와 ( )','source_page_ids':['p'],'visual_context':f'{i}번째 빈칸'} for i in (1,2)]
    q={'mode':'recall','question':'두 빈칸 ( )와 ( )','answer':'소리 또는 뜻','explanation':'두 요소','source_page_ids':['p']}
    result={'questions':[dict(q),dict(q)]};bind_exam_items(result,items,items)
    validate_questions(result,2,{'p'},'recall',[],preserve_exam=True)
    assert question_id(result['questions'][0])!=question_id(result['questions'][1])
    assert result['questions'][0]['exam_part']=='1번째 빈칸'
    with pytest.raises(ValueError):validate_questions({'questions':[q,q]},2,{'p'},'recall',[],preserve_exam=True)
    items[0]['question']='[단답식]\n32-33. 음소와 형태소 개수\n음소 ( )개'
    items[1]['question']='[단답식]\n32-33. 음소와 형태소 개수\n형태소 ( )개'
    result={'questions':[dict(q),dict(q)]};bind_exam_items(result,items,items)
    validate_questions(result,2,{'p'},'recall',[],preserve_exam=True)
    assert question_id(result['questions'][0])!=question_id(result['questions'][1])


@pytest.mark.parametrize('value',[['A'],{'unknown':True}])
def test_uncertain_choice_keeps_answer_but_never_marks_wrong(owned,value):
    s,j,q=fixture(owned,correct_choice_ids=[],answer_status='review',answer='판단 유보')
    g=Grader();a=answer(s,j,q,g,value)
    assert a['verdict']=='review' and a['status']=='graded' and not g.calls
    assert a['answer']==value
    with pytest.raises(ValueError):validate_interactive({**q,'answer_status':'confirmed'})
    with pytest.raises(ValueError):validate_interactive({**q,'choices':[{'id':'A','text':'x'}]})


def test_uncertain_text_does_not_use_exact_or_ai_grading(owned):
    s,j,q=fixture(owned,response_type='text',choices=[],correct_choice_ids=[],answer_status='review',answer='판단 유보')
    g=Grader();assert answer(s,j,q,g,'판단 유보')['verdict']=='review' and not g.calls


def test_received_exam_response_recovered_without_new_call(owned):
    s,c,ps=owned;base=completed_base(s,c,ps);p=Pipeline(s,Grader(RuntimeError('must not call')))
    jid=p.create_job(c,[ps[0]['id']],'examples','원문 유지',base,{'mode':'recall','count':1,'interactive':True})
    cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(jid,))['config']);cfg['question_settings']['source_mode']='exam'
    cfg.pop('answer_evidence_version',None)  # A response from before lecture/script evidence support.
    s.execute('UPDATE jobs SET config=? WHERE id=?',(dumps(cfg),jid))
    q={'mode':'recall','format':'객관식','question':'원문 문제','answer':'판단 유보','explanation':'정답을 확정할 수 없습니다.',
       'source_page_ids':[ps[0]['id']],'response_type':'single_choice','choices':[{'id':'A','text':'가'},{'id':'B','text':'나'}],
       'correct_choice_ids':[],'accepted_answers':[],'rubric':''}
    s.execute('INSERT INTO cache VALUES(?,?,?)',('received',dumps({'questions':[q]}),time.time()))
    s.execute("INSERT INTO calls(id,job_id,page_id,stage,cache_key,provider,model,state,reserved,pricing,created) VALUES(?,?,?,'questions:0','received','chatgpt','model','settled',0,'{}',?)",(uid(),jid,ps[0]['id'],time.time()))
    while p.tick():pass
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete'
    saved=json.loads(s.one('SELECT result FROM units WHERE job_id=?',(jid,))['result'])['questions'][0]
    assert saved['answer_status']=='review' and question_id(saved)==question_id(q) and not p.gateway.calls


def test_review_follows_original_sources_and_resumes_without_replacing_saved(owned):
    s,c,ps=owned
    ps=s.all("SELECT p.* FROM pages p JOIN files f ON f.id=p.file_id WHERE f.course_id=? ORDER BY f.created,f.id,p.number",(c,))
    base=completed_base(s,c,ps)
    old=Pipeline(s).create_job(c,[p['id'] for p in ps],'examples','',base,{'mode':'recall','count':8})
    originals=[{'mode':'recall','format':'서답형','question':f'Original {i}','answer':'Answer','explanation':'Evidence',
        'source_page_ids':[ps[i//4]['id']]} for i in range(8)]
    s.execute("UPDATE jobs SET status='complete' WHERE id=?",(old,));s.execute("UPDATE units SET status='complete' WHERE job_id=?",(old,))
    s.execute('UPDATE units SET result=? WHERE job_id=? AND page_id=?',(dumps({'questions':originals}),old,ps[0]['id']))
    for q in originals:
        s.execute("INSERT INTO quiz_attempts(id,job_id,question_id,request_id,answer,status,verdict,created) VALUES(?,?,?,?,?,'graded','incorrect',?)",(uid(),old,question_id(q),uid(),'"wrong"',time.time()))
    class Generator:
        def __init__(self):self.plans=0;self.batches=0;self.fail=True
        def call(self,job,pid,stage,schema,payload,*args,**kwargs):
            if schema=='review_question_targets':
                self.plans+=1
                assert len(payload['wrong_questions'])==8
                return {'items':[{'review_id':q['review_id'],'focus':q['question']} for q in reversed(payload['wrong_questions'])]}
            self.batches+=1
            if self.batches==2 and self.fail:self.fail=False;raise Blocked('test interruption')
            assert payload['review_targets']
            assert all(q['source_page_ids']==[payload['sources'][0]['page_id']] for q in payload['review_targets'])
            assert payload['sources'][0]['page_id']!=pid
            return {'questions':[{'mode':'recall','format':'서답형','question':'Revision '+t['focus'],'answer':'A','explanation':'Evidence',
                'source_page_ids':t['source_page_ids'],'response_type':'text','choices':[],'correct_choice_ids':[],
                'accepted_answers':[],'rubric':'','answer_status':'confirmed'} for t in payload['review_targets']]}
    g=Generator();pipeline=Pipeline(s,g)
    jid=pipeline.create_job(c,[p['id'] for p in ps],'examples','오답 복습',base,{'mode':'recall','count':8,'interactive':True})
    pipeline.tick();pipeline.tick()
    saved=s.one("SELECT result FROM units WHERE job_id=? AND status='complete'",(jid,))['result']
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='blocked'
    resume_job(s,jid)
    while pipeline.tick():pass
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete' and g.plans==1 and g.batches==3
    assert s.one('SELECT result FROM units WHERE job_id=? AND page_id=?',(jid,ps[0]['id']))['result']==saved
