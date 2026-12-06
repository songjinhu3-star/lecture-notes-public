"""Authenticated viewing and original downloads for uploaded study files."""
from pathlib import Path
from fastapi import HTTPException
from fastapi.responses import FileResponse, Response
from .control import UNAVAILABLE

TYPES={'.pdf':'application/pdf','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg',
       '.txt':'text/plain','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
       '.ppt':'application/vnd.ms-powerpoint','.pptx':'application/vnd.openxmlformats-officedocument.presentationml.presentation'}


def uploaded_response(store,file_id,download=False):
    with store.asset_lock:
        file=store.one('SELECT f.* FROM files f JOIN courses c ON c.id=f.course_id WHERE f.id=? AND c.deleted=0',(file_id,))
        if not file or file['status'] in (*UNAVAILABLE,'storing'):
            raise HTTPException(404,'열 수 있는 파일을 찾을 수 없습니다.')
        path=Path(file['path']).resolve();name=file['name'];suffix=path.suffix.lower()
        folder=(store.root/'files').resolve()
        if not path.is_relative_to(folder) or not path.is_file() or suffix not in TYPES:
            raise HTTPException(404,'원본 파일을 찾을 수 없습니다.')
        if not download and suffix in ('.ppt','.pptx') and file['pdf']:
            preview=Path(file['pdf']).resolve()
            if preview.is_relative_to(folder) and preview.suffix.lower()=='.pdf' and preview.is_file():
                path=preview;suffix='.pdf';name=Path(name).stem+'.pdf'
        if not download and suffix=='.txt':
            raw=path.read_bytes()
            encodings=('utf-16',) if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else ('utf-8-sig','cp949')
            for encoding in encodings:
                try:return Response(raw.decode(encoding),media_type='text/plain')
                except UnicodeError:pass
            # Unrecognized encodings can still be retrieved unchanged.
        if not download and suffix=='.docx':
            from docx import Document
            from docx.text.paragraph import Paragraph
            from docx.table import Table
            try:
                doc=Document(path);lines=[]
                for child in doc.element.body:
                    if child.tag.endswith('}p'):lines.append(Paragraph(child,doc).text)
                    elif child.tag.endswith('}tbl'):
                        lines.extend('\t'.join(cell.text for cell in row.cells) for row in Table(child,doc).rows)
                return Response('문서 텍스트 미리보기 · 원래 서식과 이미지는 원본 다운로드로 확인하세요.\n\n'+'\n'.join(lines),media_type='text/plain')
            except Exception:
                # Damaged/unsupported Office files remain available as originals.
                pass
        inline=not download and suffix in ('.pdf','.png','.jpg','.jpeg')
        return FileResponse(path,media_type=TYPES[suffix],filename=name,
                            content_disposition_type='inline' if inline else 'attachment')
