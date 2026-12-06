import json
import time
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

from app.store import Store, dumps, uid, digest
from app.documents import extract_pdf, anchor_boxes, ingest, export_pdf, script_chunks
from app.providers import Blocked, ProviderFailure
from app.pipeline import Pipeline, validate_notes, candidates_for
from scripts.make_samples import make


@pytest.fixture(scope='session')
def sample(tmp_path_factory):
    d=tmp_path_factory.mktemp('fixtures');make(d);return d


@pytest.fixture
def prepared(tmp_path,sample):
    s=Store(tmp_path/'db');cid=uid();s.execute('INSERT INTO courses VALUES(?,?,0,0)',(cid,'테스트'))
    for kind,name in [('material','검증용-알고리즘.pdf'),('script','수요일_수업기록.txt')]:
        path=sample/name;fid=uid();s.execute("INSERT INTO files(id,course_id,kind,name,sha,path,status,created) VALUES(?,?,?,?,?,?,'pending',?)",(fid,cid,kind,name,digest(path.read_bytes()),str(path),time.time()))
        ingest(s,s.one('SELECT * FROM files WHERE id=?',(fid,)))
    return s,cid,s.all('SELECT * FROM pages ORDER BY number')


def job_for(s,cid,ps):
    p=Pipeline(s);jid=p.create_job(cid,[x['id'] for x in ps]);return s.one('SELECT * FROM jobs WHERE id=?',(jid,))


def test_exact_quote_occurrence_and_wrapped_lines(prepared):
    s,c,ps=prepared;data=json.loads(ps[3]['data']);repeated=[r for r in data['lines'] if r['text']=='조건 확인 → 구간 축소'];assert len(repeated)==2
    boxes=[anchor_boxes(data,{'region_id':r['id'],'quote':r['text'],'occurrence':0})[0] for r in repeated]
    assert boxes[0][1]!=boxes[1][1]
    assert len(data['sentences'])>0
    code=next(r for r in data['lines'] if 'a[i]' in r['text'])
    assert anchor_boxes(data,{'region_id':code['id'],'quote':'a[i] != target','occurrence':0})
    with pytest.raises(ValueError):anchor_boxes(data,{'region_id':code['id'],'quote':'a[i] == target','occurrence':0})
    with pytest.raises(ValueError):anchor_boxes(data,{'region_id':'foreign-page','quote':'','occurrence':0})


def test_scan_vectors_and_manual_preservation(prepared):
    s,c,ps=prepared
    assert json.loads(ps[2]['data'])['scan']
    assert any(v['kind']=='vector' for v in json.loads(ps[1]['data'])['visuals'])
    s.execute("UPDATE pages SET chapter_manual='내 분류',visual_mode='exclude' WHERE id=?",(ps[0]['id'],))
    ingest(s,s.one('SELECT * FROM files WHERE id=?',(ps[0]['file_id'],)))
    p=s.one('SELECT * FROM pages WHERE id=?',(ps[0]['id'],));assert p['chapter_manual']=='내 분류' and p['visual_mode']=='exclude'


def test_script_duplicate_and_cross_filename(prepared,sample):
    s,c,ps=prepared;before=len(s.all('SELECT * FROM segments'));fid=uid();path=sample/'이름이다른_중복스크립트.docx'
    s.execute("INSERT INTO files(id,course_id,kind,name,sha,path,status,created) VALUES(?,?,?,?,?,?,'pending',?)",(fid,c,'script',path.name,digest(path.read_bytes()),str(path),time.time()))
    ingest(s,s.one('SELECT * FROM files WHERE id=?',(fid,)))
    assert len(s.all('SELECT * FROM segments'))==before
    candidates=candidates_for('이진 탐색 정렬 후보 구간',s.all('SELECT * FROM segments'))
    assert '이진 탐색' in candidates[0]['text']


def valid_note(page,segment):
    line=json.loads(page['data'])['lines'][1]
    return {'anchors':[{'region_id':line['id'],'quote':line['text'],'occurrence':0}], 'text':'첫 원소에서 찾으면 한 번의 비교로 종료된다.','source':'lecture','segment_id':segment['id'],'evidence':'찾는 값이 첫 번째 원소라면 비교를 한 번만 하므로 최선은 O(1)입니다.','mark':'underline','concerns':[]}


