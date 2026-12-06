"""Loopback transport for the independently running classroom."""
import base64
import hmac
import os
import re
import secrets
import tempfile
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse

from .store import ROOT

HEADER = 'x-roost-classroom-key'


@lru_cache(maxsize=1)
def key():
    folder = Path(os.environ.get('CLASSROOM_BRIDGE_DIR') or Path.home() / '.local' / 'share' / 'roost-classroom')
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = folder / 'key'
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
            tmp.write(secrets.token_hex(32).encode('ascii'))
        try:
            os.link(tmp.name, target)
        except FileExistsError:
            pass
        finally:
            os.unlink(tmp.name)
    return target.read_text('ascii')


def trusted(request):
    return (request.client and request.client.host == '127.0.0.1'
            and request.url.hostname == '127.0.0.1' and
            hmac.compare_digest(request.headers.get(HEADER, '').encode(), key().encode()))


def courses(store, cid=''):
    return store.all("SELECT id,name FROM courses WHERE deleted=0 AND (?='' OR id=?) ORDER BY position,id",(cid,cid))


def install_backend(app, store):
    from . import classroom_tool, workbook_sources, answer_sources, learning_signals, workbook_pdf
    from .desk_knowledge import search
    from .chat_actions import file_for
    store.execute("""CREATE TABLE IF NOT EXISTS classroom_requests(run TEXT, signature TEXT,
                  receipt TEXT, result TEXT, PRIMARY KEY(run,signature))""")
    @app.post('/internal/classroom')
    def dispatch(request: Request, body: dict):
        if not trusted(request):
            raise HTTPException(403)
        classroom_tool.wait_for_classroom(store)
        op, p = body.get('op'),body['params']
        if op == 'courses': return courses(store,p['cid'])
        if op == 'available_files':
            return [row['id'] for row in store.all("SELECT id FROM files WHERE status='ready'")]
        if op == 'pool': return answer_sources.pool(store,p['cid'])
        if op == 'catalog': return workbook_sources.catalog(store,p['ids'])
        if op == 'read':
            data, imgs = workbook_sources.read(store,p['ids'],p['file'],p['start'],p['end'])
            return data, [base64.b64encode(x).decode() for x in imgs]
        if op == 'image':
            raw = workbook_pdf.source_image(store,p['ref'])
            return base64.b64encode(raw).decode() if raw else None
        if op == 'practice': return learning_signals.learning_summary(store,p['cid'])
        if op == 'search': return search(store,p['q'],p['cid'])
        if op == 'file_status':
            row = file_for(store,p['cid'],p['file'])
            return {k:row[k] for k in ('id','name','status','error')}
        if op == 'tool':
            tool = classroom_tool.ClassroomTool(store,(),p['courses'],p.get('files',[]),
                p.get('run'),lambda:False,lambda _:None,receipt_table='classroom_requests')
            return tool(p['args'])
        raise ValueError('지원하지 않는 강의여백 작업입니다.')

    @app.get('/')
    @app.get('/index.html')
    def home():
        return classroom_page()


    @app.get('/classroom')
    def embedded_home():
        return classroom_page(embedded=True)


def classroom_page(embedded=False):
    html = (ROOT / 'static/index.html').read_text('utf8')
    if embedded:
        html = html.replace('<link rel="manifest" href="/manifest.json">', '')
        html = re.sub(r'((?:href|src)=")/(?=[a-zA-Z0-9])', r'\1/classroom-assets/', html)
    return HTMLResponse(html)
