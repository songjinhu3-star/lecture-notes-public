import json
import pytest
from test_improvements import owned
from app.ai_chat import StudyChat
from app.chat_actions import validate,inventory,execute
from app.store import dumps,uid

def action(**kwargs):
    return dict(type='create_job',kind='examples',job_id='',file_id='',page=1,ranges=[],
        instruction='객관식 20문제를 만들어줘',count=20,mode='recall',source_mode='material',summary_pages=None,**{})|kwargs

def test_chat_creates_interactive_quiz_once_without_existing_notes(owned):
    s,c,ps=owned
    a=action(ranges=[{'file_id':ps[0]['file_id'],'start':1,'end':1}])
    chat=StudyChat(s,lambda *args:(dumps({'answer':'문제 생성을 요청합니다.','actions':[a]}),{}))
    body={'question':'20문제 만들어줘','request_id':'create-quiz-from-chat'}
    mid=chat.submit(c,body)['id'];assert chat.tick()
    message=chat.messages(c)['messages'][0]
    assert message['status']=='complete' and len(message['actions'])==1
    receipt=message['actions'][0];assert receipt['status']=='complete'
    jid=receipt['result']['job_id'];job=s.one('SELECT * FROM jobs WHERE id=?',(jid,));cfg=json.loads(job['config'])
    assert job['kind']=='examples' and cfg['question_settings']['count']==20 and cfg['question_settings']['interactive']
    assert cfg['base_notes']=={} and s.one('SELECT count(*) n FROM jobs')['n']==1
    assert chat.submit(c,body)['id']==mid and not chat.tick()
    assert s.one('SELECT count(*) n FROM jobs')['n']==1
    chat.recover();assert not chat.tick()
    from app.engine import Pipeline
    class Generator:
        def call(self,job,pid,stage,schema,payload,images=(),role='detail'):
            if schema=='question_request_plan':
                return {'count':20,'mode':'recall','format_counts':[{'format':'객관식','count':20}],'reason':'사용자 요청','guidance':'객관식으로 생성'}
            assert schema=='interactive_questions'
            return {'questions':[{'mode':'recall','format':'객관식','question':f'{stage} 문제 {i}',
                'answer':'정답','explanation':'자료 근거','source_page_ids':[payload['sources'][0]['page_id']],
                'response_type':'single_choice','choices':[{'id':'A','text':'정답'},{'id':'B','text':'오답'}],
                'correct_choice_ids':['A'],'accepted_answers':[],'rubric':''} for i in range(payload['count'])]}
    pipeline=Pipeline(s,Generator())
    for _ in range(10):
        if not pipeline.tick():break
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete'
    questions=[q for u in s.all('SELECT result FROM units WHERE job_id=?',(jid,)) for q in json.loads(u['result'])['questions']]
    assert len(questions)==20 and all(q['response_type']=='single_choice' for q in questions)

def test_scope_validation_rejects_other_course_and_bad_ranges(owned):
    s,c,ps=owned;other=uid();s.execute('INSERT INTO courses VALUES(?,?,0,0)',(other,'other'))
    a=action(ranges=[{'file_id':ps[0]['file_id'],'start':1,'end':1}])
    with pytest.raises(ValueError):validate(s,other,a)
    with pytest.raises(ValueError):validate(s,c,action(ranges=[{'file_id':ps[0]['file_id'],'start':1,'end':999}]))
    with pytest.raises(ValueError):validate(s,c,action(type='shell',instruction='anything'))
    jid=execute(s,c,a)['job_id']
    with pytest.raises(ValueError):validate(s,other,action(type='open_job',job_id=jid))
    assert inventory(s,other,{'job_id':jid})['current_view'] is None

def test_delete_only_requests_confirmation_and_old_actions_never_replay(owned):
    s,c,ps=owned;fid=ps[0]['file_id']
    a=action(type='delete_file',file_id=fid)
    chat=StudyChat(s,lambda *args:(dumps({'answer':'삭제할 내용을 확인해 주세요.','actions':[a]}),{}))
    chat.submit(c,{'question':'자료 지워줘','request_id':'delete-confirmation'});chat.tick()
    m=chat.messages(c)['messages'][0]
    assert m['actions'][0]['status']=='confirmation' and s.one('SELECT status FROM files WHERE id=?',(fid,))['status']=='ready'
    assert not chat.tick()
    s.execute("UPDATE ai_chat_actions SET status='executing'")
    chat.recover();assert chat.messages(c)['messages'][0]['actions'][0]['status']=='interrupted'
    assert s.one('SELECT status FROM files WHERE id=?',(fid,))['status']=='ready'

def test_validation_is_all_or_nothing_and_action_errors_are_visible(owned):
    s,c,ps=owned
    good=action(ranges=[{'file_id':ps[0]['file_id'],'start':1,'end':1}])
    bad=action(type='open_file',file_id='other-file')
    chat=StudyChat(s,lambda *args:(dumps({'answer':'실행 요청','actions':[good,bad]}),{}))
    chat.submit(c,{'question':'생성하고 열어줘','request_id':'bad-target'});chat.tick()
    m=chat.messages(c)['messages'][0]
    assert '실행하지 못했습니다' in m['answer'] and not m['actions']
    assert s.one('SELECT count(*) n FROM jobs')['n']==0


