import json
import pytest
from fastapi.testclient import TestClient
from test_improvements import owned, delete
from test_questions import completed_base
from app.engine import Pipeline
from app.store import Store, dumps
from app.main import create_app
from app.quiz import submit,question_id,normalize,response_spec,validate_interactive
from app.lifecycle import delete_saved_job


def fixture(owned,**fields):
    s,c,ps=owned;base=completed_base(s,c,ps)
    jid=Pipeline(s).create_job(c,[p['id'] for p in ps],'examples','',base,{'mode':'recall','count':1})
    q={'mode':'recall','question':'골라 보세요','answer':'가','explanation':'자료의 정의입니다.','source_page_ids':[ps[-1]['id']],
       'response_type':'single_choice','choices':[{'id':'A','text':'가'},{'id':'B','text':'나'}],'correct_choice_ids':['A'],'accepted_answers':[],'rubric':''}
    q.update(fields)
    s.execute("UPDATE jobs SET status='complete' WHERE id=?",(jid,))
    s.execute("UPDATE units SET status='complete' WHERE job_id=?",(jid,))
    s.execute('UPDATE units SET result=? WHERE job_id=? AND page_id=?',(dumps({'questions':[q]}),jid,ps[0]['id']))
    return s,jid,q


class Grader:
    def __init__(self,result=None):self.calls=[];self.result=result or {'verdict':'correct','feedback':'같은 뜻입니다.'}
    def call(self,*args,**kwargs):
        self.calls.append((args,kwargs))
        if isinstance(self.result,Exception):raise self.result
        return self.result


def answer(s,j,q,g,value,rid='request-0001'):
    return submit(s,g,j,question_id(q),{'answer':value,'request_id':rid})


def test_local_history_idempotency_and_reopen(owned):
    s,j,q=fixture(owned);g=Grader()
    wrong=answer(s,j,q,g,['B']);assert wrong['verdict']=='incorrect'
    assert answer(s,j,q,g,['B'])['id']==wrong['id']
    right=answer(s,j,q,g,['A'],'request-0002');assert right['verdict']=='correct' and not g.calls
    s=Store(s.root)
    with TestClient(create_app(s,False)) as client:
        data=client.get('/api/jobs/'+j).json();qs=[q for u in data['units'] for q in (u['result'] or {}).get('questions',[])]
        assert [a['verdict'] for a in qs[0]['quiz']['attempts']]==['incorrect','correct']
    with pytest.raises(ValueError):answer(s,j,q,g,['A'])
    delete_saved_job(s,j);assert not s.all('SELECT * FROM quiz_attempts')


def test_multiple_choices_and_validation(owned):
    s,j,q=fixture(owned,response_type='multiple_choice',correct_choice_ids=['A','B']);g=Grader()
    assert answer(s,j,q,g,['A'])['verdict']=='incorrect'
    assert answer(s,j,q,g,['B','A'],'request-0002')['verdict']=='correct'
    for value in ([],['Z'],['A','A'],'A'):
        with pytest.raises(ValueError):answer(s,j,q,g,value,'invalid-0000')
    assert not g.calls


def test_text_exact_semantic_and_failure_not_wrong(owned):
    s,j,q=fixture(owned,response_type='text',choices=[],correct_choice_ids=[],answer='x + 1');g=Grader()
    assert answer(s,j,q,g,' x + 1 ')['method']=='local'
    bad=Grader({'verdict':'incorrect','feedback':'연산 부호가 다릅니다.'})
    assert answer(s,j,q,bad,'x - 1','request-0002')['verdict']=='incorrect'
    assert bad.calls[0][0][3]=='quiz_grade'
    fail=answer(s,j,q,Grader(RuntimeError('private error')),'서술 답안','request-0003')
    assert fail['status']=='error' and fail['verdict'] is None and 'private' not in fail['feedback']
    review=answer(s,j,q,Grader({'verdict':'review','feedback':'문제가 모호합니다.'}),'다른 답안','request-0004')
    assert review['verdict']=='review'
    assert normalize('x-1')!=normalize('x+1') and normalize('A')!=normalize('a')


def test_question_survives_owner_page_deletion_with_history(owned):
    s,j,q=fixture(owned);answer(s,j,q,Grader(),['A'])
    owner=owned[2][0]['file_id'];delete(s,owner)
    assert answer(s,j,q,Grader(),['B'],'request-0002')['verdict']=='incorrect'
    assert len(s.all('SELECT * FROM quiz_attempts'))==2
    delete(s,owned[2][-1]['file_id'])
    assert not s.all('SELECT * FROM quiz_attempts')
    with pytest.raises(ValueError):answer(s,j,q,Grader(),['A'],'request-0003')


def test_pending_duplicate_and_restart(owned):
    s,j,q=fixture(owned,response_type='text',choices=[],correct_choice_ids=[])
    class Inflight(Grader):
        def call(self,*args,**kwargs):
            with pytest.raises(ValueError):answer(s,j,q,self,'다른 답','request-0002')
            with pytest.raises(ValueError):delete_saved_job(s,j)
            assert answer(s,j,q,self,'의미 답안')['status']=='pending'
            return super().call(*args,**kwargs)
    g=Inflight();assert answer(s,j,q,g,'의미 답안')['verdict']=='correct' and len(g.calls)==1
    s.execute("UPDATE quiz_attempts SET status='pending',verdict=NULL")
    Store(s.root).recover();a=s.one('SELECT * FROM quiz_attempts');assert a['status']=='error' and a['verdict'] is None


