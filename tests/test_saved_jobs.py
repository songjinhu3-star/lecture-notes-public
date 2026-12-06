import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_improvements import owned, job, classroom_pi
from app.main import create_app
from app.providers import Gateway
from app.lifecycle import delete_saved_job, resume_job, request_cancel
from app.documents import export_pdf
from app.store import dumps


def test_rename_persists_without_changing_job_or_results(owned):
    from app.store import Store
    s,c,ps=owned;j=job(s,c,ps);headers={'X-Notes-Client':'local'}
    before={t:s.all('SELECT * FROM '+t) for t in ('jobs','units','quiz_attempts','quiz_stars','calls')}
    url='/api/jobs/'+j['id']+'/title'
    with TestClient(create_app(s,False)) as client:
        for value in (None,3,'x'*121,'line\nbreak'):
            assert client.put(url,json={'title':value},headers=headers).status_code==400
        assert client.put(url,json={'title':'  중간고사 <복습>  '},headers=headers).status_code==200
        assert client.get('/api/jobs/'+j['id']).json()['job']['title']=='중간고사 <복습>'
        assert client.get('/api/courses/'+c).json()['jobs'][0]['title']=='중간고사 <복습>'
    again=Store(s.root)
    assert again.one('SELECT title FROM job_titles WHERE job_id=?',(j['id'],))['title']=='중간고사 <복습>'
    assert {t:s.all('SELECT * FROM '+t) for t in before}==before
    with TestClient(create_app(again,False)) as client:
        assert client.put(url,json={'title':''},headers=headers).status_code==200
        assert client.get('/api/jobs/'+j['id']).json()['job']['title'] is None
        s.execute("UPDATE jobs SET status='deleted' WHERE id=?",(j['id'],))
        assert client.put(url,json={'title':'삭제된 작업'},headers=headers).status_code==404
        assert client.put('/api/jobs/missing/title',json={'title':'없음'},headers=headers).status_code==404


def test_saved_deletion_preserves_sources_other_results_and_receipts(owned,classroom_pi):
    s,c,ps=owned;j=job(s,c,ps);other=job(s,c,ps,'keep')
    gateway=Gateway(s)
    gateway.call(j,ps[0]['id'],'screen','screen',{})
    s.execute("UPDATE units SET notes=?,status='complete'",(dumps([{'text':'Saved','boxes':[],'source':'ai','status':'verified','mark':'underline'}]),))
    s.execute("UPDATE jobs SET status='complete'")
    s.execute("INSERT INTO steps VALUES(?,?,'generate','complete','{}',NULL,1)",(j['id'],ps[0]['id']))
    s.execute("INSERT INTO cache_hits VALUES(?,?,'screen','test',0)",(j['id'],ps[0]['id']))
    tables=('files','pages','segments','calls','cache_hits','cache')
    before={t:s.all('SELECT * FROM '+t) for t in tables}
    other_units=s.all('SELECT * FROM units WHERE job_id=?',(other['id'],))
    exported=export_pdf(s,j['id']);assert Path(exported).exists()
    headers={'X-Notes-Client':'local'}
    with TestClient(create_app(s,False)) as client:
        url='/api/jobs/'+j['id']
        assert client.post(url+'/delete',json={},headers=headers).status_code==400
        assert client.post(url+'/delete',json={'confirmed':True},headers=headers).status_code==200
        assert client.get(url).status_code==404
        assert j['id'] not in [x['id'] for x in client.get('/api/courses/'+c).json()['jobs']]
        assert client.get(url+'/pdf').status_code==400
    assert not Path(exported).exists()
    assert {t:s.all('SELECT * FROM '+t) for t in tables}==before
    assert all(Path(f['path']).exists() for f in before['files'])
    assert s.all('SELECT * FROM units WHERE job_id=?',(other['id'],))==other_units
    assert not s.all('SELECT * FROM steps WHERE job_id=?',(j['id'],))
    assert all(u['notes'] is None and u['result'] is None and u['status']=='deleted' for u in s.all('SELECT * FROM units WHERE job_id=?',(j['id'],)))
    for action in (resume_job,request_cancel):
        with pytest.raises(ValueError):action(s,j['id'])
    assert delete_saved_job(s,j['id'])['ok']
    assert job(s,c,ps)['id']!=j['id']


def test_cannot_delete_active_or_unsettled_job(owned):
    s,c,ps=owned;j=job(s,c,ps)
    with pytest.raises(ValueError):delete_saved_job(s,j['id'])
    s.execute("UPDATE jobs SET status='complete'")
    s.execute("INSERT INTO calls(id,job_id,state,reserved,pricing,created) VALUES('reserved',?,'reserved',1,'{}',0)",(j['id'],))
    with pytest.raises(ValueError):delete_saved_job(s,j['id'])
    assert s.one('SELECT status FROM jobs')['status']=='complete'