@pytest.mark.parametrize('source_mode',['material','exam'])
def test_chat_exam_summary_routes_exam_ranges_and_completes(owned,source_mode):
    from test_exam_only import add_exam
    from test_summary_study import Study,drive
    from app.engine import Pipeline
    s,c,ps=owned;exam=add_exam(s,c)
    a=action(kind='summary',source_mode=source_mode,count=None,instruction='기출 관련 내용만 비교표와 서술형 대비 자료로 정리해줘',
             ranges=[{'file_id':exam,'start':1,'end':1}])
    chat=StudyChat(s,lambda *args:(dumps({'answer':'학습자료를 요청합니다.','actions':[a]}),{}))
    body={'question':'기출 보고 요점정리에서 만들어봐','request_id':'exam-study-from-chat'}
    mid=chat.submit(c,body)['id'];chat.tick()
    message=chat.messages(c)['messages'][0]
    assert '실행하지 못했습니다' not in message['answer']
    receipt=message['actions'][0];assert receipt['status']=='complete'
    jid=receipt['result']['job_id'];cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(jid,))['config'])
    assert {r['file_id'] for r in cfg['summary_exam_sources']}=={exam}
    assert {r['page_id'] for r in s.all('SELECT page_id FROM units WHERE job_id=?',(jid,))}=={p['id'] for p in ps}
    assert cfg['segment_ids'] and cfg['summary_settings']['version']=='revision-notebook.4'
    assert chat.submit(c,body)['id']==mid and not chat.tick()
    assert s.one("SELECT count(*) n FROM jobs WHERE kind='summary'")['n']==1
    g=Study([p['id'] for p in ps]);drive(Pipeline(s,g),s,jid)
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete'
    assert any(schema=='study_exam_topics' for schema,_,_ in g.payloads)


def test_summary_mixed_scope_keeps_explicit_material_and_exam_ranges(owned):
    from test_exam_only import add_exam
    s,c,ps=owned;exam=add_exam(s,c)
    a=action(kind='summary',instruction='이 기출로 대비 자료를 만들어줘',ranges=[
        {'file_id':exam,'start':1,'end':1},{'file_id':ps[0]['file_id'],'start':1,'end':1}])
    result,_=validate(s,c,a)
    assert result['page_ids']==[ps[0]['id']]
    jid=execute(s,c,a)['job_id'];cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(jid,))['config'])
    assert len(cfg['summary_exam_sources'])==1
    assert s.one('SELECT count(*) n FROM units WHERE job_id=?',(jid,))['n']==1
    with pytest.raises(ValueError):validate(s,c,a|{'ranges':[{'file_id':exam,'start':1,'end':999}]})
    other=uid();s.execute('INSERT INTO courses VALUES(?,?,0,0)',(other,'other'))
    with pytest.raises(ValueError):validate(s,other,a)
    s.execute("UPDATE files SET status='deleted' WHERE id=?",(exam,))
    with pytest.raises(ValueError):execute(s,c,a)


def test_exam_summary_empty_scope_uses_course_materials_and_missing_sources_error(owned):
    from test_exam_only import add_exam
    s,c,ps=owned
    a=action(kind='summary',source_mode='exam',instruction='기출만 대비하는 학습자료',ranges=[])
    with pytest.raises(ValueError,match='기출'):validate(s,c,a)
    exam=add_exam(s,c);result,_=validate(s,c,a)
    assert set(result['page_ids'])=={p['id'] for p in ps}
    assert len(result['summary_exam_page_ids'])==1
    for p in ps:s.execute("UPDATE files SET status='deleted' WHERE id=?",(p['file_id'],))
    with pytest.raises(ValueError,match='강의자료가 없습니다'):validate(s,c,a)


def test_explicit_exam_page_ids_enforce_course_and_subset(owned):
    from test_exam_only import add_exam
    from app.engine import Pipeline
    s,c,ps=owned;exam=add_exam(s,c)
    ep=s.one('SELECT id FROM pages WHERE file_id=?',(exam,))['id']
    p=Pipeline(s)
    with pytest.raises(ValueError):p.create_job(c,[ps[0]['id']],'summary','기출 정리',summary_settings={'exam_page_ids':['foreign']})
    with pytest.raises(ValueError):p.create_job(c,[ps[0]['id']],'summary','기출 정리',summary_settings={'exam_page_ids':[]})
    jid=p.create_job(c,[ps[0]['id']],'summary','선택한 자료 관련 정리',summary_settings={'exam_page_ids':[ep]})
    cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(jid,))['config'])
    assert [x['page_id'] for x in cfg['summary_exam_sources']]==[ep]
