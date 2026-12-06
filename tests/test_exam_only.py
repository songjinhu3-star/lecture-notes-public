import json
import pytest
from fastapi.testclient import TestClient
from test_improvements import owned, delete
from test_questions import completed_base
from test_exams import upload
from app.documents import ingest
from app.engine import Pipeline
from app.main import create_app
from app.questions import settings, explicit_count
from app.providers import Blocked
from app.lifecycle import resume_job


class ExamSource:
    def __init__(self,count=10,fail=False):self.sent=[];self.count=count;self.fail=fail
    def call(self,job,pid,stage,schema,payload,images=(),role='detail'):
        self.sent.append((schema,payload,len(images)))
        if schema=='exam_types':return {'types':[],'uncertainties':[]}
        if schema=='exam_question_inventory':
            return {'items':[{'question':f'기출 문항 {i+1}: 값을 쓰세요.','answer':str(i),
                'visual_context':'','format':'서답형(단답)','source_page_ids':[pid]} for i in range(7)],'uncertainties':[]}
        if schema=='question_request_plan':
            return {'count':self.count,'mode':'recall','format_counts':[{'format':'서답형(단답)','count':self.count}],
                    'reason':'기출을 보고 구성했습니다.','guidance':'기출의 개념을 확인한다.'}
        assert schema=='interactive_questions'
        if self.fail:self.fail=False;raise Blocked('test pause')
        return {'questions':[{'mode':payload['mode'],'format':f,'question':
                payload['exam_questions'][i]['question'] if payload.get('exam_questions') and '각 항목마다' in payload.get('exam_rules','') else f'새 문항 {len(self.sent)}-{i}',
                'answer':'답','explanation':'AI 풀이','source_page_ids':[payload['sources'][0]['page_id']],
                'response_type':'text','choices':[],'correct_choice_ids':[],'accepted_answers':[],'rubric':''}
                for i,f in enumerate(payload['format_plan'])]}


def add_exam(s,c):
    with TestClient(create_app(s,False)) as client:fid=upload(client,c,'exam.txt',b'Q1 Q2 Q3 Q4 Q5 Q6 Q7')
    ingest(s,s.one('SELECT * FROM files WHERE id=?',(fid,)))
    return fid


def results(s,j):
    return [q for u in s.all('SELECT result FROM units WHERE job_id=? ORDER BY ordinal',(j,)) for q in json.loads(u['result'] or '{}').get('questions',[])]


def test_exam_only_without_pages_count_or_notes_uses_actual_exam_count_and_resume(owned):
    s,c,ps=owned;fid=add_exam(s,c);g=ExamSource(fail=True);p=Pipeline(s,g)
    # Deliberately conflicting UI defaults and no source page/base-note selection.
    opts={'source_mode':'material','mode':'recall','count':10,'interactive':True}
    j=p.create_job(c,[],'examples','기출들만 가지고 하나도 빠짐없이 원문 그대로 만들어줘',question_settings=opts)
    while p.tick():
        if s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='blocked':break
    assert s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='blocked'
    cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(j,))['config'])
    assert cfg['question_settings']['count']==7 and cfg['base_notes']=={} and cfg['segment_ids']==[]
    assert {r['file_id'] for r in s.all("SELECT * FROM job_files WHERE job_id=? AND kind='exam'",(j,))}=={fid}
    # Question scope remains the exam; lecture/script files may support answers.
    assert all(p['file_id']==fid for p in s.all('SELECT p.file_id FROM units u JOIN pages p ON p.id=u.page_id WHERE u.job_id=?',(j,)))
    resume_job(s,j)
    while p.tick():pass
    assert len(results(s,j))==7
    assert [q['question'] for q in results(s,j)]==[f'기출 문항 {i+1}: 값을 쓰세요.' for i in range(7)]
    assert sum(schema=='exam_question_inventory' for schema,_,_ in g.sent)==1
    assert all(not card['verified_notes'] for schema,payload,_ in g.sent if schema=='interactive_questions' for card in payload['sources'])
    assert p.create_job(c,[],'examples','기출들만 가지고 하나도 빠짐없이 원문 그대로 만들어줘',question_settings=opts)==j
    delete(s,fid);assert not results(s,j)
    assert not json.loads(s.one('SELECT config FROM jobs WHERE id=?',(j,))['config']).get('exam_inventory')


