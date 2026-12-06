import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.desk_pi import SubscriptionLimit
from app.providers import Gateway, Blocked, ProviderFailure, RequestNotSent
from app.store import Store, dumps
from test_improvements import owned, job, receipt, classroom_pi


def test_cache_and_simultaneous_duplicate(owned, classroom_pi, monkeypatch):
    s, c, pages = owned
    j = job(s, c, pages)
    entered, release = Event(), Event()
    def generate(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return receipt()
    monkeypatch.setattr(classroom_pi, 'generate', generate)
    def run():
        return Gateway(s).call(j, pages[0]['id'], 'test', 'screen', {})
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(run)
        try:
            assert entered.wait(3)
            with pytest.raises(RequestNotSent):
                run()
        finally:
            release.set()
        assert future.result()['needed']
    monkeypatch.setattr(classroom_pi, 'catalog', lambda: [])
    assert run()['needed']
    assert s.request_count() == 1
    assert len(s.all('SELECT * FROM cache_hits')) == 1


def test_same_pi_job_reuses_pre_cleanup_fingerprint(owned, classroom_pi):
    s, c, pages = owned
    j = job(s, c, pages)
    from app.providers import PROMPT_VERSION
    from app.store import digest
    cfg = json.loads(j['config'])
    cfg.update(budget_krw=25000, pricing={}, role_output_tokens={'screen': 1024})
    page_ids = [u['page_id'] for u in s.all('SELECT page_id FROM units WHERE job_id=? ORDER BY ordinal',(j['id'],))]
    fp = digest([PROMPT_VERSION,c,j['kind'],page_ids,cfg,j['instruction']])
    s.execute('UPDATE jobs SET config=?,fingerprint=? WHERE id=?',(dumps(cfg),fp,j['id']))
    assert job(s, c, pages)['id'] == j['id']
    assert job(s, c, pages, 'changed')['id'] != j['id']


def test_invalid_response_and_missing_usage(owned, classroom_pi, monkeypatch):
    s, c, pages = owned
    j = job(s, c, pages)
    replies = iter([('bad-json', None), (receipt()[0], {})])
    monkeypatch.setattr(classroom_pi, 'generate', lambda *a, **k: next(replies))
    def run():
        return Gateway(s).call(j, pages[0]['id'], 'test', 'screen', {})
    with pytest.raises(ProviderFailure):
        run()
    assert not s.all('SELECT * FROM cache')
    assert run()['needed']
    rows = s.all('SELECT state,usage,error FROM calls ORDER BY attempt')
    assert [r['state'] for r in rows] == ['settled','settled']
    assert rows[0]['error'] and rows[1]['error'] is None
    assert all(r['usage'] is None for r in rows)


def test_rejected_limit_is_distinct_from_lost_response(owned, classroom_pi, monkeypatch):
    s, c, pages = owned
    j = job(s, c, pages)
    def reject(*a, **kw):
        raise SubscriptionLimit('구독 사용 한도')
    monkeypatch.setattr(classroom_pi, 'generate', reject)
    with pytest.raises(Blocked, match='구독 사용 한도'):
        Gateway(s).call(j, pages[0]['id'], 'test', 'screen', {})
    assert s.one('SELECT state FROM calls')['state'] == 'settled'


def test_pi_settings_and_historical_job_migration(owned, monkeypatch):
    from app import pi_structured as pi
    from app.lifecycle import resume_job
    s, c, pages = owned
    cfg = s.settings()
    cfg.update(provider='gemini', detail_model='gemini-old', budget_krw=25000, pricing={'old': {}})
    s.execute('UPDATE settings SET value=?', (dumps(cfg),))
    j = job(s, c, pages)
    s.execute("UPDATE jobs SET status='blocked' WHERE id=?", (j['id'],))
    s.execute("UPDATE units SET status='complete',notes='[]' WHERE job_id=? AND page_id=?", (j['id'],pages[0]['id']))
    s = Store(s.root)
    assert s.one('SELECT config FROM jobs WHERE id=?', (j['id'],))['config'] == j['config']
    monkeypatch.setattr(pi, 'ready', lambda: True)
    monkeypatch.setattr(pi, 'catalog', lambda: [{'id': 'test-pi'}])
    h = {'X-Notes-Client':'local'}
    with TestClient(create_app(s, False)) as client:
        cfg = client.get('/api/settings').json()['settings']
        assert cfg['provider'] == 'chatgpt' and not {'budget_krw', 'pricing'} & cfg.keys()
        assert client.put('/api/settings', json={'retrieval_limit': 4}, headers=h).is_success
        assert client.put('/api/settings', json={'budget_krw': 0}, headers=h).status_code == 400
        assert client.get('/api/chatgpt/status').json()['accounts'][0]['id'] == pi.ACCOUNT
        for model, code in [('missing',400),('test-pi',200)]:
            assert client.post('/api/chatgpt/activate', json={'model':model, 'account_id':pi.ACCOUNT}, headers=h).status_code == code
        assert set(client.get('/api/usage').json()) == {'request_count','calls','cache_hits'}
    resume_job(s, j['id'])
    assert json.loads(s.one('SELECT config FROM jobs')['config'])['detail_model'] == 'test-pi'
    assert s.one('SELECT status,notes FROM units WHERE page_id=?', (pages[0]['id'],)) == {'status':'complete','notes':'[]'}


def test_pending_receipt_does_not_exhaust_step_attempts_and_can_resume(owned,classroom_pi,monkeypatch):
    from app.engine import Pipeline
    from app.providers import RequestNotSent
    s,c,ps=owned;j=job(s,c,ps);pid=ps[0]["id"];g=Gateway(s);sent=[]
    pipeline=Pipeline(s,g)
    preserved=s.all('SELECT page_id,status,notes,result FROM units WHERE job_id=?',(j['id'],))
    pipeline.step(j,pid,'saved-checkpoint',lambda:{'saved':True})
    def missing(*args, **kwargs):
        sent.append(1)
        raise TimeoutError()
    monkeypatch.setattr(classroom_pi, 'generate', missing)
    def run():return pipeline.step(j,pid,'retry-test',lambda:g.call(j,pid,'retry-test','screen',{'retry-test':1}))
    with pytest.raises(Blocked):run()
    for _ in range(5):
        with pytest.raises(RequestNotSent,match='새 요청은 보내지 않았습니다'):run()
    assert len(sent)==1
    assert s.one("SELECT attempts FROM steps WHERE stage='retry-test'")['attempts']==1
    assert s.one("SELECT state FROM calls WHERE stage='retry-test'")['state']=='unknown'
    # The existing explicit-confirmation route unlocks only this receipt.
    app=create_app(s,False)
    receipt_id=s.one("SELECT id FROM calls WHERE stage='retry-test'")['id']
    with TestClient(app) as client:
        route='/api/chatgpt/calls/'+receipt_id+'/resolve'
        assert client.post(route,json={},headers={'X-Notes-Client':'local'}).status_code==400
        assert client.post(route,json={'confirmed':True},headers={'X-Notes-Client':'local'}).status_code==200
    def success(*args, **kwargs):
        sent.append(1)
        return receipt()
    monkeypatch.setattr(classroom_pi, 'generate', success)
    assert run()['needed'] is True
    assert run()['needed'] is True
    assert len(sent)==2
    assert s.one("SELECT status,attempts FROM steps WHERE stage='retry-test'")=={'status':'complete','attempts':2}
    assert pipeline.step(j,pid,'saved-checkpoint',lambda:pytest.fail('saved step was repeated'))=={'saved':True}
    assert s.all('SELECT page_id,status,notes,result FROM units WHERE job_id=?',(j['id'],))==[
        {**row,'status':'running'} if row['page_id']==pid else row for row in preserved]


def test_actual_failed_attempts_still_have_a_limit(owned):
    from app.engine import Pipeline
    from app.providers import ProviderFailure
    from test_improvements import job
    s,c,pages=owned;j=job(s,c,pages);p=Pipeline(s);sent=[]
    def failure():
        sent.append(1)
        raise ProviderFailure('invalid response')
    for _ in range(json.loads(j['config'])['max_attempts']):
        with pytest.raises(ProviderFailure):p.step(j,pages[0]['id'],'real-failure',failure)
    with pytest.raises(Blocked,match='최대 3회'):p.step(j,pages[0]['id'],'real-failure',failure)
    assert len(sent)==3
