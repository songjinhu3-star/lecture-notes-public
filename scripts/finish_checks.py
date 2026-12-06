"""Local-only final integrity checks and browser fixture export."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.store import Store,ROOT,dumps
import pymupdf as fitz

s=Store()
report={'api_requests':s.all('SELECT provider,model,state,usage,error FROM calls'),'files':s.all('SELECT kind,name,status,error FROM files')}
(ROOT/'output'/'usage-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
with fitz.open(ROOT/'output'/'pdf'/'로컬-배치검증.pdf') as doc:
    print(dumps({'pages':len(doc),'long_note_tail':'마지막 확인 문장' in doc[3].get_text(),'api_calls':len(report['api_requests'])}))
