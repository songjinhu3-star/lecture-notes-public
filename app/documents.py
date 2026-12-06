import io
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape

import pymupdf as fitz
from docx import Document
from PIL import Image, ImageStat
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph

from .store import dumps, digest
from .blanks import with_blank_answers

EXTRACT_VERSION = "2026-09-22.1"


def office_pdf(source, target):
    """Convert with an installed document renderer; never rebuild slides from text."""
    source, target = Path(source).resolve(), Path(target).resolve()
    soffice = os.environ.get("SOFFICE_PATH") or shutil.which("soffice")
    if soffice:
        with tempfile.TemporaryDirectory(prefix="notes-office-") as profile:
            subprocess.run([soffice, "-env:UserInstallation="+Path(profile).as_uri(), "--headless", "--convert-to", "pdf", "--outdir", str(target.parent), str(source)], capture_output=True, timeout=150, check=True)
        produced = source.with_suffix(".pdf").name
        rendered = target.parent / produced
        if rendered != target:
            rendered.replace(target)
    elif os.name == "nt":
        # Paths are arguments, never interpolated into PowerShell source.
        script = Path(__file__).resolve().parents[1] / "scripts" / "convert-ppt.ps1"
        result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(source), str(target)], capture_output=True, timeout=150, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise ValueError("PPT 변환에 실패했습니다. PowerPoint 또는 LibreOffice가 필요합니다. 원본 앱에서 PDF로 저장해 올릴 수도 있습니다.")
    else:
        raise ValueError("PPT 변환에는 LibreOffice가 필요합니다. 설치 후 재시도하거나 PDF를 올리세요.")
    if not target.exists() or not target.stat().st_size:
        raise ValueError("PPT 변환 결과가 생성되지 않았습니다.")


def norm_rect(rect, page):
    r = fitz.Rect(rect) * page.rotation_matrix
    return [round(max(0, min(1, v)), 7) for v in (r.x0/page.rect.width, r.y0/page.rect.height, r.x1/page.rect.width, r.y1/page.rect.height)]


def extract_pdf(pdf_path, file_id, file_hash):
    pages = []
    with fitz.open(pdf_path) as doc:
        if doc.needs_pass:
            raise ValueError("암호가 걸린 PDF입니다. 암호를 해제한 복사본을 올리세요.")
        if len(doc) > 1500:
            raise ValueError("한 파일은 1,500페이지까지 지원합니다. 자료를 나눠 올리세요.")
        chapter = ""
        for p in doc:
            page_id = digest([file_id, p.number, EXTRACT_VERSION])[:32]
            lines, visuals, sentences = [], [], []
            raw = p.get_text("rawdict")
            for bno, block in enumerate(raw["blocks"]):
                if block["type"] != 0:
                    continue
                block_ids = []
                for lno, line in enumerate(block["lines"]):
                    chars = [ch for span in line["spans"] for ch in span["chars"]]
                    text = "".join(ch["c"] for ch in chars)
                    if not text.strip():
                        continue
                    rid = f"{page_id}:t:{bno}:{lno}"
                    lines.append({"id": rid, "kind": "text", "text": text, "bbox": norm_rect(line["bbox"], p), "chars": [{"c": ch["c"], "bbox": norm_rect(ch["bbox"], p)} for ch in chars]})
                    block_ids.append(rid)
                if block_ids:
                    sentences.append({"id": f"{page_id}:sentence:{bno}", "line_ids": block_ids})
            for ino, info in enumerate(p.get_image_info(hashes=True)):
                r = fitz.Rect(info["bbox"])
                if r.is_empty or not r.intersects(p.cropbox):
                    continue
                bbox = norm_rect(r, p)
                if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
                    continue
                visuals.append({"id": f"{page_id}:image:{ino}", "kind": "image", "bbox": bbox, "hash": info["digest"].hex(), "decision": "screen", "reason": "시각 자료의 학습 가치 선별 필요"})
            # Drawing clusters retain vector charts, tables, diagrams and small formulas.
            try:
                clusters = p.cluster_drawings()
            except (AttributeError, ValueError):
                clusters = [fitz.Rect(d["rect"]) for d in p.get_drawings()]
            for vno, rect in enumerate(clusters):
                if rect.width < .3 or rect.height < .3:
                    continue
                visuals.append({"id": f"{page_id}:vector:{vno}", "kind": "vector", "bbox": norm_rect(rect, p), "decision": "screen", "reason": "벡터 도형·표·그래프 후보"})
            text_length = sum(len(x["text"].strip()) for x in lines)
            if text_length < 25:
                # Whole-page context is necessary for scans; do not pretend empty text is empty content.
                visuals = [{"id": f"{page_id}:scan", "kind": "scan", "bbox": [0, 0, 1, 1], "decision": "detail", "reason": "텍스트가 거의 없는 페이지: 스캔·이미지 분석 필요"}]
            ordered = sorted(lines, key=lambda x: (x["bbox"][1], x["bbox"][0]))
            title = ordered[0]["text"] if ordered else f"이미지 페이지 {p.number+1}"
            headings = [x["text"] for x in ordered[:4] if re.search(r"(?:제?\s*\d+\s*(?:주차|장)|chapter\s*\d+|week\s*\d+)", x["text"], re.I)]
            if headings:
                chapter = re.split(r"[·|:]",headings[0],maxsplit=1)[0].strip()
            if not chapter:
                chapter = title
            data = {"version": EXTRACT_VERSION, "lines": lines, "sentences": sentences, "visuals": visuals, "text": "\n".join(x["text"] for x in ordered), "scan": text_length < 25, "rotation": p.rotation}
            pages.append({"id": page_id, "number": p.number, "width": p.rect.width, "height": p.rect.height, "title": title[:180], "chapter_auto": chapter[:180], "data": data})
    repeats = Counter(v.get("hash") for p in pages for v in p["data"]["visuals"] if v.get("hash"))
    for p in pages:
        for v in p["data"]["visuals"]:
            if repeats[v.get("hash")] >= 3:
                v["repeated"] = True
                v["reason"] = "여러 페이지에 반복됨. 작다는 이유만으로 생략하지 않고 선별 결과를 재사용"
    return pages


