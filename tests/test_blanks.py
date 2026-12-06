import json
import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient
from app.blanks import detect_hidden_answers,with_blank_answers
from app.documents import ingest,export_pdf
from app.main import create_app
from app.engine import Pipeline
from app.store import Store,uid,digest


def synthetic(mode='hidden'):
    doc=fitz.open();p=doc.new_page(width=600,height=400)
    if mode=='background':p.draw_rect(p.rect,color=None,fill=(1,1,1))
    p.insert_text((50,80),'Language (answer) is used.',fontsize=18)
    p.insert_text((50,130),'Other (visible) definition.',fontsize=18)
    answer=p.search_for('answer')[0]
    if mode in ('hidden','transparent','whole','partial'):
        if mode=='whole':answer=p.search_for('Language (answer) is used.')[0]
        if mode=='partial':answer.x1=(answer.x0+answer.x1)/2
        p.draw_rect(answer,color=None,fill=(1,1,1),fill_opacity=.3 if mode=='transparent' else 1)
    return doc


@pytest.mark.parametrize('mode',['visible','background','transparent','whole','partial'])
def test_does_not_infer_answers_from_uncovered_or_ambiguous_text(mode):
    with synthetic(mode) as doc:assert detect_hidden_answers(doc[0])==[]


def test_masked_parentheses_with_page_rotation():
    with synthetic() as doc:
        doc[0].set_rotation(90)
        answers=detect_hidden_answers(doc[0])
        assert [a['answer'] for a in answers]==['answer']
        assert answers[0]['context']=='Language (___) is used.'


def test_existing_notes_http_pdf_and_summary_include_source_answers(tmp_path):
    s=Store(tmp_path/'blanks');cid=uid();fid=uid()
    s.execute('INSERT INTO courses VALUES(?,?,0,0)',(cid,'Test'))
    path=s.root/'files'/(fid+'.pdf')
    with synthetic() as doc:doc.save(path)
    original=path.read_bytes()
    s.execute("INSERT INTO files(id,course_id,kind,name,sha,path,status,created) VALUES(?,?,'material','Blanks.pdf',?,?,'pending',0)",(fid,cid,digest(original),str(path)))
    ingest(s,s.one('SELECT * FROM files WHERE id=?',(fid,)))
    pid=s.one('SELECT id FROM pages')['id'];jid=Pipeline(s).create_job(cid,[pid])
    s.execute("UPDATE jobs SET status='complete'")
    s.execute("UPDATE units SET status='no_notes',notes='[]'")
    with TestClient(create_app(s,False)) as client:
        notes=client.get('/api/jobs/'+jid).json()['units'][0]['notes']
        assert len(notes)==1 and notes[0]['source']=='document'
        assert '빈칸 답: answer' in notes[0]['text'] and notes[0]['boxes']==[]
        assert with_blank_answers(s,pid,notes)==notes
        with fitz.open(export_pdf(s,jid)) as pdf:assert '빈칸 답: answer' in pdf[0].get_text()
        summary=Pipeline(s).create_job(cid,[pid],'summary',base_job=jid)
        cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(summary,))['config'])
        assert cfg['base_notes'][pid][0]['source']=='document'
    assert path.read_bytes()==original
    assert s.one('SELECT notes FROM units WHERE job_id=?',(jid,))['notes']=='[]'
    assert not s.all('SELECT * FROM calls')
    s.execute("UPDATE files SET status='deleted'")
    assert with_blank_answers(s,pid,[])==[]
