import json
import pytest
from fastapi.testclient import TestClient
from test_improvements import owned,job,delete
from app.engine import Pipeline
from app.main import create_app
from app.questions import settings,plan,validate_questions
from app.providers import Blocked
from app.lifecycle import resume_job


class Questions:
    def __init__(self):self.sent=[];self.fail_second=False
    def call(self,job,pid,stage,schema,payload,images=(),role='detail'):
        assert schema=='question_set'
        self.sent.append(payload)
        if self.fail_second and len(self.sent)==2:raise Blocked('temporary test failure')
        count=payload['count'];serial=len(self.sent)
        return {'questions':[{'mode':payload['mode'],'question':f'Question {serial}-{i}',
                 'answer':'Answer','explanation':'Because the supplied definition applies.',
                 'source_page_ids':[payload['sources'][-1]['page_id']]} for i in range(count)]}


def completed_base(s,c,ps):
    base=job(s,c,ps);s.execute("UPDATE jobs SET status='complete' WHERE id=?",(base['id'],))
    s.execute("UPDATE units SET status='no_notes',notes='[]' WHERE job_id=?",(base['id'],))
    return base['id']


@pytest.mark.parametrize('mode',['recall','reasoning'])
def test_exact_total_scope_type_and_request(owned,mode):
    s,c,ps=owned;base=completed_base(s,c,ps);g=Questions();p=Pipeline(s,g)
    jid=p.create_job(c,[ps[0]['id']],'examples','한국어 단답형으로',base,{'mode':mode,'count':7})
    while p.tick():pass
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete'
    qs=[q for u in s.all('SELECT result FROM units WHERE job_id=?',(jid,)) for q in json.loads(u['result'])['questions']]
    assert len(qs)==7 and len(g.sent)==2
    assert all(q['mode']==mode and q['source_page_ids']==[ps[0]['id']] for q in qs)
    assert all(x['instruction']=='한국어 단답형으로' and {z['page_id'] for z in x['sources']}=={ps[0]['id']} for x in g.sent)
    assert not s.all('SELECT * FROM calls')


def test_batch_resume_keeps_completed_questions(owned):
    s,c,ps=owned;base=completed_base(s,c,ps);g=Questions();g.fail_second=True;p=Pipeline(s,g)
    jid=p.create_job(c,[ps[0]['id']],'examples','',base,{'mode':'reasoning','count':7})
    p.tick();assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='blocked'
    assert len(json.loads(s.one('SELECT result FROM units WHERE job_id=?',(jid,))['result'])['questions'])==4
    resume_job(s,jid)
    while p.tick():pass
    assert len(g.sent)==3
    assert len(json.loads(s.one('SELECT result FROM units WHERE job_id=?',(jid,))['result'])['questions'])==7


def test_range_groups_cover_selected_pages_and_total():
    for size,count in [(1,100),(20,2),(23,17),(4,10)]:
        pages=[{'id':str(i)} for i in range(size)];groups=plan(pages,count)
        assert sum(g['count'] for g in groups.values())==count
        assert [p for g in groups.values() for p in g['page_ids']]==[p['id'] for p in pages]


@pytest.mark.parametrize('count',[0,101,True,1.5,'10'])
def test_reject_invalid_count(count):
    with pytest.raises(ValueError):settings({'mode':'recall','count':count})


def test_reject_wrong_count_type_or_outside_source():
    q={'mode':'recall','question':'Q','answer':'A','explanation':'E','source_page_ids':['p']}
    validate_questions({'questions':[q]},1,{'p'},'recall',[])
    for count,allowed,mode,old in [(2,{'p'},'recall',[]),(1,{'z'},'recall',[]),(1,{'p'},'reasoning',[]),(1,{'p'},'recall',[q])]:
        with pytest.raises(ValueError):validate_questions({'questions':[q]},count,allowed,mode,old)
    with pytest.raises(ValueError):validate_questions({'questions':[{**q,'question':'2. Q'}]},1,{'p'},'recall',[{**q,'question':'1. Q'}])


def test_http_receipt_and_reuse_for_all_buttons(owned):
    s,c,ps=owned;base=completed_base(s,c,ps);headers={'X-Notes-Client':'local'}
    with TestClient(create_app(s,False)) as client:
        for kind in ('notes','summary','examples'):
            body={'kind':kind,'instruction':'요청 적용 확인','page_ids':[ps[0]['id']],'base_job':base,
                  'question_settings':{'mode':'recall','count':3}}
            r=client.post('/api/courses/'+c+'/jobs',json=body,headers=headers)
            assert r.status_code==200;r=r.json()
            assert r['instruction']==body['instruction'] and r['kind']==kind and not r['reused']
            assert client.post('/api/courses/'+c+'/jobs',json=body,headers=headers).json()['reused']
            d=client.get('/api/jobs/'+r['id']).json()
            assert d['job']['instruction']==body['instruction']
            if kind=='examples':assert d['job']['question_settings']['count']==3


