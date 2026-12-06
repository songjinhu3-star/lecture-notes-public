"""Single-owner authentication for the HTTPS deployment."""
import hashlib
import hmac
import os
import secrets
import time
from urllib.parse import urlsplit

from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

COOKIE = '__Host-notes_session'
TTL = 30 * 86400


def password_hash(password):
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return f'scrypt${salt}${digest}'


class Auth:
    def __init__(self, store):
        self.store = store
        self.url = os.environ.get('NOTES_PUBLIC_URL', '').rstrip('/')
        if os.environ.get('NOTES_REQUIRE_AUTH') == '1' and not self.url:
            raise ValueError('공개 서비스에는 NOTES_PUBLIC_URL 설정이 필요합니다.')
        self.encoded = os.environ.get('NOTES_PASSWORD_HASH', '')
        self.host = None
        if self.url:
            u = urlsplit(self.url)
            if u.scheme != 'https' or not u.hostname or u.username or u.password or u.path or u.query or u.fragment or u.port not in (None, 443):
                raise ValueError('NOTES_PUBLIC_URL에는 HTTPS 주소만 설정하세요.')
            self.host = u.hostname
            try:
                algorithm, salt, digest = self.encoded.split('$')
                assert algorithm == 'scrypt' and len(bytes.fromhex(salt)) == 16 and len(bytes.fromhex(digest)) == 64
            except (ValueError, AssertionError):
                raise ValueError('공개 서버의 로그인 비밀번호 설정이 없습니다. scripts/setup_public.py를 실행하세요.') from None
        self.version = hashlib.sha256(self.encoded.encode()).hexdigest()
        with store.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS auth_sessions (token TEXT PRIMARY KEY, expires REAL NOT NULL, version TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS auth_attempts (client TEXT NOT NULL, created REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS auth_attempts_time ON auth_attempts(created);
            ''')

    def valid(self, request):
        token = request.cookies.get(COOKIE, '')
        if len(token) != 43:
            return False
        return bool(self.store.one('SELECT 1 FROM auth_sessions WHERE token=? AND expires>? AND version=?',
                                   (hashlib.sha256(token.encode()).hexdigest(), time.time(), self.version)))

    def gate(self, request):
        if not self.url:
            return None
        public = {'/login', '/login.js', '/login.css', '/api/auth/login', '/api/auth/status', '/api/health',
                  '/manifest.json', '/classroom-icon.svg', '/classroom-icon.png', '/app-icon.svg', '/icon-192.png', '/icon-512.png', '/apple-touch-icon.png', '/service-worker.js'}
        if request.url.path in public or self.valid(request):
            return None
        if request.url.path.startswith('/api/') or request.method not in ('GET', 'HEAD'):
            return JSONResponse({'detail': '로그인이 필요합니다.'}, status_code=401)
        return RedirectResponse('/login', status_code=303)

    def login(self, password, address):
        now = time.time()
        client = hashlib.sha256(address.encode()).hexdigest()
        with self.store.connect(True) as db:
            db.execute('DELETE FROM auth_attempts WHERE created<?', (now-900,))
            db.execute('DELETE FROM auth_sessions WHERE expires<? OR version<>?', (now, self.version))
            local = db.execute('SELECT COUNT(*) FROM auth_attempts WHERE client=?', (client,)).fetchone()[0]
            total = db.execute('SELECT COUNT(*) FROM auth_attempts').fetchone()[0]
            if local >= 10 or total >= 100:
                return JSONResponse({'detail': '로그인 시도가 많습니다. 15분 후 다시 시도하세요.'}, status_code=429, headers={'Retry-After': '900'})
            db.execute('INSERT INTO auth_attempts VALUES(?,?)', (client, now))
        _, salt, expected = self.encoded.split('$')
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
        if not hmac.compare_digest(actual, expected):
            return JSONResponse({'detail': '비밀번호를 확인하세요.'}, status_code=401)
        token = secrets.token_urlsafe(32)
        self.store.execute('INSERT INTO auth_sessions VALUES(?,?,?)', (hashlib.sha256(token.encode()).hexdigest(), now+TTL, self.version))
        response = JSONResponse({'ok': True})
        response.set_cookie(COOKIE, token, max_age=TTL, secure=True, httponly=True, samesite='lax', path='/')
        return response

    def routes(self, app, root):
        from fastapi import Request

        @app.get('/login')
        def page():
            return FileResponse(root/'static'/'login.html') if self.url else RedirectResponse('/')

        @app.get('/api/auth/status')
        def status(request: Request):
            return {'enabled': bool(self.url), 'authenticated': not self.url or self.valid(request)}

        @app.post('/api/auth/login')
        async def login(request: Request):
            if not self.url:
                return JSONResponse({'detail': '로컬에서는 로그인이 필요하지 않습니다.'}, status_code=400)
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 2048:
                    return JSONResponse({'detail': '입력값이 너무 깁니다.'}, status_code=413)
            import json
            try:
                data = json.loads(body)
                password = data.get('password')
                if not isinstance(password, str) or not 1 <= len(password) <= 256:
                    raise ValueError()
            except (ValueError, AttributeError):
                return JSONResponse({'detail': '비밀번호를 입력하세요.'}, status_code=400)
            return await run_in_threadpool(self.login, password, request.client.host if request.client else 'unknown')

        @app.post('/api/auth/logout')
        def logout(request: Request):
            token = request.cookies.get(COOKIE, '')
            self.store.execute('DELETE FROM auth_sessions WHERE token=?', (hashlib.sha256(token.encode()).hexdigest(),))
            response = JSONResponse({'ok': True})
            response.delete_cookie(COOKIE, path='/', secure=True, httponly=True, samesite='lax')
            return response
