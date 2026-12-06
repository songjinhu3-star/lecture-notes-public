"""Immutable revisions of saved notes, reusing original analysis checkpoints."""
import json
import time
from .store import dumps, digest, uid
from .engine import PIPELINE_VERSION


def seed_for(c, job_id, unit):
    for stage in ('original_repair', 'original_revise', 'original_generate'):
        row=c.execute("SELECT value FROM steps WHERE job_id=? AND page_id=? AND stage=? AND status='complete'",(job_id,unit['page_id'],stage)).fetchone()
        if row:return json.loads(row[0])
    annotations=[]
    for note in json.loads(unit['notes'] or '[]'):
        anchors=note.get('anchors',[])
        if not anchors:continue
        anchor=anchors[0];visual=anchor['region_id'].startswith('original:visual:')
        box=(note.get('boxes') or [[0,0,0,0]])[0]
        annotations.append(dict(type={'highlight':'note','underline':'underline','circle':'circle'}.get(note.get('mark'),'note'),
            anchor_id='visual' if visual else anchor['region_id'],quote='' if visual else anchor['quote'],occurrence=anchor.get('occurrence',0),
            target_label=note.get('target_label',''),box_2d=[round(box[i]*1000) for i in (1,0,3,2)] if visual else [0,0,0,0],
            text=note['text'],source=note['source'],segment_id=note.get('segment_id',''),evidence=note.get('evidence',''),
            confidence='high' if note.get('status')=='verified' else 'low'))
    return {'annotations':annotations,'uncertainties':[]}


def create_revision(store, course_id, parent_id, page_ids, instruction):
    if not isinstance(instruction,str) or not instruction.strip() or len(instruction)>4000:
        raise ValueError('수정 요청을 1~4,000자로 입력하세요.')
    if not isinstance(page_ids,list) or not page_ids or any(not isinstance(x,str) for x in page_ids):
        raise ValueError('수정할 페이지를 선택하세요.')
    instruction=instruction.strip()
    with store.asset_lock,store.connect(True) as c:
        parent=c.execute("SELECT * FROM jobs WHERE id=? AND course_id=? AND kind='notes' AND status NOT IN ('deleted','queued','running','cancelling')",(parent_id,course_id)).fetchone()
        if not parent:raise ValueError('이 과목의 처리가 끝난 필기 작업을 선택하세요.')
        units=[dict(u) for u in c.execute('SELECT * FROM units WHERE job_id=? ORDER BY ordinal',(parent_id,))]
        if any(u['status'] not in ('complete','needs_review','no_notes') for u in units):
            raise ValueError('실패하거나 미완료인 페이지를 먼저 재개해 완료한 뒤 수정하세요.')
        wanted=set(page_ids)
        if not wanted.issubset({u['page_id'] for u in units}):raise ValueError('이 필기 작업에 있는 페이지만 수정할 수 있습니다.')
        if c.execute("SELECT 1 FROM job_files j LEFT JOIN files f ON f.id=j.file_id WHERE j.job_id=? AND (f.id IS NULL OR f.status<>'ready')",(parent_id,)).fetchone():
            raise ValueError('기존 작업의 자료가 삭제되었거나 처리 중입니다. 자료 상태를 확인하세요.')
        from .engine import task_settings
        from .store import find_saved_job
        original=json.loads(parent['config']);cfg=task_settings(store.settings(),'notes')
        cfg.update(segment_ids=original.get('segment_ids',[]),page_options=original.get('page_options',{}),pipeline_version=PIPELINE_VERSION,
                   revision={'parent_job':parent_id,'page_ids':sorted(wanted),'previous_instruction':parent['instruction'],'version':1})
        seeds={u['page_id']:seed_for(c,parent_id,u) for u in units if u['page_id'] in wanted}
        fingerprint, saved_id = find_saved_job(c, course_id, 'notes', instruction, cfg,
            lambda settings: digest(['notes-revision.1', course_id, parent_id, settings, instruction, seeds]))
        if saved_id:
            return saved_id
        jid=uid()
        c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,NULL)',(jid,course_id,'notes',fingerprint,'queued',dumps(cfg),instruction,time.time()))
        for u in units:
            selected=u['page_id'] in wanted
            c.execute('INSERT INTO units(job_id,page_id,ordinal,status,stage,error,notes,result,page_snapshot) VALUES(?,?,?,?,?,?,?,?,?)',
                      (jid,u['page_id'],u['ordinal'],'pending' if selected else u['status'],'prepare' if selected else u['stage'],None,u['notes'],u['result'],u['page_snapshot']))
            if selected:c.execute("INSERT INTO steps VALUES(?,?,?,'complete',?,NULL,0)",(jid,u['page_id'],'revision_seed',dumps(seeds[u['page_id']])))
        # These checkpoints do not depend on the user's annotation request.
        for step in c.execute("SELECT * FROM steps WHERE job_id=? AND status='complete'",(parent_id,)).fetchall():
            analysis=step['stage']=='original_image_plan' or step['stage'].startswith(('original_alignment:','original_align:'))
            if analysis or (step['page_id'] not in wanted and step['stage']!='revision_seed'):
                c.execute('INSERT INTO steps VALUES(?,?,?,?,?,?,?)',(jid,step['page_id'],step['stage'],step['status'],step['value'],step['error'],0))
        c.execute('INSERT INTO job_files SELECT ?,file_id,kind FROM job_files WHERE job_id=?',(jid,parent_id))
        return jid
