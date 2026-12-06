"""Course-scoped tools available to the agent when a request needs classroom data."""
import base64
import io
import json
import time
from . import chat_actions, classroom_service
from .ai_chat import ChatInterrupted


def wait_for_classroom(store):
    ready=getattr(store,'classroom_ready',None)
    if ready is not None:
        try:
            ready.result()
        except Exception as exc:
            raise ValueError('강의실 복구에 실패했습니다. 서버 로그를 확인하세요.') from exc


class ClassroomTool:
    def __init__(self, store, owner, courses, files, run_id, cancelled, status, *, receipt_table="classroom_requests"):
        self.receipt_table = receipt_table
        self.store, self.owner, self.courses = store, owner, courses
        self.files, self.run_id = files, run_id
        self.cancelled, self.status = cancelled, status
        self.jobs = {}
        if run_id:
            for row in store.all(f'SELECT receipt FROM {self.receipt_table} WHERE run=?',(run_id,)):
                item = json.loads(row['receipt'])
                self.jobs[item['job']] = item

    def __call__(self, args):
        wait_for_classroom(self.store)
        op = args.get('op')
        if op == 'courses':
            return [{'id':cid, 'name':name} for cid,name in self.courses.items()]
        cid = args.get('course')
        if not cid and len(self.courses) == 1:
            cid = next(iter(self.courses))
        if cid not in self.courses:
            raise ValueError('이 요청에서 사용 가능한 과목을 선택하세요.')
        if not self.store.one(
                'SELECT 1 FROM courses WHERE id=? AND deleted=0', (cid,)):
            raise ValueError('이 요청에서 사용 가능한 과목을 선택하세요.')
        if op == 'list':
            return chat_actions.inventory(self.store, cid)
        if op == 'save':
            return self.save_attachment(cid, args)
        if op == 'wait_file':
            def file_state():
                row = chat_actions.file_for(self.store, cid, args.get('file'))
                return {k:row[k] for k in ('id','name','status','error')}
            return self.wait(file_state, ('pending','processing'), '강의자료 추출 대기 중')
        if op == 'create':
            action = dict(type='create_job', kind=args.get('kind'), ranges=args.get('ranges', []),
                          instruction=args.get('instruction',''), count=args.get('count'),
                          mode=args.get('mode','recall'), source_mode=args.get('source_mode','material'),
                          summary_pages=args.get('summary_pages'), page=1, job_id='', file_id='')
            signature=json.dumps([cid, action],sort_keys=True,ensure_ascii=False)
            if self.run_id:
                prior=self.store.one(f'SELECT result FROM {self.receipt_table} WHERE run=? AND signature=?',(self.run_id,signature))
                if prior:
                    return json.loads(prior['result'])
            def remember(db,jid):
                item={'course':cid,'job':jid,'kind':action['kind']}
                result={'type':'open_job','job_id':jid,'page':1,'message':'접수된 강의실 작업입니다.'}
                db.execute(f'INSERT INTO {self.receipt_table} VALUES(?,?,?,?)',
                           (self.run_id,signature,json.dumps(item),json.dumps(result)))
            result=chat_actions.execute(self.store,cid,action,on_job=remember if self.run_id else None)
            jid=result['job_id']
            self.jobs[jid]={'course':cid,'job':jid,'kind':action['kind']}
            return result
        if op == 'cancel':
            from .lifecycle import request_cancel
            job = chat_actions.job_for(self.store, cid, args.get('job'))
            return request_cancel(self.store, job['id'])
        if op in ('status','wait','read'):
            job_id = args.get('job')
            def job_state():
                job = chat_actions.job_for(self.store, cid, job_id)
                return {k:job[k] for k in ('id','kind','status','error')}
            if op == 'wait':
                return self.wait(job_state, ('queued','running','cancelling'), '강의실 작업 결과 대기 중')
            result = job_state()
            if op == 'read':
                page = args.get('page',1)
                if type(page) is not int or page < 1:
                    raise ValueError('작업 페이지를 1부터 지정하세요.')
                unit = self.store.one('SELECT status,notes,result,error FROM units WHERE job_id=? AND ordinal=?',
                                      (job_id, page-1))
                if not unit:
                    raise ValueError('작업의 페이지 범위를 확인하세요.')
                result['unit'] = {k:(v[:12000] if isinstance(v,str) else v) for k,v in unit.items()}
            else:
                result['units'] = self.store.all('SELECT status,count(*) AS n FROM units WHERE job_id=? GROUP BY status',
                                                 (job_id,))
            return result
        raise ValueError('지원하는 강의실 작업을 선택하세요.')

    def save_attachment(self, cid, args):
        name, raw = self.attachment(args)
        return classroom_service.save_upload(self.store, cid, args.get('kind','material'), name, io.BytesIO(raw))

    def attachment(self,args):
        index = args.get('attachment')
        saved = args.get('saved_attachment')
        if (index is None) == (saved is None):
            raise ValueError('현재 첨부 순번 또는 이전 첨부 ID 하나를 지정하세요.')
        if index is not None:
            if type(index) is not int or not 1 <= index <= len(self.files):
                raise ValueError('이번 메시지의 첨부를 선택하세요.')
            f = self.files[index-1]
            name, raw = f['name'], base64.b64decode(f['data'], validate=True)
        else:
            if type(saved) is not int or saved < 1:
                raise ValueError('이전 첨부 ID를 확인하세요.')
            row = self.store.one('SELECT f.name,f.raw FROM desk_originals f JOIN desk_turns t ON t.rowid=f.turn '
                                 'WHERE t.project=? AND t.thread=? AND f.id=?', (*self.owner, saved))
            if not row:
                raise ValueError('이 대화에 저장된 첨부를 선택하세요.')
            name, raw = row['name'], row['raw']
        return name, raw

    def wait(self, read, active, label):
        self.status(label)
        while not self.cancelled():
            row = read()
            if row['status'] not in active:
                return row
            time.sleep(.5)
        raise ChatInterrupted()
