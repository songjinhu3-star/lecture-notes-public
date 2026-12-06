"""Classroom operations shared by the UI and agent tools."""
import hashlib
import os
import time
from pathlib import Path
from .store import uid


def save_upload(store, course_id, kind, filename, stream):
    if kind not in ("material","script","exam"):
        raise ValueError("업로드 종류가 올바르지 않습니다.")
    name = Path((filename or "upload").replace("\\","/")).name[:180]
    suffix = Path(name).suffix.lower()
    allowed = (".pdf",".ppt",".pptx",".jpg",".jpeg",".png",".webp") if kind=="material" else (".txt",".pdf",".docx",".png",".jpg",".jpeg") if kind=="exam" else (".txt",".pdf",".docx")
    if suffix not in allowed:
        raise ValueError("지원 형식: "+", ".join(allowed))
    file_id = uid()
    path = store.root/"files"/(file_id+suffix)
    staging = path.with_suffix(suffix+".part")
    hasher = hashlib.sha256()
    total = 0
    try:
        with open(staging,"xb") as dest:
            while chunk := stream.read(1024*1024):
                total += len(chunk)
                if total > 100*1024*1024:
                    raise ValueError("파일당 최대 100MB입니다.")
                hasher.update(chunk)
                dest.write(chunk)
            dest.flush()
            os.fsync(dest.fileno())
        if not total:
            raise ValueError("빈 파일입니다.")
        sha = hasher.hexdigest()
        with store.asset_lock:
            # Entire dedup + durable metadata registration occurs under one lock.
            with store.connect(True) as c:
                if not c.execute("SELECT 1 FROM courses WHERE id=? AND deleted=0",(course_id,)).fetchone():
                    raise ValueError("과목을 확인하세요.")
                old = c.execute("SELECT * FROM files WHERE course_id=? AND kind=? AND sha=?",(course_id,kind,sha)).fetchone()
                if old:
                    if old['status'] in ('delete_requested','deleting','delete_failed'):
                        raise ValueError('같은 파일의 삭제가 끝난 뒤 다시 업로드하세요.')
                    if old["status"]=="failed":
                        # Recover a interrupted upload without discarding IDs/overrides.
                        old_path = Path(old["path"])
                        staging.replace(old_path)
                        c.execute("UPDATE files SET status='pending',error=NULL WHERE id=?",(old["id"],))
                    return {"id":old["id"],"duplicate":True}
                c.execute("INSERT INTO files(id,course_id,kind,name,sha,path,status,created) VALUES(?,?,?,?,?,?,'storing',?)",(file_id,course_id,kind,name,sha,str(path),time.time()))
            staging.replace(path)
            store.execute("UPDATE files SET status='pending' WHERE id=?",(file_id,))
    except BaseException:
        store.execute("UPDATE files SET status='failed',error='업로드 저장이 중단되었습니다. 다시 업로드하세요.' WHERE id=?",(file_id,))
        raise
    finally:
        if staging.exists():
            staging.unlink()
    return {"id":file_id,"duplicate":False}


def create_job(pipeline, course_id, body, *, allow_source_only=False, on_job=None):
    store = pipeline.store
    instruction = str(body.get("instruction", ""))
    kind = body.get("kind", "notes")
    if len(instruction) > 4000:
        raise ValueError("자유 지시는 4,000자 이내로 입력하세요.")
    if kind == "exam":
        raise ValueError("기출 유형 분석은 업로드 후 자동으로 시작됩니다.")
    with store.asset_lock:
        existing = {r['id'] for r in store.all('SELECT id FROM jobs WHERE course_id=?', (course_id,))}
        job_id = pipeline.create_job(
            course_id, body.get("page_ids", []), kind, instruction, body.get("base_job"),
            body.get("question_settings"), body.get("summary_settings"), allow_source_only=allow_source_only, **({"on_job":on_job} if on_job else {}),
        )
        saved = store.one('SELECT instruction,kind FROM jobs WHERE id=?', (job_id,))
    return {"id":job_id, **saved, "reused":job_id in existing}