def script_chunks(path):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".txt":
        raw = path.read_bytes()
        for encoding in ("utf-8-sig", "utf-16", "cp949"):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeError:
                pass
        else:
            raise ValueError("스크립트 문자 인코딩을 읽을 수 없습니다. UTF-8 TXT로 저장하세요.")
        sources = [("텍스트", text)]
    elif suffix == ".docx":
        doc = Document(path)
        # Preserve paragraphs and tables in document order.
        from docx.text.paragraph import Paragraph as DocParagraph
        from docx.table import Table
        texts = []
        for child in doc.element.body:
            if child.tag.endswith("}p"):
                texts.append(DocParagraph(child, doc).text)
            elif child.tag.endswith("}tbl"):
                texts.extend("\t".join(c.text for c in row.cells) for row in Table(child, doc).rows)
        sources = [("문서", "\n".join(texts))]
    elif suffix == ".pdf":
        with fitz.open(path) as doc:
            sources = [(f"{p.number+1}쪽", p.get_text(sort=True)) for p in doc]
        if not any(len(t.strip()) > 10 for _, t in sources):
            raise ValueError("이미지형 스크립트 PDF입니다. 텍스트 인식(OCR) 후 업로드하세요. 근거 인용을 임의로 만들지 않습니다.")
    else:
        raise ValueError("스크립트는 TXT, PDF, DOCX를 지원합니다.")
    chunks = []
    for source, text in sources:
        # Non-overlapping pieces with exact offsets; dedup operates separately.
        for match in re.finditer(r"[^\n]+(?:\n(?!\s*\n)[^\n]+)*", text):
            paragraph = match.group()
            start = 0
            while start < len(paragraph):
                end = min(len(paragraph), start+1400)
                if end < len(paragraph):
                    boundary = max(paragraph.rfind(". ", start+400, end), paragraph.rfind("\n", start+400, end))
                    if boundary > start:
                        end = boundary+1
                piece = paragraph[start:end].strip()
                if piece:
                    chunks.append({"text": piece, "source": f"{source}, 문자 {match.start()+start}~{match.start()+end}"})
                start = end
    if not chunks:
        raise ValueError("스크립트에 읽을 수 있는 텍스트가 없습니다.")
    return chunks


