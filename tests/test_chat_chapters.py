import json
import pytest
from app.ai_chat import StudyChat
from app.chat_actions import prepare
from app.store import dumps
from test_exam_only import add_exam
from test_improvements import owned


def test_sidebar_tracks_four_chapters_across_requests_and_restart(owned):
    store,course,_=owned
    file_id=add_exam(store,course)
    other=add_distinct_exam(store,course)
    chapters=[dict(label=f'{n}장',file_id=file_id,start=1,end=1,instruction=f'{n}장 단답형만 2문제',
                   count=2,mode='recall',existing_job_id='') for n in range(1,5)]
    def answer(*args):
        return dumps({'answer':'장별로 접수합니다.','actions':[dict(type='ensure_example_chapters',chapters=chapters)]}),{}
    chat=StudyChat(store,answer)
    def submit(key):
        chat.submit(course,dict(question='Ⅰ~Ⅳ장 예제를 따로 만들어줘',request_id=key))
        assert chat.tick()
        actions=chat.messages(course)['messages'][-1]['actions']
        assert [a['title'] for a in actions]==[c['label']+' 예제' for c in chapters]
        return [a['result']['job_id'] for a in actions]
    jobs=submit('chapter-test-one')
    assert len(set(jobs))==4
    assert not store.one('SELECT 1 FROM units u JOIN pages p ON p.id=u.page_id WHERE p.file_id=?',(other,))
    for job,status in zip(jobs,['complete','running','failed','queued']):
        store.execute('UPDATE jobs SET status=? WHERE id=?',(status,job))
    for chapter,job in zip(chapters,jobs):
        chapter['existing_job_id']=job
    assert submit('chapter-test-two')==jobs
    assert [store.one('select status from jobs where id=?',(j,))['status'] for j in jobs]==['complete','running','queued','queued']
    assert store.one('SELECT COUNT(*) n FROM jobs WHERE kind=?',('examples',))['n']==4
    store.execute("UPDATE jobs SET status='blocked',error='questions:item:0: 최대 3회' WHERE id=?",(jobs[2],))
    chat.recover()
    assert chat.tick()
    assert store.one('SELECT status FROM jobs WHERE id=?',(jobs[2],))['status']=='queued'
    store.execute("UPDATE jobs SET status='blocked' WHERE id=?",(jobs[2],))
    assert not chat.tick()
    assert chat.messages(course)['messages'][-1]['actions'][2]['job_status']=='blocked'


def add_distinct_exam(store,course):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.documents import ingest
    from test_exams import upload
    with TestClient(create_app(store,False)) as client:
        fid=upload(client,course,'other.txt',b'Other question')
    ingest(store,store.one('SELECT * FROM files WHERE id=?',(fid,)))
    return fid


def test_sidebar_recovers_pending_chapters_and_rejects_duplicate_labels(owned):
    store,course,pages=owned
    chat=StudyChat(store)
    chapter=dict(label='Ⅱ장',file_id=pages[0]['file_id'],start=1,end=1,instruction='2장 연습',
                 existing_job_id='',count=None,mode='recall')
    with pytest.raises(ValueError,match='두 번'):
        prepare(store,course,[dict(type='ensure_example_chapters',chapters=[chapter,chapter|{'label':'제2장'}])])
    mid=chat.submit(course,dict(question='장별 예제',request_id='chapter-restart'))['id']
    spec,title=prepare(store,course,[dict(type='ensure_example_chapters',chapters=[chapter])])[0]
    store.execute("UPDATE ai_chat_messages SET status='running' WHERE id=?",(mid,))
    store.execute("INSERT INTO ai_chat_actions(id,message_id,course_id,title,spec,status,created) VALUES('action',?,?,?,?,'executing',0)",
                  (mid,course,title,json.dumps(spec)))
    chat.recover()
    assert chat.tick() and not chat.tick()
    assert chat.messages(course)['messages'][0]['actions'][0]['result']['chapter']=='Ⅱ장'