def test_http_forgery_empty_answer_and_saved_result(owned):
    s,j,q=fixture(owned);app=create_app(s,False);headers={'X-Notes-Client':'local'}
    with TestClient(app) as client:
        path='/api/jobs/'+j+'/quiz/'+question_id(q)+'/answer';body={'answer':['A'],'request_id':'request-0001'}
        assert client.post(path,json=body).status_code==403
        assert client.post(path.replace(question_id(q),'forged'),json=body,headers=headers).status_code==400
        assert client.post(path,json={**body,'answer':[]},headers=headers).status_code==400
        assert client.post(path,json=body,headers=headers).json()['verdict']=='correct'


def test_new_schema_legacy_adapters_and_validation(owned):
    s,j,q=fixture(owned);validate_interactive(q)
    with pytest.raises(ValueError):validate_interactive({**q,'correct_choice_ids':['C']})
    assert response_spec({'format':'OX','question':'맞는가?','answer':'O. 맞습니다.'})['correct_choice_ids']==['O']
    assert response_spec({'question':'고르세요\nA. 가\nB. 나','answer':'B'})['correct_choice_ids']==['2']
    assert response_spec({'question':'고르세요','answer':'서술 정답'})['response_type']=='text'
    from app.questions import settings
    assert settings({'mode':'recall','count':2,'interactive':True})['quiz_version']==1


def test_interactive_generation_uses_structured_choices(owned):
    s,c,ps=owned;base=completed_base(s,c,ps)
    class Generator:
        def call(self,job,pid,stage,schema,payload,**kw):
            assert schema=='interactive_questions' and 'interactive_rules' in payload
            return {'questions':[{'mode':'recall','format':'객관식','question':'하나를 고르세요','answer':'가','explanation':'정의',
                'source_page_ids':[ps[0]['id']],'response_type':'single_choice','choices':[{'id':'A','text':'가'},{'id':'B','text':'나'}],
                'correct_choice_ids':['A'],'accepted_answers':[],'rubric':''}]}
    p=Pipeline(s,Generator());j=p.create_job(c,[ps[0]['id']],'examples','',base,{'mode':'recall','count':1,'formats':['객관식'],'interactive':True})
    while p.tick():pass
    assert s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='complete'

@pytest.mark.parametrize('kind',['single_choice','multiple_choice','text'])
def test_unknown_is_durable_local_and_idempotent(owned,kind):
    fields={'response_type':kind}
    if kind=='text': fields.update(choices=[],correct_choice_ids=[])
    s,j,q=fixture(owned,**fields);g=Grader()
    value={'unknown':True}
    a=answer(s,j,q,g,value)
    assert a['status']=='graded' and a['verdict']=='incorrect' and a['method']=='local'
    assert a['answer']==value and not g.calls
    assert answer(s,j,q,g,value)['id']==a['id']
    assert json.loads(Store(s.root).one('SELECT answer FROM quiz_attempts')['answer'])==value
    with pytest.raises(ValueError):answer(s,j,q,g,{'unknown':False},'request-bad0')


def test_star_shared_across_clients_and_preserves_attempts(owned):
    s,j,q=fixture(owned);qid=question_id(q)
    answer(s,j,q,Grader(),['B'])
    headers={'X-Notes-Client':'local'}
    path=f'/api/jobs/{j}/quiz/{qid}/star'
    def saved(client):
        return next(q['quiz'] for u in client.get('/api/jobs/'+j).json()['units'] for q in (u['result'] or {}).get('questions',[]))
    with TestClient(create_app(s,False)) as first:
        assert first.post(path,json={'starred':True}).status_code==403
        assert first.post(path,json={'starred':'yes'},headers=headers).status_code==400
        assert first.post(path.replace(qid,'forged'),json={'starred':True},headers=headers).status_code==400
        for _ in range(2):assert first.post(path,json={'starred':True},headers=headers).json()=={'starred':True}
        assert len(s.all('SELECT * FROM quiz_stars'))==1
        with TestClient(create_app(Store(s.root),False)) as second:
            state=saved(second);assert state['starred'] and len(state['attempts'])==1
            assert second.post(path,json={'starred':False},headers=headers).json()=={'starred':False}
        state=saved(first);assert not state['starred'] and state['attempts'][0]['verdict']=='incorrect'
        first.post(path,json={'starred':True},headers=headers)
    delete_saved_job(s,j)
    assert not s.all('SELECT * FROM quiz_stars')


def test_star_follows_question_surviving_owner_page_deletion(owned):
    from app.quiz import set_star
    s,j,q=fixture(owned);qid=question_id(q)
    set_star(s,j,qid,{'starred':True})
    delete(s,owned[2][0]['file_id'])
    assert s.one('SELECT * FROM quiz_stars WHERE job_id=? AND question_id=?',(j,qid))
    delete(s,owned[2][-1]['file_id'])
    assert not s.all('SELECT * FROM quiz_stars')