def ingest(store, file):
    from .control import Cancelled, UNAVAILABLE
    with store.connect(True) as c:
        row=c.execute('SELECT status FROM files WHERE id=?',(file['id'],)).fetchone()
        if not row or row[0] in UNAVAILABLE:raise Cancelled('파일 삭제 요청')
        c.execute("UPDATE files SET status='processing',error=NULL WHERE id=?", (file['id'],))
    path = Path(file["path"])
    if file["kind"] == "script":
        chunks = script_chunks(path)
        with store.connect(True) as c:
            if c.execute('SELECT status FROM files WHERE id=?',(file['id'],)).fetchone()[0] in UNAVAILABLE:raise Cancelled('파일 삭제 요청')
            for order, chunk in enumerate(chunks):
                sha = digest(re.sub(r"\s+", " ", chunk["text"]).strip())
                sid=digest([file['course_id'],sha])[:32]
                c.execute("INSERT OR IGNORE INTO segments VALUES(?,?,?,?,?,?,?)", (sid, file["course_id"], file["id"], order, chunk["text"], sha, chunk["source"]))
                c.execute('INSERT OR REPLACE INTO segment_sources VALUES(?,?,?,?)',(sid,file['id'],order,chunk['source']))
            c.execute("UPDATE files SET status='ready',error=NULL WHERE id=?", (file["id"],))
        return
    if file["kind"] == "exam":
        from .exams import extract
        pages,pdf = extract(file)
    else:
        pdf = path if path.suffix.lower() == ".pdf" else path.with_suffix(".pdf")
        if path.suffix.lower() in (".ppt", ".pptx") and not pdf.exists():
            office_pdf(path, pdf)
        if path.suffix.lower() in ('.png','.jpg','.jpeg','.webp') and not pdf.exists():
            from PIL import Image,ImageOps
            with Image.open(path) as image:
                if image.width*image.height>40_000_000:raise ValueError('사진 해상도를 줄여 주세요.')
                page_image=ImageOps.exif_transpose(image).convert('RGB');page_image.thumbnail((3200,3200));page_image.save(pdf,'PDF',resolution=150)
        pages = extract_pdf(pdf, file["id"], file["sha"])
    with store.connect(True) as c:
        if c.execute('SELECT status FROM files WHERE id=?',(file['id'],)).fetchone()[0] in UNAVAILABLE:raise Cancelled('파일 삭제 요청')
        for p in pages:
            # Manual chapter and visual overrides survive extraction/reanalysis.
            c.execute("INSERT INTO pages(id,file_id,number,width,height,title,chapter_auto,data) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET width=excluded.width,height=excluded.height,title=excluded.title,chapter_auto=excluded.chapter_auto,data=excluded.data", (p["id"], file["id"], p["number"], p["width"], p["height"], p["title"], p["chapter_auto"], dumps(p["data"])))
        c.execute("UPDATE files SET status='ready',pdf=?,error=NULL WHERE id=?", (str(pdf) if pdf else None, file["id"]))


def crop_png(pdf_path, number, bbox=None, max_side=1800, context=True):
    with fitz.open(pdf_path) as doc:
        p = doc[number]
        b = bbox or [0, 0, 1, 1]
        pad = .045 if bbox and context else 0
        rect = fitz.Rect(max(0,b[0]-pad)*p.rect.width, max(0,b[1]-pad)*p.rect.height, min(1,b[2]+pad)*p.rect.width, min(1,b[3]+pad)*p.rect.height)
        # Display-space crop; get_pixmap uses page.rect including rotation.
        scale = min(3, max_side / max(rect.width, rect.height))
        return p.get_pixmap(matrix=fitz.Matrix(scale,scale), clip=rect, alpha=False).tobytes("png")


def blank_image(data):
    with Image.open(io.BytesIO(data)) as image:
        extrema = image.convert("RGB").getextrema()
        return all(hi-lo < 3 for lo,hi in extrema)


