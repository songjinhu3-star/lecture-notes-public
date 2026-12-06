"""Durable chapter actions for the course sidebar."""
import json
import re
import unicodedata

from jsonschema import ValidationError, validate

from .chat_actions import CHAPTER_SET_SCHEMA, file_for, job_for, page_ids
from .lifecycle import resume_in_transaction
from .store import digest, dumps


def chapter_key(label):
    text = unicodedata.normalize('NFKC', label).casefold()
    number = re.search(r'(?<![a-z0-9])(?:제\s*)?(\d+|[ivxlcdm]+)\s*장',text)
    if not number:
        return ''.join(text.split())
    token = number[1]
    if token.isdecimal():
        return str(int(token))
    values = dict(i=1,v=5,x=10,l=50,c=100,d=500,m=1000)
    return str(sum(-values[ch] if i+1<len(token) and values[ch]<values[token[i+1]] else values[ch]
                   for i,ch in enumerate(token)))


def source(store,cid,chapter):
    file = file_for(store,cid,chapter['file_id'])
    if file['kind'] not in ('exam','material'):
        raise ValueError('출제할 강의자료 또는 기출 파일을 선택하세요.')
    pages = page_ids(store,cid,[chapter],file['kind'])
    if not chapter['label'].strip() or not chapter['instruction'].strip():
        raise ValueError('장 이름과 출제 범위를 확인하세요.')
    return file,pages


def existing(store,cid,chapter,file,pages):
    jid = chapter['existing_job_id']
    if not jid:
        return
    job = job_for(store,cid,jid)
    settings = json.loads(job['config']).get('question_settings',{})
    key = chapter_key(chapter['label'])
    tracked = store.one('SELECT label,file_id FROM ai_chat_chapter_jobs WHERE job_id=?',(jid,))
    original = unicodedata.normalize('NFKC',job['instruction']).casefold()
    if tracked:
        label_ok = tracked['file_id']==file['id'] and chapter_key(tracked['label'])==key
    elif key.isdecimal():
        multiple = re.search(r'(?:\d+|[ivxlcdm]+)\s*(?:장\s*)?(?:[~～–-]|부터)\s*(?:제\s*)?(?:\d+|[ivxlcdm]+)\s*장',original)
        label_ok = chapter_key(original)==key and not multiple
    else:
        label_ok = key in ''.join(original.split())
    units = store.all('SELECT u.page_id,p.file_id FROM units u JOIN pages p ON p.id=u.page_id WHERE u.job_id=?',(jid,))
    refs = {r['page_id'] for r in units}
    files = {r['file_id'] for r in units}
    source_ok = files=={file['id']} or file['name'] in job['instruction']
    if (job['kind']!='examples' or not label_ok or not source_ok or not set(pages)<=refs or
            settings.get('source_mode','material')!=('exam' if file['kind']=='exam' else 'material') or
            (chapter['count'] and settings.get('count') and settings['count']!=chapter['count'] and settings.get('request_resolved'))):
        raise ValueError(f"{chapter['label']}에 연결한 예제의 자료·장·범위·문항 수를 확인하세요.")


def prepare_chapters(store,cid,action):
    try:
        validate(action,CHAPTER_SET_SCHEMA)
    except ValidationError as error:
        raise ValueError('장별 예제 요청의 자료와 범위를 확인하세요.') from error
    seen=set()
    jobs=set()
    result=[]
    for chapter in action['chapters']:
        file,pages=source(store,cid,chapter)
        existing(store,cid,chapter,file,pages)
        key=(file['id'],chapter_key(chapter['label']))
        jid=chapter['existing_job_id']
        if key in seen or (jid and jid in jobs):
            raise ValueError('같은 장이나 작업이 두 번 포함되었습니다.')
        seen.add(key)
        jobs.add(jid)
        result.append(({'type':'chapter_example',**chapter},chapter['label']+' 예제'))
    return result


