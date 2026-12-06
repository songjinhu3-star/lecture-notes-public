"""Course-scoped chat attachments, parsed locally without executing uploaded files."""
import io
import json
import shutil
import time
import zipfile
from pathlib import Path

import fitz
from PIL import Image,ImageOps
from fastapi import File,UploadFile,HTTPException
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from .store import uid

MAX_BYTES=20*1024*1024
MAX_FILES=5
MAX_IMAGES=20
ALLOWED={'.png','.jpg','.jpeg','.webp','.gif','.pdf','.txt','.md','.csv','.py','.json','.docx','.pptx'}

def initialize(store):
    with store.connect(True) as c:
        c.execute('''CREATE TABLE IF NOT EXISTS ai_chat_attachments(
          id TEXT PRIMARY KEY,course_id TEXT NOT NULL,message_id TEXT,name TEXT NOT NULL,
          kind TEXT NOT NULL,size INTEGER NOT NULL,text TEXT NOT NULL,notice TEXT NOT NULL,
          image_count INTEGER NOT NULL,created REAL NOT NULL)''')
        c.execute('CREATE INDEX IF NOT EXISTS chat_attachment_message ON ai_chat_attachments(message_id)')

def folder(store,aid):
    # IDs come from a checked database row or a freshly generated UUID.
    if len(aid)!=32 or any(c not in '0123456789abcdef' for c in aid):raise ValueError('첨부 파일 번호를 확인해 주세요.')
    root=(store.root/'chat-attachments').resolve();target=(root/aid).resolve()
    target.relative_to(root)
    return target

def require_attachment(store,cid,aid):
    a=store.one('SELECT a.* FROM ai_chat_attachments a JOIN courses c ON c.id=a.course_id WHERE a.id=? AND a.course_id=? AND c.deleted=0',(aid,cid))
    if not a:raise ValueError('이 과목의 첨부 파일을 찾을 수 없습니다.')
    return a

def public(a):
    return {k:a[k] for k in ('id','name','kind','size','notice','image_count')}

def messages(store,mid):
    return [public(a) for a in store.all('SELECT * FROM ai_chat_attachments WHERE message_id=? ORDER BY created,id',(mid,))]

def pending(store,cid):
    return [public(a) for a in store.all('SELECT * FROM ai_chat_attachments WHERE course_id=? AND message_id IS NULL ORDER BY created,id',(cid,))]

def check_archive(path):
    with zipfile.ZipFile(path) as z:
        infos=z.infolist()
        if len(infos)>3000 or sum(i.file_size for i in infos)>100*1024*1024:raise ValueError('압축된 문서가 너무 큽니다. PDF나 텍스트로 저장해 첨부해 주세요.')

