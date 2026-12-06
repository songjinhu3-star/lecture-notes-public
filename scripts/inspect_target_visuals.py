import json,sqlite3
from pathlib import Path
import pymupdf as fitz
root=Path(__file__).resolve().parents[1];out=root/'output/improvement'
r=json.loads((out/'baseline.json').read_text(encoding='utf-8'));target=r['targets'][0];p=target['page']
with fitz.open(p['pdf']) as doc:
    page=doc[p['number']];page.get_pixmap(matrix=fitz.Matrix(1.5,1.5)).save(out/'page13-original.png')
    for i,im in enumerate(page.get_image_info(hashes=True,xrefs=True)):
        if im.get('xref'):
            native=doc.extract_image(im['xref']);(out/f"page13-asset-{i}.{native['ext']}").write_bytes(native['image'])
    print(json.dumps({'pdf':p['pdf'],'lines':p['data']['lines'],'images':[{k:str(v) for k,v in im.items() if k in ('xref','width','height','bbox','digest')} for im in page.get_image_info(hashes=True,xrefs=True)]},ensure_ascii=False))
print(json.dumps({'old_notes':[u['notes'] for u in target['units']],'old_visuals':[json.loads(s['value']) for s in target['steps'] if s['stage']=='visuals' and s['value']]},ensure_ascii=False))
db=sqlite3.connect(root/'data/notes.sqlite3');db.row_factory=sqlite3.Row
large=[dict(x) for x in db.execute("SELECT page_id,stage,model,usage FROM calls WHERE usage IS NOT NULL ORDER BY json_extract(usage,'$.reasoning') DESC LIMIT 5")]
print(json.dumps({'highest_reasoning':large},ensure_ascii=False))