def dispatch(store,cid,aid,chapter):
    from .classroom_service import create_job
    from .pipeline import Pipeline
    with store.asset_lock:
        file,pages=source(store,cid,chapter)
        existing(store,cid,chapter,file,pages)
        signature=digest([cid,file['id'],pages,chapter_key(chapter['label']),chapter['instruction'].strip(),
                          chapter['mode'],chapter['count']])
        jid=chapter['existing_job_id']
        if not jid:
            prior=store.one("""SELECT j.id FROM ai_chat_chapter_jobs t JOIN jobs j ON j.id=t.job_id
                               WHERE t.signature=? AND j.course_id=? AND j.status<>'deleted' ORDER BY j.created DESC LIMIT 1""",(signature,cid))
            jid=prior['id'] if prior else None

        def attach(conn,jid):
            row=conn.execute('SELECT status FROM jobs WHERE id=? AND course_id=?',(jid,cid)).fetchone()
            if not row or row[0]=='deleted':
                raise ValueError('연결할 예제가 삭제되었습니다.')
            status=row[0]
            if status in ('blocked','failed','paused','cancelled'):
                resume_in_transaction(conn,jid)
            receipt={'type':'open_job','job_id':jid,'page':1,'chapter':chapter['label']}
            conn.execute("""INSERT INTO ai_chat_chapter_jobs(job_id,label,file_id,signature,retry_left)
                            VALUES(?,?,?,?,1) ON CONFLICT(job_id) DO UPDATE SET signature=excluded.signature""",
                         (jid,chapter['label'],file['id'],signature))
            conn.execute("UPDATE ai_chat_actions SET status='complete',result=?,error=NULL WHERE id=?",(dumps(receipt),aid))

        if jid:
            with store.connect(True) as conn:
                attach(conn,jid)
            return
        mode='exam' if file['kind']=='exam' else 'material'
        settings={'mode':chapter['mode'],'count':chapter['count'],'source_mode':mode,'request_priority':True,'interactive':True}
        if mode=='exam':
            settings['exam_page_ids']=pages
        instruction=f"{chapter['label']} · 「{file['name']}」 {chapter['start']}~{chapter['end']}쪽\n{chapter['instruction']}"
        create_job(Pipeline(store),cid,{'kind':'examples','page_ids':pages,'instruction':instruction,'question_settings':settings},
                   allow_source_only=True,on_job=attach)


def follow_up(store):
    # An uncommitted chapter receipt can safely be dispatched again. Creation,
    # attachment and the receipt commit together.
    pending=store.one("""SELECT a.id,a.course_id,a.spec FROM ai_chat_actions a
                         JOIN ai_chat_messages m ON m.id=a.message_id JOIN courses c ON c.id=a.course_id
                         WHERE a.status='pending' AND json_extract(a.spec,'$.type')='chapter_example'
                         AND c.deleted=0 AND m.status IN ('complete','interrupted') ORDER BY a.created LIMIT 1""")
    if pending:
        try:
            dispatch(store,pending['course_id'],pending['id'],json.loads(pending['spec']))
        except ValueError as error:
            store.execute("UPDATE ai_chat_actions SET status='failed',error=? WHERE id=?",(str(error),pending['id']))
        return True
    with store.connect() as conn:
        row=conn.execute("""SELECT j.id,j.status,j.error FROM ai_chat_chapter_jobs t JOIN jobs j ON j.id=t.job_id
                            JOIN courses c ON c.id=j.course_id WHERE t.retry_left=1 AND c.deleted=0
                            AND j.status IN ('failed','blocked') ORDER BY j.created LIMIT 1""").fetchone()
    if not row:
        return False
    with store.connect(True) as conn:
        if not conn.execute("""UPDATE ai_chat_chapter_jobs SET retry_left=0 WHERE job_id=? AND retry_left=1
                               AND EXISTS(SELECT 1 FROM jobs WHERE id=? AND status=?)""",
                            (row['id'],row['id'],row['status'])).rowcount:
            return False
        # A user stop, missing evidence, account or budget block needs to stay visible.
        # Retry failed generation or exhausted item validation once from its checkpoint.
        if row['status']=='failed' or (row['error'] or '').startswith('questions:item:'):
            try:
                resume_in_transaction(conn,row['id'])
            except ValueError:
                pass

    return True