def test_exam_auto_count_and_missing_exam_error(owned):
    s,c,ps=owned;p=Pipeline(s,ExamSource(count=6));opts={'source_mode':'exam','count':None,'mode':'recall','interactive':True}
    with pytest.raises(ValueError,match='기출'):p.create_job(c,[],'examples',question_settings=opts)
    add_exam(s,c);j=p.create_job(c,[],'examples',question_settings=opts)
    while p.tick():pass
    assert len(results(s,j))==6
    planner=next(v for schema,v,_ in p.gateway.sent if schema=='question_request_plan')
    assert planner['defaults']['count'] is None and planner['required_count'] is None and planner['original_exam_count']==7


def test_exam_inventory_leaves_other_pages_schedulable(owned):
    s,c,ps=owned;add_exam(s,c)
    with TestClient(create_app(s,False)) as client:fid=upload(client,c,'second-exam.txt',b'Additional exam question')
    ingest(s,s.one('SELECT * FROM files WHERE id=?',(fid,)))
    g=ExamSource(count=20);p=Pipeline(s,g)
    jid=p.create_job(c,[],'examples','기출만 보고 20개 만들어줘',question_settings={'mode':'recall','count':10,'interactive':True})
    for _ in range(10):
        if not p.tick():break
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete'
    assert len(results(s,jid))==20
    assert sum(schema=='exam_question_inventory' for schema,_,_ in g.sent)==2


def test_numeric_request_beats_ui_and_incorrect_model_plan(owned):
    s,c,ps=owned;base=completed_base(s,c,ps);g=ExamSource(count=10);p=Pipeline(s,g)
    j=p.create_job(c,[ps[0]['id']],'examples','3문제로 만들어줘',base,{'mode':'recall','count':50,'interactive':True})
    while p.tick():pass
    assert len(results(s,j))==3
    cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(j,))['config'])
    assert cfg['question_settings']['count']==cfg['question_request_plan']['count']==3
    assert sum(r['count'] for r in cfg['question_request_plan']['format_counts'])==3


@pytest.mark.parametrize('text,count',[
    ('20문제로 만들어줘',20),('10문제 말고 7문제로',7),('문제수는 15개',15),
    ('객관식 12문제 서술형 3문제',15),('20개로 만들어줘',20),('틀린문제1:새로운문제2 비율로',None)])
def test_explicit_count_rules(text,count):assert explicit_count(text)==count


def test_delegated_count_drops_ui_default_and_rejects_invalid_explicit_count():
    cfg=settings({'mode':'recall','count':50},'문제수를 다르게 구성하고 적절하게 정해줘')
    assert cfg['count'] is None and cfg['request_priority']
    with pytest.raises(ValueError):settings({'mode':'recall','count':10},'101문제 만들어줘')


@pytest.mark.parametrize('instruction,planned,expected',[
    ('20개만들어라',10,20),
    ('너 자의대로 만들어라',33,33),
    ('네 판단대로 만들어줘',40,40),
    ('알아서 문제를 구성해줘',33,33),
    ('문제 수는 신경쓰지 말고 적절하게 정해줘',40,40),
    ('너 자의대로 구성하되 총 20문제 만들어줘',33,20),
])
def test_written_request_overrides_ten_through_generation(owned,instruction,planned,expected):
    s,c,ps=owned;base=completed_base(s,c,ps);g=ExamSource(count=planned);p=Pipeline(s,g)
    j=p.create_job(c,[ps[0]['id']],'examples',instruction,base,
                   {'mode':'recall','count':10,'interactive':True,'request_priority':True})
    while p.tick():pass
    assert s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='complete'
    assert len(results(s,j))==expected
    planner=next(payload for schema,payload,_ in g.sent if schema=='question_request_plan')
    if expected!=20:
        assert planner['defaults']['count'] is None and planner['required_count'] is None
    else:assert planner['required_count']==20


@pytest.mark.parametrize('instruction',['','난이도만 알아서 정해줘','문제 유형만 적절하게 바꿔줘'])
def test_unrelated_requests_keep_count_default(instruction):
    cfg=settings({'mode':'recall','count':10,'request_priority':True},instruction)
    assert cfg['count']==10 and cfg['count_policy']=='fixed'