def anchor_boxes(page_data, anchor):
    from .visuals import valid_box
    regions = page_data["lines"] + page_data["visuals"] + page_data.get('elements',[])
    region = next((r for r in regions if r["id"] == anchor["region_id"]), None)
    if not region:
        raise ValueError("다른 페이지 또는 존재하지 않는 영역")
    if not valid_box(region['bbox']):raise ValueError('영역 좌표가 유효하지 않음')
    if region['kind']=='visual_element':
        if anchor['quote']!=region['label']:raise ValueError('시각 요소의 판독 문구 불일치')
        if region.get('confidence',0)<.8 or region.get('uncertain'):raise ValueError('시각 요소 위치가 불확실함')
        return [region['bbox']]
    if region["kind"] != "text":
        if anchor["quote"]:
            raise ValueError("시각 영역은 검증할 수 없는 원문 인용을 허용하지 않음")
        return [region["bbox"]]
    quote = anchor["quote"]
    if not quote or anchor["occurrence"] < 0:
        raise ValueError("정확한 인용문과 출현 순서가 필요함")
    starts = [m.start() for m in re.finditer(re.escape(quote), region["text"])]
    if anchor["occurrence"] >= len(starts):
        raise ValueError("인용문 또는 출현 순서 불일치")
    start = starts[anchor["occurrence"]]
    chars = region["chars"][start:start+len(quote)]
    boxes = [x["bbox"] for x in chars]
    return [[min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]]


def korean_font():
    candidates = [os.environ.get("KOREAN_FONT", ""), "C:/Windows/Fonts/malgun.ttf", "/usr/share/fonts/truetype/nanum/NanumGothic.ttf", "/usr/share/fonts/truetype/noto/NotoSansKR-Regular.ttf"]
    for path in candidates:
        if path and Path(path).exists():
            return path
    raise ValueError("한글 PDF 글꼴이 없습니다. KOREAN_FONT에 한글 TTF 경로를 설정하세요.")