def test_deleting_cited_source_removes_question_on_another_page(owned):
    s,c,ps=owned;base=completed_base(s,c,ps);g=Questions();p=Pipeline(s,g)
    jid=p.create_job(c,[x['id'] for x in ps],'examples','',base,{'mode':'recall','count':2})
    while p.tick():pass
    unit=s.one('SELECT * FROM units WHERE job_id=? AND ordinal=0',(jid,))
    qs=json.loads(unit['result'])['questions'];cited=qs[0]['source_page_ids'][0]
    assert cited!=unit['page_id']
    delete(s,s.one('SELECT file_id FROM pages WHERE id=?',(cited,))['file_id'])
    assert json.loads(s.one('SELECT result FROM units WHERE job_id=? AND page_id=?',(jid,unit['page_id']))['result'])['questions']==[]
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='partial'


def test_deleting_storage_page_keeps_questions_from_surviving_source(owned):
    s,c,ps=owned;base=completed_base(s,c,ps);g=Questions();p=Pipeline(s,g)
    jid=p.create_job(c,[x['id'] for x in ps],'examples','',base,{'mode':'recall','count':2})
    while p.tick():pass
    unit=s.one('SELECT * FROM units WHERE job_id=? AND ordinal=0',(jid,))
    qs=json.loads(unit['result'])['questions'];cited=qs[0]['source_page_ids'][0]
    assert cited!=unit['page_id']
    delete(s,s.one('SELECT file_id FROM pages WHERE id=?',(unit['page_id'],))['file_id'])
    survivor=s.one('SELECT result FROM units WHERE job_id=? AND page_id=?',(jid,cited))
    assert json.loads(survivor['result'])['questions']==qs

class RequestPlanner:
    def __init__(self, fail_generation=False):
        self.sent=[];self.fail_generation=fail_generation
    def call(self,job,pid,stage,schema,payload,images=(),role='detail'):
        self.sent.append((schema,payload))
        if schema=='question_request_plan':
            return {'count':7,'mode':'reasoning','format_counts':[{'format':'서술형','count':5},{'format':'OX형','count':2}],
                    'reason':'핵심 개념의 응용과 비교를 위해 7개로 구성합니다.','guidance':'빈칸을 제외하고 이유와 비교에 집중한다.'}
        if self.fail_generation:
            self.fail_generation=False
            raise Blocked('resume test')
        assert schema=='formatted_questions' and payload['request_plan']['count']==7
        return {'questions':[{'mode':payload['mode'],'format':f,'question':f'Question {len(self.sent)}-{i}',
                 'answer':'정답','explanation':'자료 설명','source_page_ids':[payload['sources'][0]['page_id']]}
                 for i,f in enumerate(payload['format_plan'])]}


def test_request_plan_overrides_count_formats_and_survives_resume(owned):
    s,c,ps=owned;base=completed_base(s,c,ps);g=RequestPlanner(True);p=Pipeline(s,g)
    opts={'mode':'recall','count':10,'formats':['빈칸형'],'request_priority':True}
    instruction='문제 수는 자료에 맞게 알아서 정해줘. 빈칸 제외, 적절한 유형을 섞고 응용 위주로.'
    jid=p.create_job(c,[x['id'] for x in ps],'examples',instruction,base,opts)
    p.tick();assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='blocked'
    cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(jid,))['config'])
    assert cfg['question_settings']['count']==7 and cfg['question_settings']['mode']=='reasoning'
    assert cfg['question_settings']['formats']==['서술형','OX형']
    assert sum(x['count'] for x in cfg['question_plan'].values())==7
    assert cfg['question_format_plan'].count('서술형')==5
    resume_job(s,jid)
    while p.tick():pass
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete'
    assert [x[0] for x in g.sent].count('question_request_plan')==1
    qs=[q for u in s.all('SELECT result FROM units WHERE job_id=?',(jid,)) for q in json.loads(u['result'])['questions']]
    assert len(qs)==7 and sum(q['format']=='OX형' for q in qs)==2
    assert all(x[1]['instruction']==instruction for x in g.sent)
    assert p.create_job(c,[x['id'] for x in ps],'examples',instruction,base,opts)==jid
    with TestClient(create_app(s,False)) as client:
        data=client.get('/api/jobs/'+jid).json()
        assert data['job']['question_request_plan']['count']==7


def test_invalid_request_plan_is_not_used(owned):
    s,c,ps=owned;base=completed_base(s,c,ps)
    class Invalid(RequestPlanner):
        def call(self,*a,**kw):
            v=super().call(*a,**kw);v['count']=101;return v
    g=Invalid();p=Pipeline(s,g)
    jid=p.create_job(c,[ps[0]['id']],'examples','적절하게 정해줘',base,{'mode':'recall','count':10,'request_priority':True})
    p.tick()
    assert len(g.sent)==1 and g.sent[0][0]=='question_request_plan'
    cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(jid,))['config'])
    assert 'question_request_plan' not in cfg and cfg['question_settings']['count'] is None
    assert cfg['question_settings']['count_policy']=='auto'


def test_no_request_skips_planning_and_keeps_manual_settings(owned):
    s,c,ps=owned;base=completed_base(s,c,ps);g=Questions();p=Pipeline(s,g)
    jid=p.create_job(c,[ps[0]['id']],'examples','',base,{'mode':'recall','count':3,'request_priority':True})
    while p.tick():pass
    assert len(g.sent)==1 and g.sent[0]['count']==3
    assert 'request_priority' not in json.loads(s.one('SELECT config FROM jobs WHERE id=?',(jid,))['config'])['question_settings']
