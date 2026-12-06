"""Pause scheduling for an upgrade; let the current page retain its receipts."""
import json,sqlite3,time
from pathlib import Path
root=Path(__file__).resolve().parents[1]
db=sqlite3.connect(root/'data/notes.sqlite3',timeout=30);db.row_factory=sqlite3.Row
with db:
    jobs=[dict(r) for r in db.execute("SELECT id,status FROM jobs WHERE status IN ('queued','running')")]
    db.execute("UPDATE jobs SET status='paused',error='앱 개선을 위해 일시 정지했습니다. 완료 결과는 보존됩니다. 재개 버튼으로 이어갈 수 있습니다.' WHERE status IN ('queued','running')")
(root/'output/improvement/paused-jobs.json').write_text(json.dumps(jobs,indent=2),encoding='utf-8')
print(json.dumps({'paused':jobs,'in_flight':[dict(r) for r in db.execute("SELECT id,job_id,stage FROM calls WHERE state='reserved'")]},ensure_ascii=True))
