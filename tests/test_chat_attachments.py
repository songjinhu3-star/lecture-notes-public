import io
import json
import fitz
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from test_improvements import owned
from app.main import create_app
from app.ai_chat import StudyChat
from app.store import uid

HEADERS={'X-Notes-Client':'local'}

def png():
    out=io.BytesIO();Image.new('RGB',(20,15),'red').save(out,format='PNG');return out.getvalue()

def upload(client,cid,name,data):
    return client.post(f'/api/courses/{cid}/ai-chat/attachments',files={'file':(name,data)},headers=HEADERS)

def test_paste_image_upload_submit_multimodal_and_followup(owned):
    s,c,_=owned;calls=[]
    with TestClient(create_app(s,False)) as client:
        a=upload(client,c,'screenshot.png',png());assert a.status_code==200;a=a.json()
        b=upload(client,c,'code.py',b'print(42)');assert b.status_code==200;b=b.json()
        chat=client.app.state.study_chat
        chat.runner=lambda *args:(calls.append(args) or ('첨부 사진과 코드를 확인했습니다.',{}))
        body={'question':'사진과 코드를 설명해 줘','request_id':'attachment-request','attachment_ids':[a['id'],b['id']]}
        mid=chat.submit(c,body)['id'];chat.tick()
        assert isinstance(calls[0][2],list) and calls[0][2][0].startswith(b'\x89PNG')
        assert 'print(42)' in calls[0][0] and 'screenshot.png' in calls[0][0]
        assert len(chat.messages(c)['messages'][0]['attachments'])==2 and not chat.messages(c)['pending_attachments']
        assert chat.submit(c,body)['id']==mid
        with pytest.raises(ValueError):chat.submit(c,{**body,'attachment_ids':[]})
        chat.submit(c,{'question':'그 사진 다시 설명','request_id':'attachment-followup'});chat.tick()
        assert calls[1][2][0].startswith(b'\x89PNG')
        url=f'/api/courses/{c}/ai-chat/attachments/'+a['id']
        assert client.get(url+'?preview=true').headers['content-type']=='image/png'
        assert client.get(url).content==png()
        assert client.post(url+'/remove',json={},headers=HEADERS).status_code==400

def test_course_scope_limits_removal_and_attachment_only_message(owned):
    s,c,_=owned;other=uid();s.execute('INSERT INTO courses VALUES(?,?,0,0)',(other,'other'))
    with TestClient(create_app(s,False)) as client:
        a=upload(client,c,'picture.png',png()).json();url=f'/api/courses/{other}/ai-chat/attachments/'+a['id']
        assert client.get(url).status_code==400
        assert client.post(url+'/remove',json={},headers=HEADERS).status_code==400
        chat=client.app.state.study_chat
        with pytest.raises(ValueError):chat.submit(other,{'question':'읽어줘','request_id':'cross-course','attachment_ids':[a['id']]})
        assert client.post(f'/api/courses/{c}/ai-chat/attachments/'+a['id']+'/remove',json={},headers=HEADERS).status_code==200
        assert not list((s.root/'chat-attachments').iterdir())
        a=upload(client,c,'picture.png',png()).json()
        for i in range(4):assert upload(client,c,str(i)+'.txt',b'hello').status_code==200
        assert upload(client,c,'extra.txt',b'hello').status_code==400
        m=chat.submit(c,{'question':'','request_id':'image-only-request','attachment_ids':[a['id']]})
        assert chat.messages(c)['messages'][0]['question']=='첨부한 자료를 읽고 설명해 줘.'
        assert len(chat.messages(c)['pending_attachments'])==4

def test_pdf_docx_and_bad_uploads_do_not_leave_files(owned,monkeypatch):
    s,c,_=owned
    with TestClient(create_app(s,False)) as client:
        with fitz.open() as pdf:
            pdf.new_page().insert_text((30,50),'PDF content')
            a=upload(client,c,'paper.pdf',pdf.tobytes()).json()
        assert a['image_count']==1
        from docx import Document
        d=Document();d.add_paragraph('Document content');out=io.BytesIO();d.save(out)
        b=upload(client,c,'notes.docx',out.getvalue()).json()
        assert b['image_count']==0
        with fitz.open() as pdf:
            for i in range(13):pdf.new_page()
            assert upload(client,c,'long.pdf',pdf.tobytes()).status_code==400
        for name,data in [('bad.png',b'not image'),('bad.exe',b'exe'),('empty.txt',b'')]:
            assert upload(client,c,name,data).status_code==400
        from app import chat_attachments
        monkeypatch.setattr(chat_attachments,'MAX_BYTES',10)
        assert upload(client,c,'big.txt',b'x'*11).status_code==400
        assert len(list((s.root/'chat-attachments').iterdir()))==2
        from app.chat_attachments import context
        chat=client.app.state.study_chat
        mid=chat.submit(c,{'question':'내용 읽어줘','request_id':'document-request','attachment_ids':[a['id'],b['id']]})['id']
        entries,images=context(s,mid,'content')
        assert len(images)==1 and 'PDF content' in entries[0]['text'] and 'Document content' in entries[1]['text']