def test_local_grounding_rejects_wrong_source_and_repetition(prepared):
    s,c,ps=prepared;seg=s.one('SELECT * FROM segments ORDER BY ordinal');n=valid_note(ps[0],seg);data=json.loads(ps[0]['data'])
    assert validate_notes(data,[n],[seg])[0]['status']=='draft'
    n['evidence']='교수님이 하지 않은 발언';assert validate_notes(data,[n],[seg])[0]['status']=='rejected'
    n=valid_note(ps[0],seg);n['text']=n['anchors'][0]['quote'];assert validate_notes(data,[n],[seg])[0]['status']=='rejected'


def test_review_only_resume_and_job_dedup(prepared):
    s,c,ps=prepared;seg=s.one('SELECT * FROM segments ORDER BY ordinal');j=job_for(s,c,ps[:1]);calls=[]
    cfg=json.loads(j['config']);cfg['pipeline_version']='2026-09-23.precise-review.5';s.execute('UPDATE jobs SET config=? WHERE id=?',(dumps(cfg),j['id']))
    class Fake:
        def call(self,job,pid,stage,schema,payload,*a,**kw):
            calls.append(stage)
            if schema=='align':return {'matches':[{'segment_id':seg['id'],'confidence':.99,'reason':'same content'}]}
            if schema=='generate':return {'notes':[valid_note(ps[0],seg)]}
            if schema=='review':
                if calls.count('review')==1:raise ProviderFailure('simulated API failure')
                return {'reviews':[{'index':0,'supported':True,'relevant':True,'useful':True,'position_correct':True,'correction':'','reason':'supported'}]}
            raise AssertionError(stage)
    p=Pipeline(s,Fake());p.tick();u=s.one('SELECT * FROM units');assert u['status']=='failed' and u['notes'] and u['stage']=='review'
    s.recover();s.execute("UPDATE jobs SET status='queued'");s.execute("UPDATE units SET status='pending'");p.tick()
    assert s.one('SELECT status FROM units')['status']=='complete';assert calls.count('generate')==1 and calls.count('review')==2
    assert p.create_job(c,[ps[0]['id']])==j['id']


def test_restart_and_attempt_limit(prepared):
    s,c,ps=prepared;j=job_for(s,c,ps[:1]);p=Pipeline(s)
    def fail():raise ValueError('test')
    for _ in range(3):
        with pytest.raises(ValueError):p.step(j,ps[0]['id'],'failure',fail)
    with pytest.raises(Blocked):p.step(j,ps[0]['id'],'failure',fail)
    s.execute("UPDATE units SET status='running'");s.execute("UPDATE jobs SET status='running'");s.recover()
    assert s.one('SELECT status FROM units')['status']=='pending' and s.one('SELECT status FROM jobs')['status']=='queued'


def test_pdf_all_pages_searchable_korean_and_long_notes(prepared,tmp_path):
    s,c,ps=prepared;j=job_for(s,c,ps[:1]);seg=s.one('SELECT * FROM segments ORDER BY ordinal');n=valid_note(ps[0],seg)
    n['text']='이 설명은 긴 한글 필기의 잘림을 확인하는 검증용 문장입니다. '*70
    notes=validate_notes(json.loads(ps[0]['data']),[n],[seg]);notes[0]['status']='verified'
    s.execute("UPDATE units SET notes=?,status='complete'",(dumps(notes),))
    output=export_pdf(s,j['id'])
    with fitz.open(output) as doc:
        assert len(doc)==5
        assert '이 설명은' in doc[0].get_text() and '검증용 문장입니다.' in doc[0].get_text()
        assert doc[0].rect.height>528
        assert 'print("found", i)' in doc[0].get_text()
        assert '오늘의 강의 끝' in doc[4].get_text()
        for page in doc:
            for word in page.get_text('words'):
                assert word[0]>=0 and word[1]>=0 and word[2]<=page.rect.width+.1 and word[3]<=page.rect.height+.1
    assert not s.all('SELECT * FROM calls')


