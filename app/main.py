import contextlib
import logging
from concurrent.futures import Future
import json
import os
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .store import ROOT, Store, dumps, uid
from .pipeline import Pipeline
from .lifecycle import backfill_segment_sources, deletion_impact, request_delete, request_cancel, resume_job, delete_saved_job
from .documents import crop_png, export_pdf
from .blanks import with_blank_answers
from . import classroom_service, pi_structured, quiz
from .auth import Auth
from .tailnet import TailnetAccess


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key,value = line.split("=",1)
            if key.strip() in ("NOTES_DATA_DIR","SOFFICE_PATH","KOREAN_FONT","NOTES_NODE","ROOST_PI_NODE","ROOST_PI_CLI"):
                os.environ.setdefault(key.strip(),value.strip().strip('"').strip("'"))


class AttachmentRequestLimit:
    """Bound encoded request bodies before multipart parsing or JSON decoding."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get('path','')
        limit = 0
        if scope['type']=='http' and scope.get('method')=='POST':
            if path.startswith('/api/study-workspace/'):
                limit=56*1024*1024
            elif path.startswith('/api/courses/') and '/upload/' in path:
                limit=101*1024*1024
        if not limit:
            return await self.app(scope,receive,send)
        header=dict(scope['headers']).get(b'content-length',b'')
        if header.isdigit() and int(header)>limit:
            return await JSONResponse({'detail':'요청 용량 제한을 초과했습니다.'},status_code=413)(scope,receive,send)
        total=0
        async def bounded():
            nonlocal total
            message=await receive()
            total+=len(message.get('body',b''))
            if total>limit:
                raise HTTPException(413,'요청 용량 제한을 초과했습니다.')
            return message
        await self.app(scope,bounded,send)


class WorkerLock:
    def __init__(self, path):
        self.path = path
        self.file = None

    def acquire(self):
        self.file = open(self.path,"a+b")
        self.file.seek(0)
        self.file.write(b"0")
        self.file.flush()
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.file,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise RuntimeError("이 데이터 폴더를 사용하는 서버가 이미 실행 중입니다. 중복 실행을 차단했습니다.")

    def release(self):
        if self.file:
            self.file.close()


def create_app(store=None, run_worker=True):
    from . import classroom_bridge as bridge
    load_env()
    store = store or Store()
    pipeline = Pipeline(store)
    from .ai_chat import ModelRuntime, StudyChat, routes as chat_routes
    from .pi_structured import quick, catalog
    models = ModelRuntime(store, runner=quick, catalog=catalog)
    study_chat = StudyChat(store, runtime=models)
    lock = WorkerLock(store.root/"worker.lock")

    @contextlib.asynccontextmanager
    async def lifespan(app):
        if not run_worker:
            yield
            return
        lock.acquire()
        marker=Path(os.environ.get('ROOST_SERVER_PID_FILE',store.root/'server.pid'))
        classroom_ready=Future()
        store.classroom_ready=classroom_ready
        def classroom_worker():
            try:
                store.recover()
                backfill_segment_sources(store)
                study_chat.start()
            except Exception as exc:
                logging.getLogger(__name__).exception("Classroom recovery failed")
                classroom_ready.set_exception(exc)
                return
            classroom_ready.set_result(None)
            pipeline.run()
        worker=threading.Thread(target=classroom_worker,daemon=True,name="notes-worker")
        try:
            marker.write_text(str(os.getpid()),encoding='ascii')
            worker.start()
            yield
        finally:
            pipeline.stop.set()
            if worker.ident is not None:
                worker.join()
            if study_chat:
                study_chat.close()
            if marker.exists() and marker.read_text().strip()==str(os.getpid()):
                marker.unlink()
            lock.release()

    app = FastAPI(title="강의여백",lifespan=lifespan)
    app.add_middleware(AttachmentRequestLimit)
    app.state.store, app.state.pipeline = store,pipeline
    app.state.models=models
    app.state.study_chat=study_chat
    chat_routes(app,study_chat)
    auth = Auth(store)
    app.state.auth = auth
    tailnet = TailnetAccess()
    hosts=["localhost","127.0.0.1","testserver"]
    if auth.host: hosts.append(auth.host)
    if tailnet.host: hosts.append(tailnet.host)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=hosts)
    auth.routes(app, ROOT)

    @app.middleware("http")
    async def local_only(request, call_next):
        internal = bridge.trusted(request)
        response = None if internal else tailnet.gate(request)
        if response is None and request.method not in ("GET","HEAD","OPTIONS"):
            origin = request.headers.get("origin")
            bad_origin = (False if internal else origin != auth.url) if auth.url else bool(origin and urlparse(origin).netloc != request.headers.get("host"))
            if bad_origin or request.headers.get("x-notes-client") != "local":
                response = JSONResponse({"detail":"이 앱 화면에서만 변경할 수 있습니다."},status_code=403)
        if response is None and not internal:
            response = auth.gate(request)
        ready=getattr(store,'classroom_ready',None)
        domain=request.url.path.removeprefix('/api/').partition('/')[0]
        if response is None and ready is not None and domain in {
            'courses','files','jobs','pages','calls','ai-chat','settings','usage','chatgpt'
        } and (not ready.done() or ready.exception()):
            message='강의실을 복구하고 있습니다.' if not ready.done() else '강의실 복구에 실패했습니다. 서버 로그를 확인하세요.'
            response=JSONResponse({'detail':message},status_code=503,headers={'Retry-After':'2'})
        if response is None:
            response = await call_next(request)
        response.headers['Cache-Control']='no-store' if auth.url or tailnet.host else 'no-cache, must-revalidate'
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        if request.url.path in ('/', '/index.html'):
            response.headers['Content-Security-Policy'] += "; frame-src 'self' https:"
        if request.url.path.startswith('/api/personal/apps/') and request.url.path.endswith('/html'):
            response.headers['Content-Security-Policy']="sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
            response.headers['Referrer-Policy']='no-referrer'
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail":str(exc)},status_code=400)

    @app.get("/api/health")
    def health():
        return {"ok":True,"worker":run_worker,"app":"classroom"}

    install_classroom(app, store, pipeline)
    bridge.install_backend(app, store)
    app.mount("/classroom-assets", StaticFiles(directory=ROOT/"static"), name="classroom-assets")
    app.mount("/",StaticFiles(directory=ROOT/"static",html=True),name="static")
    return app


def install_classroom(app, store, pipeline):
    def require_course(course_id):
        course = store.one("SELECT * FROM courses WHERE id=? AND deleted=0",(course_id,))
        if not course:
            raise HTTPException(404,"과목을 찾을 수 없습니다.")
        return course

    @app.get("/api/courses")
    def courses():
        return store.all("SELECT * FROM courses WHERE deleted=0 ORDER BY position,id")

    @app.post("/api/courses")
    def add_course(body:dict):
        name = str(body.get("name","")).strip()[:120]
        if not name:
            raise ValueError("과목명을 입력하세요.")
        course_id = uid()
        with store.connect(True) as c:
            pos = c.execute("SELECT COALESCE(MAX(position),0)+1 FROM courses").fetchone()[0]
            c.execute("INSERT INTO courses VALUES(?,?,?,0)",(course_id,name,pos))
        return {"id":course_id}

    @app.post("/api/courses/order")
    def order_courses(body:dict):
        ids = body.get("ids",[])
        actual = [c["id"] for c in courses()]
        if len(ids)!=len(actual) or set(ids)!=set(actual):
            raise ValueError("과목 순서가 현재 목록과 일치하지 않습니다.")
        with store.connect(True) as c:
            for pos,cid in enumerate(ids):
                c.execute("UPDATE courses SET position=? WHERE id=?",(pos,cid))
        return {"ok":True}

    @app.delete("/api/courses/{course_id}")
    def delete_course(course_id:str):
        require_course(course_id)
        if store.one("SELECT 1 FROM jobs WHERE course_id=? AND status IN ('queued','running','cancelling')",(course_id,)):
            raise ValueError("진행 중인 작업이 있습니다. 작업이 끝난 뒤 과목을 삭제하세요.")
        store.execute("UPDATE courses SET deleted=1 WHERE id=?",(course_id,))
        return {"ok":True,"message":"목록에서 삭제했습니다. 원본과 사용 기록은 데이터 폴더에 보존됩니다."}

    @app.get("/api/courses/{course_id}")
    def course_detail(course_id:str):
        course = require_course(course_id)
        files = store.all("SELECT id,kind,name,status,error,created FROM files WHERE course_id=? AND status<>'deleted' ORDER BY created,id",(course_id,))
        pages = store.all("SELECT p.id,p.file_id,p.number,p.title,p.chapter_auto,p.chapter_manual,p.visual_mode,p.width,p.height FROM pages p JOIN files f ON f.id=p.file_id WHERE f.course_id=? AND f.kind='material' AND f.status='ready' ORDER BY f.created,f.id,p.number",(course_id,))
        jobs = store.all("SELECT id,kind,status,instruction,created,error,(SELECT title FROM job_titles WHERE job_id=jobs.id) title FROM jobs WHERE course_id=? AND kind IN ('notes','summary','examples') AND status<>'deleted' ORDER BY created DESC",(course_id,))
        for j in jobs:
            j['revision']=json.loads(store.one('SELECT config FROM jobs WHERE id=?',(j['id'],))['config']).get('revision')
            j["counts"] = store.all("SELECT status,COUNT(*) n FROM units WHERE job_id=? GROUP BY status",(j["id"],))
            if j['kind']=='examples':j['question_settings']=json.loads(store.one('SELECT config FROM jobs WHERE id=?',(j['id'],))['config']).get('question_settings')
        from .exams import profile
        return {"course":course,"files":files,"pages":pages,"jobs":jobs,"exam_profile":profile(store,course_id)}

    @app.post("/api/courses/{course_id}/upload/{kind}")
    async def upload(course_id:str, kind:str, file:UploadFile=File(...)):
        require_course(course_id)
        from starlette.concurrency import run_in_threadpool
        try:
            return await run_in_threadpool(classroom_service.save_upload, store, course_id, kind, file.filename, file.file)
        finally:
            await file.close()

    @app.get('/api/files/{file_id}/open')
    def open_upload(file_id:str,download:bool=False):
        from .upload_view import uploaded_response
        return uploaded_response(store,file_id,download)

    @app.post("/api/files/{file_id}/retry")
    def retry_file(file_id:str):
        file = store.one("SELECT * FROM files WHERE id=?",(file_id,))
        if not file or not Path(file["path"]).exists():
            raise ValueError("원본이 없습니다. 다시 업로드하세요.")
        if file["status"]=="failed":
            store.execute("UPDATE files SET status='pending',error=NULL WHERE id=?",(file_id,))
        return {"ok":True}

    @app.get('/api/files/{file_id}/deletion-impact')
    def preview_delete(file_id:str):
        return deletion_impact(store,file_id)

    @app.post('/api/files/{file_id}/delete')
    def delete_file(file_id:str,body:dict):
        if body.get('confirmed') is not True:raise ValueError('파일명과 영향을 확인하고 삭제를 선택하세요.')
        return request_delete(store,file_id,body.get('token'),body.get('cancel_related') is True)

    @app.patch("/api/pages/{page_id}")
    def edit_page(page_id:str,body:dict):
        if not store.one("SELECT id FROM pages WHERE id=?",(page_id,)):
            raise HTTPException(404)
        if "chapter_manual" in body:
            chapter = str(body["chapter_manual"]).strip()[:180] or None
            store.execute("UPDATE pages SET chapter_manual=? WHERE id=?",(chapter,page_id))
        if "visual_mode" in body:
            if body["visual_mode"] not in ("auto","include","exclude"):
                raise ValueError("시각 분석 설정이 유효하지 않습니다.")
            store.execute("UPDATE pages SET visual_mode=? WHERE id=?",(body["visual_mode"],page_id))
        return {"ok":True}

    @app.get("/api/pages/{page_id}/image")
    def page_image(page_id:str):
        with store.asset_lock:
            page = store.one("SELECT p.*,f.pdf FROM pages p JOIN files f ON f.id=p.file_id WHERE p.id=? AND f.status='ready'",(page_id,))
            if not page:raise HTTPException(404,'원본이 삭제되었거나 삭제 중입니다.')
            target = store.root/'renders'/(page_id+'.png')
            data=target.read_bytes() if target.exists() else crop_png(page['pdf'],page['number'],max_side=1900)
        return Response(data,media_type='image/png',headers={'Cache-Control':'private, no-store'})

    @app.get('/api/jobs/{job_id}/summary/figures/{figure_id}')
    def summary_figure(job_id:str,figure_id:str):
        from .summary_visuals import find
        with store.asset_lock:
            try:data=find(store,job_id,figure_id)
            except ValueError as e:raise HTTPException(404,str(e)) from None
        return Response(data,media_type='image/png',headers={'Cache-Control':'private, no-store'})

    @app.post("/api/courses/{course_id}/jobs")
    def start_job(course_id:str,body:dict):
        require_course(course_id)
        return classroom_service.create_job(pipeline, course_id, body)

    @app.post('/api/courses/{course_id}/jobs/{job_id}/revise')
    def revise_notes(course_id:str,job_id:str,body:dict):
        require_course(course_id)
        from .revisions import create_revision
        started=time.time()
        revision_id=create_revision(store,course_id,job_id,body.get('page_ids'),body.get('instruction'))
        saved=store.one('SELECT instruction,created FROM jobs WHERE id=?',(revision_id,))
        return {'id':revision_id,'instruction':saved['instruction'],'kind':'notes','reused':saved['created']<started}

    @app.get("/api/jobs/{job_id}")
    def job_detail(job_id:str):
        job = store.one("SELECT id,course_id,kind,status,instruction,error,created,(SELECT title FROM job_titles WHERE job_id=jobs.id) title FROM jobs WHERE id=?",(job_id,))
        if not job or job['status']=='deleted' or job['kind']=='study':
            raise HTTPException(404)
        job['revision']=json.loads(store.one('SELECT config FROM jobs WHERE id=?',(job_id,))['config']).get('revision')
        job['summary_settings']=json.loads(store.one('SELECT config FROM jobs WHERE id=?',(job_id,))['config']).get('summary_settings')
        job['summary_study']=json.loads(store.one('SELECT config FROM jobs WHERE id=?',(job_id,))['config']).get('summary_study')
        job['exam_reference_names']=sorted({x['file_name'] for x in json.loads(store.one('SELECT config FROM jobs WHERE id=?',(job_id,))['config']).get('exam_profile',[])})
        job['question_settings']=json.loads(store.one('SELECT config FROM jobs WHERE id=?',(job_id,))['config']).get('question_settings')
        job['question_request_plan']=json.loads(store.one('SELECT config FROM jobs WHERE id=?',(job_id,))['config']).get('question_request_plan')
        job['exam_source_notices']=json.loads(store.one('SELECT config FROM jobs WHERE id=?',(job_id,))['config']).get('exam_source_notices',[])
        units = store.all("SELECT u.*,p.title,p.number,p.file_id,p.width,p.height,f.name file_name,f.status file_status FROM units u LEFT JOIN pages p ON p.id=u.page_id LEFT JOIN files f ON f.id=p.file_id WHERE u.job_id=? ORDER BY u.ordinal",(job_id,))
        for u in units:
            snap=json.loads(u.pop('page_snapshot') or '{}')
            for k in ('title','number','file_id','width','height','file_name'):
                if u[k] is None:u[k]=snap.get(k)
            u['origin_deleted']=u['status']=='deleted' or u['file_status'] in ('delete_requested','deleting','delete_failed','deleted')
            u["notes"] = [n for n in json.loads(u["notes"] or "[]") if not n.get('study_only')]
            if job['kind']=='notes' and not u['origin_deleted'] and u['status'] in ('complete','needs_review','no_notes'):
                u['notes']=with_blank_answers(store,u['page_id'],u['notes'])
            u["result"] = json.loads(u["result"] or "null")
        if job['kind']=='examples':quiz.decorate(store,job_id,units)
        return {"job":job,"units":units,"request_count":store.request_count(job_id)}

    @app.post('/api/jobs/{job_id}/quiz/{question_id}/answer')
    def answer_quiz(job_id:str,question_id:str,body:dict):
        return quiz.submit(store,pipeline.gateway,job_id,question_id,body)

    @app.post('/api/jobs/{job_id}/quiz/{question_id}/star')
    def star_quiz(job_id:str,question_id:str,body:dict):
        return quiz.set_star(store,job_id,question_id,body)

    @app.get("/api/jobs/{job_id}/pages/{page_id}/audit")
    def audit(job_id:str,page_id:str):
        return {"steps":store.all("SELECT stage,status,value,error,attempts FROM steps WHERE job_id=? AND page_id=?",(job_id,page_id)),"calls":store.all("SELECT id,stage,provider,model,state,usage,raw_usage,error,response_id,sent_at,attempt,request_meta FROM calls WHERE job_id=? AND page_id=? ORDER BY created",(job_id,page_id))}

    @app.put('/api/jobs/{job_id}/title')
    def rename_job(job_id:str,body:dict):
        title=body.get('title')
        if not isinstance(title,str) or len(title.strip())>120:
            raise ValueError('이름은 120자 이내로 입력해 주세요.')
        title=title.strip()
        if any(ord(ch)<32 for ch in title):raise ValueError('이름은 한 줄로 입력해 주세요.')
        with store.connect(True) as c:
            job=c.execute("SELECT 1 FROM jobs j JOIN courses c ON c.id=j.course_id WHERE j.id=? AND j.kind IN ('notes','summary','examples') AND j.status<>'deleted' AND c.deleted=0",(job_id,)).fetchone()
            if not job:raise HTTPException(404)
            if title:
                c.execute('INSERT INTO job_titles VALUES(?,?) ON CONFLICT(job_id) DO UPDATE SET title=excluded.title',(job_id,title))
            else:c.execute('DELETE FROM job_titles WHERE job_id=?',(job_id,))
        return {'ok':True,'title':title or None}

    @app.post('/api/jobs/{job_id}/delete')
    def delete_job(job_id:str,body:dict):
        if body.get('confirmed') is not True:raise ValueError('삭제할 필기와 범위를 확인해 주세요.')
        return delete_saved_job(store,job_id)

    @app.post('/api/jobs/{job_id}/cancel')
    def cancel(job_id:str):
        return request_cancel(store,job_id)

    @app.post("/api/jobs/{job_id}/resume")
    def resume(job_id:str):
        return resume_job(store,job_id)

    @app.get("/api/jobs/{job_id}/pdf")
    def download(job_id:str):
        # Pure local rendering. No provider calls in this path.
        with store.asset_lock:
            if store.one("SELECT 1 FROM jobs WHERE id=? AND kind='study'",(job_id,)):raise HTTPException(404)
            if store.one("SELECT 1 FROM jobs WHERE id=? AND kind='summary'",(job_id,)):
                from .summary_pdf import export_notebook
                target = export_notebook(store,job_id)
            else:target = export_pdf(store,job_id)
            data=target.read_bytes()
        return Response(data,media_type='application/pdf',headers={'Content-Disposition':'attachment; filename="lecture-notes.pdf"','Cache-Control':'no-store'})

    @app.get("/api/settings")
    def settings():
        return {"settings":store.settings()}

    @app.put("/api/settings")
    def save_settings(body:dict):
        current = store.settings()
        if body.keys() - current.keys():
            raise ValueError('지원하지 않는 설정 항목입니다.')
        proposed = {**current, **body}
        if proposed["provider"] != "chatgpt" or proposed.get("chatgpt_account_id")!="pi-local-chatgpt":
            raise ValueError("제공자를 선택하세요.")
        if type(proposed['max_attempts']) is not int or not 1 <= proposed['max_attempts'] <= 3:
            raise ValueError('최대 시도 횟수는 1~3회입니다.')
        if not isinstance(proposed['role_thinking'], dict):
            raise ValueError('역할별 추론량 설정을 확인하세요.')
        if any(proposed['role_thinking'].get(r) not in ('minimal','low','medium','high','auto') for r in ('screen','detail','review')):
            raise ValueError('역할별 추론량 설정을 확인하세요.')
        if not isinstance(proposed['retrieval_limit'],int) or not 1<=proposed['retrieval_limit']<=12 or not isinstance(proposed['transcript_char_limit'],int) or not 1000<=proposed['transcript_char_limit']<=16000:
            raise ValueError('검색 구간은 1~12개, 전송 문맥은 1,000~16,000자로 설정하세요.')
        model_keys = ('screen_model', 'detail_model', 'review_model')
        tasks = proposed['subscription_task_models']
        if not isinstance(tasks, dict) or tasks.keys() - {'notes', 'summary', 'examples'}:
            raise ValueError('강의실 작업별 모델 설정을 확인하세요.')
        if any(k in body and proposed[k] != current[k] for k in (*model_keys, 'subscription_task_models')):
            available = {m['id'] for m in pi_structured.models(proposed['chatgpt_account_id'])}
            if any(not isinstance(m, str) or m not in available for m in [*(proposed[k] for k in model_keys), *tasks.values()]):
                raise ValueError('연결한 Pi 구독에서 제공하는 모델을 선택하세요.')
        store.execute("UPDATE settings SET value=? WHERE id=1",(dumps(proposed),))
        return {"ok":True}

    @app.get("/api/usage")
    def usage():
        calls = store.all("""SELECT a.id,a.job_id,a.page_id,a.stage,a.provider,a.model,a.state,a.usage,
                a.error,a.created,a.sent_at,a.attempt,
                COALESCE(p.number,json_extract(u.page_snapshot,'$.number')) number,
                COALESCE(f.name,json_extract(u.page_snapshot,'$.file_name')) file_name
            FROM calls a LEFT JOIN pages p ON p.id=a.page_id LEFT JOIN files f ON f.id=p.file_id
            LEFT JOIN units u ON u.job_id=a.job_id AND u.page_id=a.page_id
            WHERE a.provider='chatgpt' AND (a.state='unknown' OR a.id IN
                (SELECT id FROM calls WHERE provider='chatgpt' ORDER BY created DESC LIMIT 300))
            ORDER BY (a.state='unknown') DESC,a.created DESC""")
        return {"request_count": store.request_count(), "calls": calls,
                "cache_hits": store.one("SELECT COUNT(*) n FROM cache_hits")["n"]}

    @app.get('/api/chatgpt/status')
    def chatgpt_status():
        return pi_structured.status(store)

    @app.get('/api/chatgpt/models/{account_id}')
    def chatgpt_models(account_id:str):
        return {'models':pi_structured.models(account_id)}

    @app.post('/api/chatgpt/activate')
    def chatgpt_activate(body:dict):
        account=body.get('account_id');model=body.get('model')
        available={m['id'] for m in pi_structured.models(account)}
        task_models=body.get('task_models',{k:model for k in ('notes','summary','examples')})
        if (not isinstance(task_models,dict) or set(task_models)!={'notes','summary','examples'} or
                any(not isinstance(v,str) or v not in available for v in task_models.values()) or model not in available):
            raise ValueError('사용 가능한 ChatGPT 모델을 선택하세요.')
        cfg=store.settings();cfg.update(provider='chatgpt',chatgpt_account_id=account,
            screen_model=model,detail_model=model,review_model=model,subscription_task_models=task_models)
        store.execute('UPDATE settings SET value=? WHERE id=1',(dumps(cfg),))
        return {'ok':True,'message':'새 필기·요약·예제와 채점에 ChatGPT 구독을 사용합니다. 기존 작업은 생성 당시 설정을 유지합니다.'}

    @app.post('/api/chatgpt/calls/{call_id}/resolve')
    def chatgpt_resolve(call_id:str,body:dict):
        if body.get('confirmed') is not True:raise ValueError('ChatGPT 사용 기록을 확인한 뒤 재시도를 허용하세요.')
        with store.connect(True) as conn:
            updated = conn.execute("""UPDATE calls SET state='reconciled',error='사용자 확인 후 재시도 허용'
                WHERE id=? AND provider='chatgpt' AND state='unknown'""", (call_id,))
            if not updated.rowcount:
                raise ValueError('완료 여부가 미확인인 구독 요청이 없습니다.')
        return {'ok':True}


app = create_app()
