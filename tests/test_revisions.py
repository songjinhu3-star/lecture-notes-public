import copy
import json
import pytest
from fastapi.testclient import TestClient
from test_core import prepared, sample
from test_original_notes import annotation
from app.engine import Pipeline
from app.revisions import create_revision
from app.providers import ProviderFailure
from app.store import uid


def completed(prepared):
    s,c,ps=prepared;seg=s.one('SELECT * FROM segments ORDER BY ordinal')
    calls=[]
    class Fake:
        fail=False
        def call(self,job,pid,stage,schema,payload,images=(),**kw):
            calls.append((pid,schema,copy.deepcopy(payload)))
            if schema=='original_align':return {'matches':[{'chunk_id':x['chunk_id'],'pages':[1,2],'reason':'same lesson'} for x in payload['scripts']]}
            if schema=='original_ground':return {'checks':[{'index':n['index'],'supported':True,'reason':'checked'} for n in payload['notes']]}
            a=annotation(next(p for p in ps if p['id']==pid),seg)
            if schema=='original_generate':return {'annotations':[a],'uncertainties':[]}
            assert schema=='original_revise'
            if self.fail:self.fail=False;raise ProviderFailure('temporary review failure')
            if 'revision_request' in payload:
                assert payload['first_draft']['annotations'][0]['text']==a['text']
                a['text']='첫 원소가 찾는 값이면 비교 한 번으로 끝난다.'
            a.update(supported=True,relevant=True,useful=True,position_correct=True)
            return {'annotations':[a],'uncertainties':[],'issues':[]}
    gateway=Fake();p=Pipeline(s,gateway);jid=p.create_job(c,[x['id'] for x in ps[:2]])
    p.tick();p.tick()
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete'
    calls.clear()
    return s,c,ps,jid,p,calls,gateway


def test_revision_reuses_analysis_preserves_parent_and_untouched_pages(prepared):
    s,c,ps,parent,p,calls,g=completed(prepared)
    before=s.all('SELECT * FROM units WHERE job_id=? ORDER BY ordinal',(parent,))
    jid=create_revision(s,c,parent,[ps[1]['id']],'설명을 쉽게 써줘')
    assert jid!=parent
    assert create_revision(s,c,parent,[ps[1]['id']],'설명을 쉽게 써줘')==jid
    p.tick()
    after=s.all('SELECT * FROM units WHERE job_id=? ORDER BY ordinal',(jid,))
    assert s.all('SELECT * FROM units WHERE job_id=? ORDER BY ordinal',(parent,))==before
    assert after[0]['notes']==before[0]['notes'] and after[0]['result']==before[0]['result']
    assert json.loads(after[1]['notes'])[0]['text']=='첫 원소가 찾는 값이면 비교 한 번으로 끝난다.'
    assert all(pid==ps[1]['id'] for pid,_,_ in calls)
    assert [schema for _,schema,_ in calls]==['original_revise','original_ground']
    cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(jid,))['config'])
    assert cfg['revision']['parent_job']==parent
    assert set(cfg['segment_ids'])==set(json.loads(s.one('SELECT config FROM jobs WHERE id=?',(parent,))['config'])['segment_ids'])
    # Revision can itself be revised without needing the old job at runtime.
    next_id=create_revision(s,c,jid,[ps[0]['id']],'첫 페이지도 다듬어줘')
    assert s.one("SELECT value FROM steps WHERE job_id=? AND page_id=? AND stage='revision_seed'",(next_id,ps[0]['id']))


def test_revision_failure_preserves_notes_and_can_resume(prepared):
    s,c,ps,parent,p,calls,g=completed(prepared)
    jid=create_revision(s,c,parent,[ps[0]['id']],'쉽게 수정');g.fail=True
    old=s.one('SELECT notes FROM units WHERE job_id=? AND page_id=?',(parent,ps[0]['id']))['notes']
    p.tick()
    unit=s.one('SELECT * FROM units WHERE job_id=? AND page_id=?',(jid,ps[0]['id']))
    assert unit['status']=='failed' and unit['notes']==old
    from app.lifecycle import resume_job
    resume_job(s,jid);p.tick()
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete'
    assert all(schema not in ('original_align','original_generate') for _,schema,_ in calls)


def test_revision_endpoint_rejects_cross_course_and_foreign_pages(prepared):
    from app.main import create_app
    s,c,ps,parent,p,calls,g=completed(prepared);other=uid()
    s.execute('INSERT INTO courses VALUES(?,?,1,0)',(other,'다른 과목'))
    with TestClient(create_app(s,run_worker=False)) as client:
        headers={'X-Notes-Client':'local'};body={'page_ids':[ps[0]['id']],'instruction':'쉽게 수정'}
        assert client.post(f'/api/courses/{other}/jobs/{parent}/revise',json=body,headers=headers).status_code==400
        for bad in ({**body,'page_ids':[ps[2]['id']]},{**body,'instruction':'  '},{**body,'instruction':'x'*4001}):
            assert client.post(f'/api/courses/{c}/jobs/{parent}/revise',json=bad,headers=headers).status_code==400
        response=client.post(f'/api/courses/{c}/jobs/{parent}/revise',json=body,headers=headers)
        assert response.status_code==200
        job=client.get('/api/jobs/'+response.json()['id']).json()['job']
        assert job['revision']['parent_job']==parent and job['instruction']=='쉽게 수정'
        assert len(client.get(f'/api/courses/{c}').json()['jobs'])==2
