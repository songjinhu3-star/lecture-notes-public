import hashlib
import time

import pytest
from fastapi.testclient import TestClient
from app.auth import COOKIE, password_hash
from app.main import create_app
from app.store import Store

PASSWORD = 'private-study-test-2026'
HEADERS = {'Origin':'https://study.example.com','X-Notes-Client':'local'}


@pytest.fixture
def public(tmp_path, monkeypatch):
    monkeypatch.setenv('NOTES_PUBLIC_URL', 'https://study.example.com')
    monkeypatch.setenv('NOTES_PASSWORD_HASH', password_hash(PASSWORD))
    store = Store(tmp_path/'data')
    app = create_app(store, False)
    with TestClient(app, base_url='https://study.example.com') as client:
        yield client, store, app


def login(client, password=PASSWORD):
    return client.post('/api/auth/login', json={'password':password}, headers=HEADERS)


def test_private_assets_and_login_logout(public):
    c,s,_ = public
    for path in ['/api/courses','/api/settings','/api/usage','/api/pages/anything/image','/api/files/anything/open','/api/files/anything/open?download=true','/api/courses/anything/ai-chat','/api/ai-chat/models']:
        r=c.get(path)
        assert r.status_code == 401 and r.headers['Cache-Control']=='no-store'
    assert c.post('/api/courses/anything/ai-chat/settings',json={},headers=HEADERS).status_code==401
    assert c.get('/api/courses/anything/ai-chat/attachments/anything?preview=true').status_code==401
    assert c.post('/api/courses/anything/ai-chat/attachments',files={'file':('test.txt',b'test')},headers=HEADERS).status_code==401
    assert c.get('/',follow_redirects=False).headers['location']=='/login'
    assert c.get('/login').status_code==200
    assert c.get('/service-worker.js').status_code==200
    assert c.get('/app-install.js',follow_redirects=False).status_code==303
    assert c.get('/api/auth/status').json()=={'enabled':True,'authenticated':False}
    assert login(c,'bad').status_code==401
    r=login(c)
    assert r.status_code==200
    cookie=r.headers['set-cookie']
    assert all(x in cookie for x in ['Secure','HttpOnly','SameSite=lax','Path=/'])
    token=c.cookies.get(COOKIE)
    assert s.one('SELECT token FROM auth_sessions')['token']==hashlib.sha256(token.encode()).hexdigest()
    assert c.get('/api/courses').status_code==200
    assert c.post('/api/auth/logout',json={},headers=HEADERS).status_code==200
    c.cookies.set(COOKIE,token)
    assert c.get('/api/courses').status_code==401


def test_origin_expiry_and_rotation(public):
    c,s,app=public
    for headers in [{},{'Origin':'https://evil.example','X-Notes-Client':'local'}, {'Origin':'http://study.example.com','X-Notes-Client':'local'}]:
        assert c.post('/api/auth/login',json={'password':PASSWORD},headers=headers).status_code==403
    assert login(c).status_code==200
    s.execute('UPDATE auth_sessions SET expires=?',(time.time()-1,))
    assert c.get('/api/courses').status_code==401
    assert login(c).status_code==200
    app.state.auth.version='changed-password'
    assert c.get('/api/courses').status_code==401


def test_rate_limit_and_host(public):
    c,_,_=public
    for _ in range(10): assert login(c,'wrong').status_code==401
    assert login(c).status_code==429
    assert c.get('/api/health',headers={'host':'evil.example'}).status_code==400


def test_fail_closed_and_local(tmp_path,monkeypatch):
    s=Store(tmp_path/'data')
    monkeypatch.setenv('NOTES_PUBLIC_URL','https://study.example.com')
    monkeypatch.delenv('NOTES_PASSWORD_HASH',raising=False)
    with pytest.raises(ValueError): create_app(s,False)
    monkeypatch.setenv('NOTES_PUBLIC_URL','http://study.example.com')
    with pytest.raises(ValueError): create_app(s,False)
    monkeypatch.delenv('NOTES_PUBLIC_URL')
    monkeypatch.setenv('NOTES_REQUIRE_AUTH','1')
    with pytest.raises(ValueError): create_app(s,False)
    monkeypatch.delenv('NOTES_REQUIRE_AUTH')
    with TestClient(create_app(s,False)) as c:
        assert c.get('/api/courses').status_code==200
        assert c.get('/api/auth/status').json()['enabled'] is False
