"""Capture the existing application evidence without modifying user records."""
import json,sqlite3,zipfile
from datetime import datetime
from pathlib import Path

root=Path(__file__).resolve().parents[1]
out=root/'output/improvement';out.mkdir(parents=True,exist_ok=True)
db=sqlite3.connect(root/'data/notes.sqlite3');db.row_factory=sqlite3.Row
def rows(sql,args=()):return [dict(r) for r in db.execute(sql,args)]
stamp=datetime.now().strftime('%Y%m%d-%H%M%S')
backup=root/'backups'/stamp;backup.mkdir(parents=True,exist_ok=True)
with sqlite3.connect(backup/'notes.sqlite3') as target:db.backup(target)
with zipfile.ZipFile(backup/'code.zip','w',zipfile.ZIP_DEFLATED) as z:
    for folder in ('app','static','scripts','tests'):
        for p in (root/folder).rglob('*'):
            if p.is_file() and '__pycache__' not in p.parts:z.write(p,p.relative_to(root))
    for name in ('README.md','VALIDATION.md','requirements.txt','requirements.lock.txt','run.py','start.ps1','stop.ps1'):
        if (root/name).exists():z.write(root/name,name)
files=rows('SELECT f.id,f.course_id,f.kind,f.name,f.status,COUNT(p.id) pages FROM files f LEFT JOIN pages p ON p.file_id=f.id GROUP BY f.id ORDER BY f.created')
pages=rows("SELECT p.*,f.name,f.pdf FROM pages p JOIN files f ON f.id=p.file_id WHERE f.name LIKE '%파이썬%' AND p.number=12")
report={'backup':str(backup),'settings':json.loads(rows('SELECT value FROM settings')[0]['value']),'files':files,'jobs':rows('SELECT id,course_id,kind,status,created,error FROM jobs'),'totals':rows("SELECT COUNT(*) calls FROM calls")[0],'targets':[]}
for p in pages:
    p['data']=json.loads(p['data'])
    units=rows('SELECT u.*,j.instruction,j.status job_status FROM units u JOIN jobs j ON j.id=u.job_id WHERE u.page_id=? ORDER BY j.created',(p['id'],))
    for u in units:u['notes']=json.loads(u['notes'] or '[]')
    calls=rows('SELECT * FROM calls WHERE page_id=? ORDER BY created',(p['id'],))
    steps=rows('SELECT * FROM steps WHERE page_id=?',(p['id'],))
    report['targets'].append({'page':p,'units':units,'calls':calls,'steps':steps})
(out/'baseline.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'backup':str(backup),'files':files,'jobs':report['jobs'],'totals':report['totals'],'targets':[{'page':p['page']['id'],'title':p['page']['title'],'lines':len(p['page']['data']['lines']),'visuals':p['page']['data']['visuals'],'calls':[{'stage':c['stage'],'model':c['model'],'usage':c['usage']} for c in p['calls']]} for p in report['targets']]},ensure_ascii=True))
