"""Read-only API checks after server restart and local PDF validation (no AI)."""
import json
from pathlib import Path
import httpx
import pymupdf as fitz

ROOT=Path(__file__).resolve().parents[1]
live=json.loads((ROOT/'output/live-check.json').read_text(encoding='utf-8'))
job_id=live['job']['id']
with httpx.Client(base_url='http://127.0.0.1:8765',timeout=90) as client:
    assert client.get('/api/health').status_code==200
    before=client.get('/api/usage').json()
    saved=client.get('/api/jobs/'+job_id).json()
    assert saved['job']['status']=='complete'
    assert [len(u['notes']) for u in saved['units']]==[2,2,2,4,0]
    r=client.get('/api/jobs/'+job_id+'/pdf');r.raise_for_status()
    pdf=ROOT/'output/pdf/검증용-원본위필기.pdf';pdf.write_bytes(r.content)
    after=client.get('/api/usage').json()
    assert before['request_count']==after['request_count']
    (ROOT/'output/usage-report.json').write_text(json.dumps(after,ensure_ascii=False,indent=2),encoding='utf-8')
with fitz.open(pdf) as doc:
    assert len(doc)==5
    assert 'print("found", i)' in doc[0].get_text()
    assert '오늘의 강의 끝' in doc[4].get_text()
    assert all('강의 설명' in doc[i].get_text() for i in range(4))
    for page in doc:
        for word in page.get_text('words'):
            assert word[0]>=0 and word[1]>=0 and word[2]<=page.rect.width+.1 and word[3]<=page.rect.height+.1
    fonts=[font for p in doc for font in p.get_fonts()]
    assert any('Malgun' in f[3] and len(doc.extract_font(f[0])[3])>0 for f in fonts)
    report={'pages':len(doc),'dimensions':[[p.rect.width,p.rect.height] for p in doc],'korean_font_embedded':True,'searchable_original':True,'no_word_clipping':True,'restart_preserved_completed_job':True,'pdf_no_new_calls':True,'request_count':after['request_count']}
    (ROOT/'output/pdf-integrity.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
(ROOT/'tmp/pdfs').mkdir(parents=True,exist_ok=True)
print(json.dumps(report,ensure_ascii=True))
