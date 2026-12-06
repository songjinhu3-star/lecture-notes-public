"""Recover parenthesized answers covered by opaque white PDF rectangles.

Original documents and saved AI results stay untouched. These deterministic
notes are composed into existing and future result views, exports and summaries.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

import pymupdf as fitz

PARENS = re.compile(r'\(([^()\n]{1,100})\)|（([^（）\n]{1,100})）')


def detect_hidden_answers(page):
    masks=[]
    for drawing in page.get_drawings():
        color=drawing.get('fill')
        if not color or min(color)<.98 or drawing.get('fill_opacity',0)<.98:
            continue
        items=drawing.get('items',[])
        # A rectangular answer cover, not a background or arbitrary white shape.
        if len(items)!=1 or items[0][0]!='re':continue
        rect=fitz.Rect(items[0][1])
        if not 0<rect.get_area()<page.rect.get_area()*.15:continue
        masks.append((rect,drawing['seqno']))
    if not masks:return []
    traces=page.get_texttrace()

    def covered(char):
        rect=fitz.Rect(char['bbox'])
        center=(rect.tl+rect.br)/2
        text_orders=[t['seqno'] for t in traces if fitz.Rect(t['bbox']).contains(center)]
        if not text_orders:return False
        return any(order>max(text_orders) and mask.contains(center)
                   and (rect & mask).get_area()>=rect.get_area()*.55 for mask,order in masks)

    answers=[]
    for block in page.get_text('rawdict')['blocks']:
        for line in block.get('lines',[]):
            chars=[ch for span in line['spans'] for ch in span['chars']]
            text=''.join(ch['c'] for ch in chars)
            for match in PARENS.finditer(text):
                group=1 if match.group(1) is not None else 2
                inner=[ch for ch in chars[match.start(group):match.end(group)] if ch['c'].strip()]
                if not inner or not all(covered(ch) for ch in inner):continue
                # Both parentheses must remain visible, otherwise this may be
                # an unrelated text box covered as a whole.
                if covered(chars[match.start()]) or covered(chars[match.end()-1]):continue
                answers.append({'answer':match.group(group).strip(),'sentence':text.strip(),
                                'context':text[:match.start(group)]+'___'+text[match.end(group):]})
    return answers


@lru_cache(maxsize=512)
def _answers(path,mtime,size,number):
    with fitz.open(path) as pdf:
        return detect_hidden_answers(pdf[number])


def with_blank_answers(store,page_id,notes):
    with store.asset_lock:
        return _with_blank_answers(store,page_id,notes)


def _with_blank_answers(store,page_id,notes):
    page=store.one("SELECT p.number,p.data,f.id file_id,f.name,f.pdf FROM pages p JOIN files f ON f.id=p.file_id WHERE p.id=? AND f.status='ready'",(page_id,))
    if not page or not PARENS.search(json.loads(page['data']).get('text','')):return notes
    path=Path(page['pdf']);stat=path.stat()
    answers=_answers(str(path),stat.st_mtime_ns,stat.st_size,page['number'])
    combined=list(notes)
    existing={n.get('blank_key') for n in notes}
    for index,answer in enumerate(answers):
        key=f'{page_id}:hidden-blank:{index}'
        if key in existing:continue
        combined.append({'blank_key':key,'source':'document','status':'verified',
            'text':f"빈칸 답: {answer['answer']}\n문장: {answer['context'].strip()}",
            'evidence':answer['sentence'],'source_file_id':page['file_id'],
            'source_file_name':page['name'],'source_location':f"PDF {page['number']+1}쪽 · 가림 도형 아래 원본 텍스트",
            'segment_id':'','anchors':[],'boxes':[],'mark':'underline','issues':[],'concerns':[],
            'review':{'mode':'local','reason':'원본 PDF에서 괄호 안 글자를 덮은 불투명 흰색 사각형과 그 아래 텍스트를 확인했습니다. 스크립트 추정이 아닙니다.','position_correct':True}})
    return combined