def export_pdf(store, job_id):
    job = store.one("SELECT * FROM jobs WHERE id=?", (job_id,))
    if not job or job['status']=='deleted':
        raise ValueError("작업을 찾을 수 없습니다.")
    files = store.all("SELECT DISTINCT f.* FROM files f JOIN pages p ON p.file_id=f.id JOIN units u ON u.page_id=p.id WHERE u.job_id=? AND f.status='ready' ORDER BY f.created,f.id", (job_id,))
    font_name = "NotesKorean"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, korean_font()))
    style = ParagraphStyle("memo", fontName=font_name, fontSize=10, leading=16, wordWrap="CJK", textColor="#26332f", spaceAfter=8)
    target = store.root / "exports" / (job_id+".pdf")
    out = fitz.open()
    for file in files:
        with fitz.open(file["pdf"]) as source:
            for p in source:
                if p.rotation:
                    # Flatten page rotation into its content in memory only. The
                    # source file is untouched; show_pdf_page then uses display
                    # coordinates matching extraction and the browser preview.
                    p.remove_rotation()
                page = store.one("SELECT * FROM pages WHERE file_id=? AND number=?", (file["id"], p.number))
                unit = store.one("SELECT * FROM units WHERE job_id=? AND page_id=?", (job_id, page["id"]))
                notes = [n for n in json.loads(unit["notes"] or "[]") if not n.get('study_only')] if unit else []
                if unit and job['kind']=='notes' and unit['status'] in ('complete','needs_review','no_notes'):
                    notes=with_blank_answers(store,page['id'],notes)
                # Failed semantic/local checks remain visible only as explicitly unverified notes.
                paras = []
                for i,n in enumerate(notes):
                    source_label = ("강의 설명" if n.get("status")=="verified" else "강의 연결 미확정 후보") if n["source"] == "lecture" else "AI 보충"
                    if n['source']=='document':source_label='빈칸 답 · 원본 자료'
                    flag = " · 검토 필요" if n.get("status") != "verified" else ""
                    if n.get('source_deleted'):flag += ' · 근거 원본 삭제됨 (과거 기록)'
                    body = f"{i+1}. {source_label}{flag}<br/>" + escape(n["text"]).replace("\n", "<br/>")
                    if n.get("evidence"):
                        body += "<br/><font size='8' color='#607169'>근거: " + escape(n["evidence"]) + "</font>"
                    para = Paragraph(body, style)
                    _, h = para.wrap(250, 100000)
                    paras.append((n,para,h))
                memo_height = sum(h+26 for _,_,h in paras)
                width, height = p.rect.width+310, max(p.rect.height+78, memo_height+105)
                dest = out.new_page(width=width, height=height)
                origin = fitz.Rect(16, 46, p.rect.width+16, p.rect.height+46)
                dest.show_pdf_page(origin, source, p.number)
                layer = io.BytesIO()
                c = canvas.Canvas(layer, pagesize=(width,height))
                c.setFont(font_name, 10)
                c.setFillColorRGB(.2,.3,.26)
                c.drawString(16,height-25,f"{file['name']} · {p.number+1}쪽")
                label = "필기 없음" if not notes else "원본 위 필기"
                if not unit:
                    label = "선택 범위 밖 · 원본 보존"
                elif unit["status"] in ("failed", "pending", "running", "cancelled"):
                    label = "미완료 · " + (unit["error"] or unit["stage"])
                c.drawString(p.rect.width+35,height-25,label[:50])
                y = height-54
                labels = []
                drawn_visuals = set()
                for i,(note,para,h) in enumerate(paras):
                    color = (.20,.43,.77) if note["source"] == "ai" else (.76,.43,.10)
                    c.setStrokeColorRGB(*color)
                    c.setFillColorRGB(*color)
                    c.setLineWidth(1.3)
                    c.line(p.rect.width+31, y+4, p.rect.width+31, y-h-7)
                    para.drawOn(c,p.rect.width+41,y-h)
                    for box in note.get("boxes", []):
                        x0,y0,x1,y1 = [16+box[0]*p.rect.width, height-46-box[1]*p.rect.height, 16+box[2]*p.rect.width, height-46-box[3]*p.rect.height]
                        if (box[2]-box[0])*(box[3]-box[1])>.08:
                            # A scan/large visual is a region anchor, not a text
                            # highlight. One outline preserves legibility.
                            visual_key = (tuple(box), note["source"])
                            if visual_key not in drawn_visuals:
                                c.roundRect(x0-2,y1-2,x1-x0+4,y0-y1+4,4,stroke=1,fill=0)
                                drawn_visuals.add(visual_key)
                        elif note["mark"] == "circle":
                            c.ellipse(x0-2,y1-2,x1+2,y0+2,stroke=1,fill=0)
                        elif note["mark"] == "highlight":
                            c.saveState()
                            c.setFillAlpha(.17)
                            c.rect(x0,y1,x1-x0,y0-y1,stroke=0,fill=1)
                            c.restoreState()
                        else:
                            c.line(x0,y1-1,x1,y1-1)
                    if note.get("boxes"):
                        b = note["boxes"][-1]
                        labels.append((b,i+1,color))
                    y -= h+26
                # Keep each number beside its anchor, separating shared anchors.
                occupied=[]
                for b,number,color in labels:
                    label_x=max(22,min(p.rect.width+10,16+b[2]*p.rect.width+8))
                    label_y=max(height-46-p.rect.height+6,min(height-52,height-46-b[1]*p.rect.height+2))
                    start_y=label_y
                    for k in range(6):
                        if not any(abs(x-label_x)<16 and abs(y-label_y)<16 for x,y in occupied):break
                        label_y=max(height-46-p.rect.height+6,min(height-52,start_y+(-1 if k%2==0 else 1)*17*(k//2+1)))
                    occupied.append((label_x,label_y))
                    c.setFillColorRGB(*color)
                    c.circle(label_x,label_y,6,stroke=0,fill=1)
                    c.setFillColorRGB(1,1,1)
                    c.setFont(font_name,8)
                    c.drawCentredString(label_x,label_y-2.7,str(number))
                c.setFont(font_name,8)
                c.setFillColorRGB(.4,.45,.42)
                c.drawString(16,18,"원본 페이지 순서·검색 가능한 텍스트 보존 / 검토 필요 필기는 확정된 강의 설명이 아닙니다.")
                c.save()
                with fitz.open(stream=layer.getvalue(),filetype="pdf") as overlay:
                    dest.show_pdf_page(dest.rect,overlay,0)
    if not len(out):
        raise ValueError("내보낼 원본이 없습니다.")
    temporary = target.with_suffix(".tmp.pdf")
    out.save(temporary,garbage=4,deflate=True)
    out.close()
    temporary.replace(target)
    return target
