from pathlib import Path
import io
import pytest
from fastapi.testclient import TestClient
from docx import Document
from test_improvements import owned
from app.main import create_app


def upload(client,cid,name,data,kind='script'):
    r=client.post(f'/api/courses/{cid}/upload/{kind}',files={'file':(name,data)},headers={'X-Notes-Client':'local'})
    assert r.status_code==200,r.text
    return r.json()['id']


def test_pdf_view_range_download_and_missing(owned):
    s,c,ps=owned;f=s.one("SELECT * FROM files WHERE kind='material' LIMIT 1")
    with TestClient(create_app(s,False)) as client:
        url='/api/files/'+f['id']+'/open'
        r=client.get(url);assert r.status_code==200 and r.content==Path(f['path']).read_bytes()
        assert r.headers['content-type']=='application/pdf' and r.headers['content-disposition'].startswith('inline;')
        r=client.get(url,headers={'Range':'bytes=0-9'});assert r.status_code==206 and len(r.content)==10
        r=client.get(url+'?download=true');assert r.headers['content-disposition'].startswith('attachment;')
        assert client.get('/api/files/missing/open').status_code==404
        s.execute("UPDATE files SET status='delete_requested' WHERE id=?",(f['id'],))
        assert client.get(url).status_code==404


@pytest.mark.parametrize('encoding',['utf-8-sig','utf-16','cp949'])
def test_text_preview_preserves_korean_and_original_bytes(owned,encoding):
    s,c,_=owned;text='안녕하세요\n    print(1)\n<script>alert(1)</script>';data=text.encode(encoding)
    with TestClient(create_app(s,False)) as client:
        fid=upload(client,c,'한글.txt',data);url='/api/files/'+fid+'/open'
        r=client.get(url);assert r.text==text and r.headers['content-type'].startswith('text/plain')
        assert r.headers['x-content-type-options']=='nosniff'
        assert client.get(url+'?download=true').content==data


def test_word_preview_and_ppt_pdf_keep_originals(owned):
    s,c,ps=owned;doc=Document();doc.add_paragraph('강의 내용');doc.add_table(rows=1,cols=1).cell(0,0).text='표 내용'
    data=io.BytesIO();doc.save(data)
    with TestClient(create_app(s,False)) as client:
        fid=upload(client,c,'강의.docx',data.getvalue());url='/api/files/'+fid+'/open'
        r=client.get(url);assert '강의 내용' in r.text and '표 내용' in r.text
        assert client.get(url+'?download=true').content==data.getvalue()
        fid=upload(client,c,'슬라이드.pptx',b'original office file','material')
        pdf=s.one("SELECT pdf FROM files WHERE kind='material' AND status='ready' LIMIT 1")['pdf']
        s.execute("UPDATE files SET pdf=?,status='ready' WHERE id=?",(pdf,fid))
        assert client.get('/api/files/'+fid+'/open').content==Path(pdf).read_bytes()
        assert client.get('/api/files/'+fid+'/open?download=true').content==b'original office file'


def test_paths_and_deleted_course_are_not_exposed(owned,tmp_path):
    s,c,_=owned;f=s.one("SELECT * FROM files WHERE kind='material' LIMIT 1")
    secret=tmp_path/'outside.pdf';secret.write_bytes(b'private')
    with TestClient(create_app(s,False)) as client:
        s.execute('UPDATE files SET path=? WHERE id=?',(str(secret),f['id']))
        assert client.get('/api/files/'+f['id']+'/open').status_code==404
        s.execute('UPDATE files SET path=? WHERE id=?',(f['path'],f['id']))
        s.execute('UPDATE courses SET deleted=1 WHERE id=?',(c,))
        assert client.get('/api/files/'+f['id']+'/open').status_code==404
