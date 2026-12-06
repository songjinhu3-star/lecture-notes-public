import json
import pytest
from fastapi.testclient import TestClient
from test_improvements import owned
from test_questions import completed_base
from app.store import dumps,uid
from app.ai_chat import StudyChat,cli_command,cli_env,ChatInterrupted
from app.chat_context import context_for
from app.main import create_app
from app.engine import Pipeline
from app.quiz import question_id


def saved_quiz(s,c,ps):
    base=completed_base(s,c,ps)
    jid=Pipeline(s).create_job(c,[ps[0]['id']],'examples','',base,{'mode':'recall','count':2})
    qs=[{'question':'개념 '+str(i),'answer':'답','explanation':'설명','source_page_ids':[ps[0]['id']],'choices':[]} for i in range(2)]
    s.execute("UPDATE units SET result=?,status='complete' WHERE job_id=?",(dumps({'questions':qs}),jid))
    s.execute("UPDATE jobs SET status='complete' WHERE id=?",(jid,))
    for index,verdict in [(0,'incorrect'),(0,'correct'),(1,'incorrect')]:
        s.execute("INSERT INTO quiz_attempts(id,job_id,question_id,request_id,answer,status,verdict,feedback,method,created) VALUES(?,?,?,?,?,'graded',?,'설명','exact',?)",
                  (uid(),jid,question_id(qs[index]),uid(),dumps({'unknown':True} if index==1 else '내 답'),verdict,s.one('SELECT count(*) n FROM quiz_attempts')['n']))
    return jid,qs


def test_course_data_wrong_history_and_current_question(owned):
    s,c,ps=owned;jid,qs=saved_quiz(s,c,ps)
    snap,page=context_for(s,c,'틀린 문제',{'job_id':jid,'question_id':question_id(qs[1])})
    assert len(snap['files'])==3 and snap['quiz_stats']=={'correct':1,'incorrect':1,'ever_wrong':2}
    assert snap['wrong_questions_total']==2 and snap['screen']['question']==qs[1]['question'] and page is None
    assert snap['screen']['attempts'][-1]['answer']=={'unknown':True}
    other=uid();s.execute('INSERT INTO courses VALUES(?,?,0,0)',(other,'다른 과목'))
    snap,page=context_for(s,other,'틀린 문제',{'job_id':jid,'question_id':question_id(qs[1]),'page_id':ps[0]['id']})
    assert snap['screen'] is None and not snap['files'] and not snap['wrong_questions'] and page is None


def test_request_dedupe_history_image_and_no_automatic_retry(owned):
    s,c,ps=owned;sent=[]
    def runner(prompt,model,image,workspace,cancelled,effort):
        sent.append((prompt,image));return '답변입니다.',{'input_tokens':20,'output_tokens':5}
    chat=StudyChat(s,runner)
    body={'question':'지금 화면 설명','request_id':'request-001','screen':{'page_id':ps[0]['id']}}
    first=chat.submit(c,body);assert chat.submit(c,body)['id']==first['id']
    with pytest.raises(ValueError):chat.submit(c,{**body,'request_id':'other-request'})
    assert chat.tick() and not chat.tick()
    assert sent[0][1].startswith(b'\x89PNG')
    assert chat.messages(c)['messages'][0]['status']=='complete'
    chat.submit(c,{'question':'쉽게 다시 설명','request_id':'request-002'})
    chat.tick();assert '답변입니다.' in sent[1][0]
    failed=chat.submit(c,{'question':'중단 테스트','request_id':'request-003'})
    chat.runner=lambda *args:(_ for _ in ()).throw(ChatInterrupted())
    chat.tick();assert not chat.tick()
    assert chat.messages(c)['messages'][-1]['status']=='interrupted'
    assert chat.submit(c,{'question':'중단 테스트','request_id':'request-003'})['id']==failed['id']


