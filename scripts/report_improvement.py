"""Local-only preservation audit, measured comparison, and representative PDF."""
import json,sqlite3
from pathlib import Path
import fitz
from app.store import Store
from app.documents import export_pdf

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'output/improvement';PDF=ROOT/'output/pdf';PDF.mkdir(exist_ok=True)
baseline=json.loads((OUT/'baseline.json').read_text(encoding='utf-8'))
prior=sqlite3.connect('file:'+Path(baseline['backup'],'notes.sqlite3').as_posix()+'?mode=ro',uri=True);prior.row_factory=sqlite3.Row
s=Store()
tags=['page13-accepted','text17','code44-final','math58-accepted']
reports=[json.loads((OUT/(tag+'.json')).read_text(encoding='utf-8')) for tag in tags]

def stats(calls):
    usages=[json.loads(c['usage']) for c in calls if c.get('usage')]
    return {'calls':len(calls),**{k:sum(u.get(k) or 0 for u in usages) for k in ('input','output','reasoning','cached')},'missing':sum(c.get('usage') is None for c in calls)}

comparison=[];combined=fitz.open();exports=[]
for tag,r in zip(tags,reports):
    pid=r['page']['id'];jid=r['after']['job']['id']
    old=[dict(c) for c in prior.execute('SELECT * FROM calls WHERE page_id=?',(pid,))]
    current=s.all('SELECT * FROM calls WHERE job_id=?',(jid,))
    hits=s.all('SELECT * FROM cache_hits WHERE job_id=?',(jid,))
    used=[]
    for hit in hits:
        receipt=s.one("SELECT * FROM calls WHERE cache_key=? AND state='settled' ORDER BY created LIMIT 1",(hit['key'],))
        if receipt:used.append(receipt)
    row={'tag':tag,'page':r['page'],'before':stats(old),'after':stats(current),'cache_hits':len(hits),'reused_receipts':stats(used),'notes':r['after']['units'][0]['notes']}
    comparison.append(row)
    out=export_pdf(s,jid)
    with fitz.open(out) as doc:
        source=s.one('SELECT f.pdf FROM files f JOIN pages p ON p.file_id=f.id WHERE p.id=?',(pid,))
        with fitz.open(source['pdf']) as original:
            assert len(doc)==len(original)==68
            for number in range(len(original)):
                text=''.join(original[number].get_text().split())
                assert not text or text in ''.join(doc[number].get_text().split()),(tag,number,'original text missing')
        page_number=r['page']['number']-1;combined.insert_pdf(doc,from_page=page_number,to_page=page_number)
    exports.append({'job_id':jid,'path':str(out),'pages':68})
combined.save(PDF/'강의여백-개선검증-대표4쪽.pdf',garbage=4,deflate=True);combined.close()

preserved={}
for table,key in [('files','id'),('pages','id'),('calls','id')]:
    old_rows=[dict(r) for r in prior.execute('SELECT * FROM '+table)]
    now={r[key]:r for r in s.all('SELECT * FROM '+table)}
    assert all(r[key] in now for r in old_rows),(table,'record missing')
    preserved[table]=len(old_rows)
    if table=='files':
        import hashlib
        assert all(Path(r['path']).exists() and hashlib.sha256(Path(r['path']).read_bytes()).hexdigest()==r['sha'] for r in old_rows if r['path'])
    if table=='calls':
        assert all(r['estimated']==now[r['id']]['estimated'] and r['reserved']==now[r['id']]['reserved'] and r['usage']==now[r['id']]['usage'] for r in old_rows),'old usage changed'
saved=[dict(r) for r in prior.execute('SELECT * FROM units WHERE notes IS NOT NULL')]
for u in saved:
    new=s.one('SELECT notes FROM units WHERE job_id=? AND page_id=?',(u['job_id'],u['page_id']))
    assert new and new['notes']==u['notes'],'existing notes changed'
preserved['units_with_notes']=len(saved)
summary={'comparison':comparison,'preserved':preserved,'exports':exports,'all_validation_calls':s.all('SELECT id,stage,usage,state FROM calls WHERE created>? ORDER BY created',(prior.execute('SELECT MAX(created) FROM calls').fetchone()[0],))}
(OUT/'comparison.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'comparison':[{k:v for k,v in row.items() if k!='notes'} for row in comparison],'preserved':preserved},ensure_ascii=False,indent=2))
