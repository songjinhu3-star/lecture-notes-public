"""Source tools for a saved classroom job. A job can inspect only its selected pages."""
import json
from . import chat_files
from .control import Cancelled
import base64

def text(value):
    return {"type":"text","text":value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)}

def image(data):
    return {"type":"image","mimeType":"image/png","data":base64.b64encode(data).decode()}
from .desk_pi import WorkbookToolError


class JobPages:
    def __init__(self, store, job):
        self.store = store
        self.job_id = job['id']
        self.course = job['course_id']
        self.page_options = json.loads(job['config']).get('page_options', {})

    def cancelled(self):
        try:
            self.store.check_job(self.job_id)
        except Cancelled:
            return True
        return False

    def __call__(self, name, args, work):
        if name != 'job_pages':
            raise WorkbookToolError('강의실 원문 도구를 확인하세요.')
        index = args.get('page', 1)
        if type(index) is not int or index < 1:
            raise WorkbookToolError('작업 쪽 번호는 1부터 시작합니다.')
        query = """SELECT u.ordinal+1 AS page,p.id AS page_id,p.file_id,f.name,p.title,p.number+1 AS original
            FROM units u JOIN pages p ON p.id=u.page_id JOIN files f ON f.id=p.file_id
            JOIN courses c ON c.id=f.course_id
            WHERE u.job_id=? AND f.course_id=? AND c.deleted=0 AND f.status='ready' """
        op = args.get('op')
        if op == 'list':
            return [text(self.store.all(query+'AND u.ordinal>=? ORDER BY u.ordinal LIMIT 50',
                                        (self.job_id, self.course, index-1)))]
        if op != 'read':
            raise WorkbookToolError('list 또는 read를 선택하세요.')
        with self.store.asset_lock:
            row = self.store.one(query+'AND u.ordinal=?',(self.job_id,self.course,index-1))
            if not row:
                raise WorkbookToolError('작업에 포함된 쪽을 선택하세요.')
            if self.page_options.get(row['page_id'],{}).get('visual_mode') == 'exclude':
                saved=self.store.one('SELECT data FROM pages WHERE id=?',(row['page_id'],))
                return [text({'name':row['name'],'original':row['original'],'text':json.loads(saved['data']).get('text','')[:12000]})]
            try:
                data, images = chat_files.read(self.store, self.course, {
                    'type':'read_file','source':'course','file_id':row['file_id'],
                    'start':row['original'],'end':row['original'],'query':'',
                })
            except ValueError as exc:
                raise WorkbookToolError(str(exc)) from exc
        return [text(data), *map(image, images)]