def parse(path,name):
    ext=Path(name).suffix.lower();text='';images=[];notice='';kind='document'
    if ext in {'.png','.jpg','.jpeg','.webp','.gif'}:
        kind='image'
        with Image.open(path) as im:
            if im.width*im.height>40_000_000:raise ValueError('이미지가 너무 큽니다. 가로·세로 크기를 줄여 주세요.')
            if getattr(im,'n_frames',1)>1:notice='움직이는 이미지는 첫 장을 읽습니다.'
            im=ImageOps.exif_transpose(im).convert('RGB');im.thumbnail((2200,2200))
            out=io.BytesIO();im.save(out,format='PNG');images=[out.getvalue()]
    elif ext=='.pdf':
        with fitz.open(path) as doc:
            if doc.needs_pass:raise ValueError('암호를 해제한 PDF를 첨부해 주세요.')
            if not 1<=len(doc)<=12:raise ValueError('대화 첨부 PDF는 1~12쪽을 지원합니다. 필요한 쪽만 나누거나 과목 강의자료에 올려 주세요.')
            for page in doc:
                text+=f'\n[{page.number+1}쪽]\n'+page.get_text()[:12000]
                scale=min(1.7,1600/max(page.rect.width,page.rect.height))
                images.append(page.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False).tobytes('png'))
            notice=f'PDF {len(doc)}쪽의 이미지와 텍스트를 함께 읽습니다.'
    elif ext=='.docx':
        check_archive(path)
        from docx import Document
        doc=Document(path)
        text='\n'.join(p.text for p in doc.paragraphs)+'\n'+'\n'.join(' | '.join(c.text for c in row.cells) for table in doc.tables for row in table.rows)
        notice='문서의 텍스트와 표를 읽습니다. 그림·수식은 PDF나 사진으로 첨부해 주세요.'
    elif ext=='.pptx':
        check_archive(path)
        from pptx import Presentation
        deck=Presentation(path)
        text='\n'.join(f'[{i+1}쪽]\n'+'\n'.join(shape.text if shape.has_text_frame else '\n'.join(' | '.join(c.text for c in row.cells) for row in shape.table.rows) if shape.has_table else '' for shape in slide.shapes) for i,slide in enumerate(deck.slides))
        notice='슬라이드의 텍스트와 표를 읽습니다. 그림·수식은 PDF나 사진으로 첨부해 주세요.'
    else:
        raw=path.read_bytes()
        for encoding in ('utf-8-sig','utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'cp949'):
            try:text=raw.decode(encoding);break
            except UnicodeError:continue
        if not text or '\x00' in text:raise ValueError('텍스트 인코딩을 읽을 수 없습니다. UTF-8 텍스트로 저장해 주세요.')
    if not text.strip() and not images:raise ValueError('읽을 수 있는 텍스트가 없습니다. PDF 또는 사진으로 첨부해 주세요.')
    if len(text)>60000:notice+=' 긴 문서는 앞 60,000자에서 먼저 발췌하며, 필요하면 원본을 추가로 읽습니다.'
    return kind,text[:60000],images,notice.strip()

def save_upload(store,cid,aid,name,size):
    target=folder(store,aid)
    try:kind,text,images,notice=parse(target/'original',name)
    except ValueError:raise
    except Exception:raise ValueError('파일을 읽을 수 없습니다. 지원 형식인지, 손상되지 않았는지 확인해 주세요.')
    for i,data in enumerate(images):(target/f'image-{i}.png').write_bytes(data)
    with store.connect(True) as c:
        if not c.execute('SELECT 1 FROM courses WHERE id=? AND deleted=0',(cid,)).fetchone():raise ValueError('과목을 찾을 수 없습니다.')
        if c.execute('SELECT count(*) FROM ai_chat_attachments WHERE course_id=? AND message_id IS NULL',(cid,)).fetchone()[0]>=MAX_FILES:
            raise ValueError('한 번에 첨부 5개까지 보낼 수 있습니다. 기존 첨부를 보내거나 제거해 주세요.')
        c.execute('INSERT INTO ai_chat_attachments VALUES(?,?,NULL,?,?,?,?,?,?,?)',(aid,cid,name,kind,size,text,notice,len(images),time.time()))
    return public(require_attachment(store,cid,aid))

def bind(c,cid,mid,ids):
    if not isinstance(ids,list) or len(ids)>MAX_FILES or any(not isinstance(a,str) for a in ids) or len(set(ids))!=len(ids):raise ValueError('첨부 파일은 서로 다른 5개까지 선택해 주세요.')
    rows=[]
    for aid in ids:
        a=c.execute('SELECT * FROM ai_chat_attachments WHERE id=? AND course_id=? AND message_id IS NULL',(aid,cid)).fetchone()
        if not a:raise ValueError('첨부 파일이 다른 과목에 있거나 이미 전송·제거되었습니다.')
        rows.append(a)
    if sum(a['image_count'] for a in rows)>MAX_IMAGES:raise ValueError('한 질문의 사진과 PDF 페이지는 합쳐서 20장까지 지원합니다. 나누어 보내 주세요.')
    for aid in ids:c.execute('UPDATE ai_chat_attachments SET message_id=? WHERE id=?',(mid,aid))

def context(store,mid,query):
    from .chat_context import score
    entries=[];images=[]
    for a in store.all('SELECT * FROM ai_chat_attachments WHERE message_id=? ORDER BY created,id',(mid,)):
        text=a['text']
        chunks=[text[i:i+3000] for i in range(0,len(text),3000)]
        ranked=sorted(range(len(chunks)),key=lambda i:score(query,chunks[i]),reverse=True)[:4]
        snippet='\n…\n'.join(chunks[i] for i in sorted(ranked))
        image_numbers=[]
        for i in range(a['image_count']):
            images.append((folder(store,a['id'])/f'image-{i}.png').read_bytes());image_numbers.append(len(images))
        entries.append({'attachment_id':a['id'],'name':a['name'],'text':snippet,'excerpt':len(text)>12000,'notice':a['notice'],'image_numbers':image_numbers})
    return entries,images

def routes(app,chat):
    store=chat.store
    @app.post('/api/courses/{cid}/ai-chat/attachments')
    async def upload(cid:str,file:UploadFile=File(...)):
        chat.require_course(cid)
        name=Path((file.filename or 'attachment').replace('\\','/')).name[:180]
        if Path(name).suffix.lower() not in ALLOWED:
            await file.close();raise ValueError('지원 형식: 사진(PNG/JPG/WebP/GIF), PDF, TXT, MD, CSV, PY, JSON, DOCX, PPTX')
        aid=uid();target=folder(store,aid);target.mkdir(parents=True)
        total=0;ok=False
        try:
            with (target/'original').open('xb') as dest:
                while chunk:=await file.read(1024*1024):
                    total+=len(chunk)
                    if total>MAX_BYTES:raise ValueError('대화 첨부는 파일당 최대 20MB입니다.')
                    dest.write(chunk)
            if not total:raise ValueError('빈 파일은 첨부할 수 없습니다.')
            result=await run_in_threadpool(save_upload,store,cid,aid,name,total);ok=True;return result
        finally:
            await file.close()
            if not ok:
                folder(store,aid).relative_to((store.root/'chat-attachments').resolve());shutil.rmtree(target)

    @app.post('/api/courses/{cid}/ai-chat/attachments/{aid}/remove')
    def remove(cid:str,aid:str):
        chat.require_course(cid)
        with store.connect(True) as c:
            a=c.execute('SELECT * FROM ai_chat_attachments WHERE id=? AND course_id=?',(aid,cid)).fetchone()
            if not a:raise ValueError('첨부 파일을 찾을 수 없습니다.')
            if a['message_id']:raise ValueError('이미 보낸 첨부는 이 버튼으로 지울 수 없습니다.')
            c.execute('DELETE FROM ai_chat_attachments WHERE id=?',(aid,))
        target=folder(store,aid)
        if target.exists():shutil.rmtree(target)
        return {'ok':True}

    @app.get('/api/courses/{cid}/ai-chat/attachments/{aid}')
    def download(cid:str,aid:str,preview:bool=False):
        a=require_attachment(store,cid,aid);root=folder(store,aid)
        if preview:
            if not a['image_count']:raise HTTPException(404)
            return FileResponse(root/'image-0.png',media_type='image/png',headers={'Cache-Control':'private, no-store'})
        return FileResponse(root/'original',filename=a['name'],media_type='application/octet-stream',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})