def test_http_upload_csrf_and_key_redaction(tmp_path,sample):
    from app.main import create_app
    s=Store(tmp_path/'server');app=create_app(s,run_worker=False)
    with TestClient(app) as client:
        assert client.post('/api/courses',json={'name':'악성'}).status_code==403
        headers={'X-Notes-Client':'local'}
        cid=client.post('/api/courses',json={'name':'과목'},headers=headers).json()['id']
        data=(sample/'검증용-알고리즘.pdf').read_bytes()
        a=client.post(f'/api/courses/{cid}/upload/material',files={'file':('다른이름.pdf',data)},headers=headers)
        b=client.post(f'/api/courses/{cid}/upload/material',files={'file':('또다른이름.pdf',data)},headers=headers)
        assert a.status_code==200 and a.json()['id']==b.json()['id'] and b.json()['duplicate']
        assert client.get('/.env').status_code==404
        settings=client.get('/api/settings').json();assert set(settings) == {'settings'} and 'api_key' not in dumps(settings).lower()
        assert client.post('/api/courses',json={'name':'blocked'},headers={**headers,'Origin':'https://evil.example'}).status_code==403


def test_rotated_pdf_anchor_and_export(prepared,tmp_path):
    s,c,ps=prepared;original=s.one('SELECT * FROM files WHERE id=?',(ps[0]['file_id'],))
    rotated=tmp_path/'rotated.pdf'
    with fitz.open(original['pdf']) as doc:
        doc[0].set_rotation(90);doc.save(rotated)
    fid=uid();s.execute("INSERT INTO files(id,course_id,kind,name,sha,path,status,created) VALUES(?,?,?,?,?,?,'pending',?)",(fid,c,'material','회전.pdf',digest(rotated.read_bytes()),str(rotated),time.time()+1));ingest(s,s.one('SELECT * FROM files WHERE id=?',(fid,)))
    p=s.one('SELECT * FROM pages WHERE file_id=? AND number=0',(fid,));data=json.loads(p['data']);line=next(r for r in data['lines'] if 'O(n)' in r['text']);boxes=anchor_boxes(data,{'region_id':line['id'],'quote':'O(n)','occurrence':0});b=boxes[0]
    assert p['width']==450 and p['height']==720 and all(0<=v<=1 for v in b)
    j=job_for(s,c,[p]);n={'anchors':[],'text':'회전된 원본 위치 확인','source':'ai','evidence':'','boxes':boxes,'mark':'circle','status':'verified'};s.execute('UPDATE units SET notes=? WHERE job_id=?',(dumps([n]),j['id']));out=export_pdf(s,j['id'])
    with fitz.open(out) as pdf:
        assert 'O(n)' in pdf[0].get_text()
        # Source content must rotate with the original, matching the displayed anchor.
        actual=pdf[0].search_for('O(n)')[0]
        expected=fitz.Rect(16+b[0]*p['width'],46+b[1]*p['height'],16+b[2]*p['width'],46+b[3]*p['height'])
        assert abs(actual.x0-expected.x0)<1 and abs(actual.y0-expected.y0)<1


def test_semantic_review_failure_is_visible(prepared):
    s,c,ps=prepared;seg=s.one('SELECT * FROM segments ORDER BY ordinal');j=job_for(s,c,ps[:1])
    cfg=json.loads(j['config']);cfg['pipeline_version']='2026-09-23.precise-review.5';s.execute('UPDATE jobs SET config=? WHERE id=?',(dumps(cfg),j['id']))
    class Skeptic:
        def call(self,job,pid,stage,schema,payload,*a,**kw):
            if schema=='align':return {'matches':[{'segment_id':seg['id'],'confidence':.9,'reason':'candidate'}]}
            if schema=='generate':return {'notes':[valid_note(ps[0],seg)]}
            if schema=='review':return {'reviews':[{'index':0,'supported':False,'relevant':True,'useful':True,'reason':'근거가 충분하지 않음'}]}
            raise AssertionError(schema)
    Pipeline(s,Skeptic()).tick();u=s.one('SELECT * FROM units');assert u['status']=='needs_review' and json.loads(u['notes'])[0]['status']=='needs_review'