def test_scanned_exam_is_read_as_image_and_can_start_through_http_without_lecture(owned):
    import io
    from PIL import Image
    s,c,ps=owned;data=io.BytesIO();Image.new('RGB',(320,480),'white').save(data,format='PNG')
    with TestClient(create_app(s,False)) as client:
        fid=upload(client,c,'exam-photo.png',data.getvalue())
        ingest(s,s.one('SELECT * FROM files WHERE id=?',(fid,)))
        response=client.post('/api/courses/'+c+'/jobs',json={'kind':'examples','instruction':'기출만으로 2문제 만들어줘',
            'question_settings':{'source_mode':'exam','mode':'recall','count':None,'interactive':True}},headers={'X-Notes-Client':'local'})
        assert response.status_code==200,response.text
        jid=response.json()['id']
    g=ExamSource();p=Pipeline(s,g)
    while p.tick():pass
    assert len(results(s,jid))==2
    assert next(n for schema,_,n in g.sent if schema=='exam_question_inventory')==1


def test_unreadable_exam_stops_without_generating_invented_questions(owned):
    s,c,ps=owned;add_exam(s,c)
    class Unreadable(ExamSource):
        def call(self,*a,**kw):
            value=super().call(*a,**kw)
            if a[3]=='exam_question_inventory':value['uncertainties']=['2번의 조건을 읽을 수 없습니다.']
            return value
    g=Unreadable();p=Pipeline(s,g)
    jid=p.create_job(c,[],'examples','기출만 전부 만들어줘',question_settings={'mode':'recall','count':None})
    while p.tick():pass
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='blocked'
    assert not results(s,jid)
    assert not any(schema in ('interactive_questions','question_request_plan') for schema,_,_ in g.sent)


def test_adaptation_skips_only_unreadable_items_and_reuses_analysis(owned):
    s,c,ps=owned;add_exam(s,c)
    class Adapt(ExamSource):
        def call(self,*args,**kwargs):
            if args[3]=='exam_adaptation_check':
                self.sent.append((args[3],args[4],0))
                return {'decisions':[{'item_number':i,'use':i!=2,'reason':'판독 가능' if i!=2 else '필수 조건 판독 불가'} for i in range(1,8)],'notices':['시험 후기의 문제 예시를 참고함']}
            v=super().call(*args,**kwargs)
            if args[3]=='exam_question_inventory':v['uncertainties']=['시험 후기라 번호·배점 없음','2번 조건 판독 불가','정답 미검증']
            return v
    g=Adapt(count=4,fail=True);p=Pipeline(s,g)
    j=p.create_job(c,[],'examples','기출 전체를 예시로 삼아 약간 변형해줘',question_settings={'source_mode':'exam','mode':'recall','count':None,'interactive':True})
    while p.tick():
        if s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='blocked':break
    cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(j,))['config'])
    assert cfg['exam_use']=='adaptation' and cfg['question_settings']['count']==4
    assert cfg['exam_source_notices'][0]['skipped']==1
    assert len(next(iter(cfg['exam_inventory'].values())))==6
    resume_job(s,j)
    while p.tick():pass
    assert len(results(s,j))==4
    assert sum(schema=='exam_question_inventory' for schema,_,_ in g.sent)==1
    assert sum(schema=='exam_adaptation_check' for schema,_,_ in g.sent)==1
    payload=next(v for schema,v,_ in g.sent if schema=='interactive_questions')
    assert all('기출 문항 2:' not in q['question'] for q in payload['exam_questions'])
    assert payload['exam_source_notices'] and '미검증 참고 답안' in payload['exam_rules']
    with TestClient(create_app(s,False)) as client:assert client.get('/api/jobs/'+j).json()['job']['exam_source_notices'][0]['skipped']==1


def test_adaptation_all_unreadable_stops_and_original_request_stays_strict(owned):
    from app.exam_questions import adaptation_requested
    assert not adaptation_requested('원문 그대로, 변형하지마')
    assert not adaptation_requested('변형 없이 그대로')
    assert adaptation_requested('원문 재현에 그치지 말고 변형 문제를 만들어줘')
    s,c,ps=owned;add_exam(s,c)
    class NoReadable(ExamSource):
        def call(self,*args,**kwargs):
            if args[3]=='exam_adaptation_check':return {'decisions':[{'item_number':i,'use':False,'reason':'주제 판독 불가'} for i in range(1,8)],'notices':[]}
            v=super().call(*args,**kwargs)
            if args[3]=='exam_question_inventory':v['uncertainties']=['모두 판독 불가']
            return v
    g=NoReadable();p=Pipeline(s,g);j=p.create_job(c,[],'examples','기출로 변형 문제 만들어줘',question_settings={'source_mode':'exam','mode':'recall','count':None})
    while p.tick():pass
    assert s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='blocked'
    assert not results(s,j) and not any(schema=='question_request_plan' for schema,_,_ in g.sent)