def test_full_wrong_and_starred_records_reach_model_without_25_or_3_limits(owned):
    s,c,ps=owned;jid,qs=saved_quiz(s,c,ps)
    for i in range(60):
        q={'question':f'전체 전달 문항 {i}','answer':'정답','explanation':'전체 해설','source_page_ids':[ps[0]['id']],
           'choices':[{'id':'A','text':'선택지'}],'correct_choice_ids':['A']}
        qs.append(q)
        s.execute("INSERT INTO quiz_attempts(id,job_id,question_id,request_id,answer,status,verdict,feedback,method,created) VALUES(?,?,?,?,?,'graded','incorrect','피드백','exact',?)",
                  (uid(),jid,question_id(q),uid(),dumps(['A']),i+10))
    # The first question is now correct but starred; it must still be included.
    for q in qs[::2]:s.execute('INSERT INTO quiz_stars VALUES(?,?,0)',(jid,question_id(q)))
    for i in range(5):
        s.execute("INSERT INTO quiz_attempts(id,job_id,question_id,request_id,answer,status,verdict,feedback,method,created) VALUES(?,?,?,?,?,'graded','correct','추가 기록','exact',?)",
                  (uid(),jid,question_id(qs[0]),uid(),dumps('답'),i+100))
    s.execute('UPDATE units SET result=? WHERE job_id=?',(dumps({'questions':qs}),jid))
    sent=[]
    def runner(prompt,*args):
        sent.append(json.loads(prompt.split('\n')[-1])['snapshot']);return '확인했습니다.',{}
    chat=StudyChat(s,runner)
    chat.submit(c,{'question':'오답 전체와 별표 문제를 모두 모아줘','request_id':'full-records'})
    assert chat.tick();snap=sent[0]
    assert snap['wrong_questions_shown']==snap['wrong_questions_total']==62
    assert len(snap['wrong_questions'])==62 and snap['current_wrong_questions_total']==61
    assert snap['starred_questions_shown']==snap['starred_questions_total']==31
    assert len(snap['starred_questions'])==31 and all(q['starred'] for q in snap['starred_questions'])
    first=next(q for q in snap['wrong_questions'] if q['question_id']==question_id(qs[0]))
    assert len(first['attempts'])==7 and first['latest_grade']=='correct' and first['starred']
    assert {q['question_id'] for q in snap['wrong_questions']}=={question_id(q) for q in qs}
    meta=chat.messages(c)['messages'][0]['context_meta']
    assert meta['wrong_shown']==62 and meta['starred_shown']==31
    other=uid();s.execute('INSERT INTO courses VALUES(?,?,0,0)',(other,'다른 과목'))
    other_snapshot,_=context_for(s,other,'전부 보여줘')
    assert other_snapshot['starred_questions']==[] and other_snapshot['wrong_questions']==[]


def test_cancel_and_restart_dont_resend_running_request(owned):
    s,c,_=owned;chat=StudyChat(s,lambda *args:pytest.fail('Must not send'))
    m=chat.submit(c,{'question':'질문','request_id':'cancel-request'})
    chat.cancel(c,m['id']);assert not chat.tick()
    m=chat.submit(c,{'question':'질문2','request_id':'restart-request'})
    s.execute("UPDATE ai_chat_messages SET status='running' WHERE id=?",(m['id'],))
    chat.recover();assert chat.messages(c)['messages'][-1]['status']=='interrupted';assert not chat.tick()


def test_http_scope_and_input_validation(owned):
    s,c,ps=owned
    with TestClient(create_app(s,False)) as client:
        url='/api/courses/'+c+'/ai-chat'
        assert client.get(url).status_code==200
        assert client.post(url,json={'question':'hi','request_id':'http-request'}).status_code==403
        assert client.post(url,json={'question':'hi','request_id':'http-request'},headers={'X-Notes-Client':'local'}).status_code==200
        assert client.get(url).json()['messages'][0]['question']=='hi'
        s.execute('UPDATE courses SET deleted=1 WHERE id=?',(c,))
        assert client.get(url).status_code==400


def test_cli_keeps_auth_but_excludes_api_keys_and_uses_no_shell(monkeypatch,tmp_path):
    monkeypatch.setenv('OPENAI_API_KEY','private-key');monkeypatch.setenv('CODEX_API_KEY','private-key')
    env=cli_env();assert 'OPENAI_API_KEY' not in env and 'CODEX_API_KEY' not in env
    cmd=cli_command('codex',tmp_path,'chosen-model')
    assert 'forced_login_method="chatgpt"' in cmd and 'read-only' in cmd and '--ephemeral' in cmd
    assert 'shell_tool' in cmd and 'apps' in cmd and '--ignore-user-config' in cmd
    assert 'model_reasoning_effort="high"' in cli_command('codex',tmp_path,'chosen-model','high')


def test_model_selection_is_validated_persisted_and_passed_to_cli(owned):
    s,c,_=owned;sent=[];before=s.settings()
    catalog=lambda:[{'model':'study-model','supportedReasoningEfforts':[{'reasoningEffort':'high'},{'reasoningEffort':'low'}]}]
    chat=StudyChat(s,lambda *args:(sent.append(args) or ('ok',{})),catalog=catalog)
    selection={'model':'study-model','reasoning_effort':'high'}
    chat.save_preferences(c,selection)
    assert chat.messages(c)['preferences']==selection
    with pytest.raises(ValueError):chat.save_preferences(c,{**selection,'model':'unknown'})
    with pytest.raises(ValueError):chat.submit(c,{'question':'q','request_id':'invalid-effort',**selection,'reasoning_effort':'unsupported'})
    message=chat.submit(c,{'question':'q','request_id':'selected-model',**selection})
    chat.save_preferences(c,{**selection,'reasoning_effort':'low'})
    chat.tick()
    assert sent[0][1]=='study-model' and sent[0][5]=='high'
    assert chat.messages(c)['messages'][0]['reasoning_effort']=='high'
    assert s.settings()==before
    restored=StudyChat(s,catalog=catalog)
    assert restored.preferences(c)['reasoning_effort']=='low'
    restored.catalog=lambda:(_ for _ in ()).throw(ValueError('offline'))
    assert restored.submit(c,{'question':'q','request_id':'selected-model',**selection})['id']==message['id']
