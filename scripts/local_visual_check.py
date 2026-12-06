"""Generate a clearly labelled layout fixture without calling any AI provider."""
import json
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pymupdf as fitz
from app.store import Store,dumps,digest,uid,ROOT
from app.documents import ingest,export_pdf,anchor_boxes
from app.pipeline import Pipeline


def main():
    s=Store(ROOT/'tmp'/'visual-check');cid=uid();s.execute('INSERT INTO courses VALUES(?,?,0,0)',(cid,'로컬 배치 검증 · AI 생성 결과 아님'))
    path=ROOT/'sample-data'/'검증용-알고리즘.pdf';fid=uid()
    s.execute("INSERT INTO files(id,course_id,kind,name,sha,path,status,created) VALUES(?,?,?,?,?,?,'pending',?)",(fid,cid,'material','로컬 배치 검증 · AI 미호출.pdf',digest(path.read_bytes()),str(path),time.time()));ingest(s,s.one('SELECT * FROM files WHERE id=?',(fid,)))
    ps=s.all('SELECT * FROM pages WHERE file_id=? ORDER BY number',(fid,));jid=Pipeline(s).create_job(cid,[p['id'] for p in ps])
    for p in ps:
        data=json.loads(p['data']);notes=[]
        if p['number']==0:
            for i,word in enumerate(['O(n)','break']):
                line=next(r for r in data['lines'] if word in r['text']);anchor={'region_id':line['id'],'quote':word,'occurrence':0}
                notes.append({'anchors':[anchor],'text':['찾는 값이 첫 번째 원소라면 한 번만 비교합니다. 최악의 경우와 최선의 경우를 구분합니다.','break는 값을 찾은 뒤 반복을 멈춥니다. 같은 값이 여러 번 있으면 첫 번째 위치만 출력합니다.'][i],'source':'lecture','evidence':['찾는 값이 첫 번째 원소라면 비교를 한 번만 하므로 최선은 O(1)입니다.','같은 값이 여러 번 있으면 이 코드는 첫 번째 위치만 찾습니다.'][i],'status':'verified','mark':['circle','underline'][i],'boxes':anchor_boxes(data,anchor)})
        if p['number']==2:
            notes=[{'anchors':[],'text':'정렬되지 않은 배열에서는 가운데 값만으로 답이 있는 구간을 안전하게 제거할 수 없습니다. (로컬 배치 검증용으로 직접 작성한 설명)','source':'ai','evidence':'','status':'verified','mark':'circle','boxes':[[.03,.11,.97,.92]]}]
        if p['number']==3:
            line=next(r for r in data['lines'] if '-1' in r['text']);anchor={'region_id':line['id'],'quote':'-1','occurrence':0}
            notes=[{'anchors':[anchor],'text':'긴 한글 메모의 마지막 문장까지 보존되는지 확인합니다. 한 페이지의 여백 높이를 늘려 원문과 메모가 겹치지 않도록 배치합니다. '*38+'마지막 확인 문장: 메모가 잘리지 않았습니다.','source':'ai','evidence':'','status':'verified','mark':'highlight','boxes':anchor_boxes(data,anchor)}]
        s.execute("UPDATE units SET status=?,notes=? WHERE job_id=? AND page_id=?",('complete' if notes else 'no_notes',dumps(notes),jid,p['id']))
    target=export_pdf(s,jid);output=ROOT/'output'/'pdf'/'로컬-배치검증.pdf';output.write_bytes(target.read_bytes())
    with fitz.open(output) as doc:
        for i in range(len(doc)):
            doc[i].get_pixmap(matrix=fitz.Matrix(1,1)).save(ROOT/'tmp'/f'qa-page-{i+1}.png')
        assert len(doc)==5 and '마지막 확인 문장' in doc[3].get_text()
        report={'page_count':len(doc),'dimensions':[[p.rect.width,p.rect.height] for p in doc],'font_embedded':any(f[1]=='ttf' for f in doc[0].get_fonts()),'long_note_tail_present':True}
    (ROOT/'output'/'local-pdf-check.json').write_text(dumps(report),encoding='utf-8')
    print(dumps(report))


if __name__=='__main__':main()
