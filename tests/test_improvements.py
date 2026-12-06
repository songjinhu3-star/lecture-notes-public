import io,json,time,threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import fitz,pytest
from PIL import Image,ImageDraw
from fastapi.testclient import TestClient
from app.store import Store,uid,digest,dumps
from app.documents import ingest,export_pdf
from app.engine import Pipeline
from app.providers import Gateway
from app.control import Cancelled
from app.lifecycle import request_cancel,finalize_cancellations,resume_job,deletion_impact,request_delete,process_deletions
from app.visuals import crop_bundle,component_box,valid_box,template_background,same_nested_pixels,plan_visuals
from app.quality import validate_notes,local_review

@pytest.fixture
def owned(tmp_path):
    s=Store(tmp_path/'owned');cid=uid();s.execute('INSERT INTO courses VALUES(?,?,0,0)',(cid,'Isolated deletion tests'))
    for index in range(2):
        fid=uid();path=s.root/'files'/(fid+'.pdf')
        with fitz.open() as doc:
            p=doc.new_page(width=600,height=400);p.insert_text((30,40),'Lecture '+str(index));p.insert_text((40,160),'Testing');p.insert_text((40,220),'Maintenance');doc.save(path)
        s.execute("INSERT INTO files(id,course_id,kind,name,sha,path,status,created) VALUES(?,?,?,?,?,?,'pending',?)",(fid,cid,'material','Material '+str(index),digest(path.read_bytes()),str(path),time.time()+index))
        ingest(s,s.one('SELECT * FROM files WHERE id=?',(fid,)))
    add_script(s,cid,'Testing compares actual results with expected results. Maintenance continues after delivery.')
    return s,cid,s.all('SELECT * FROM pages ORDER BY number,file_id')

def add_script(s,cid,text):
    fid=uid();path=s.root/'files'/(fid+'.txt');path.write_text(text,encoding='utf-8')
    s.execute("INSERT INTO files(id,course_id,kind,name,sha,path,status,created) VALUES(?,?,?,?,?,?,'pending',?)",(fid,cid,'script',fid+'.txt',digest(path.read_bytes()),str(path),time.time()))
    ingest(s,s.one('SELECT * FROM files WHERE id=?',(fid,)));return fid

def job(s,c,ps,instruction=''):
    jid=Pipeline(s).create_job(c,[p['id'] for p in ps],instruction=instruction)
    return s.one('SELECT * FROM jobs WHERE id=?',(jid,))

@pytest.fixture
def classroom_pi(owned, monkeypatch):
    from app import pi_structured
    s, _, _ = owned
    cfg = s.settings()
    cfg.update(dict.fromkeys(('screen_model','detail_model','review_model'), 'test-pi'))
    s.execute('UPDATE settings SET value=?', (dumps(cfg),))
    monkeypatch.setattr(pi_structured, 'catalog', lambda: [{'id': 'test-pi', 'isDefault': True}])
    monkeypatch.setattr(pi_structured, 'generate', receipt)
    return pi_structured


def receipt(*args, **kwargs):
    return '{"needed":true,"reason":"learning"}', {'input_tokens': 100, 'output_tokens': 40, 'cache_read': 12}


def delete(s,fid):
    d=deletion_impact(s,fid);request_delete(s,fid,d['token'],True);process_deletions(s)

def test_queued_cancel_restart_and_explicit_resume(owned):
    s,c,ps=owned;j=job(s,c,ps);s.execute("UPDATE units SET status='complete',notes='[]' WHERE job_id=? AND page_id=?",(j['id'],ps[0]['id']))
    assert request_cancel(s,j['id'])['status']=='cancelling';finalize_cancellations(s)
    again=Store(s.root);again.recover();assert again.one('SELECT status FROM jobs')['status']=='cancelled'
    assert again.one('SELECT status FROM units WHERE page_id=?',(ps[0]['id'],))['status']=='complete'
    assert not Pipeline(again).tick()
    resume_job(again,j['id']);assert again.one('SELECT status FROM jobs')['status']=='queued'
    assert again.one('SELECT status FROM units WHERE page_id=?',(ps[1]['id'],))['status']=='pending'

def test_cancel_between_reservation_and_send_releases_only_unsent(owned,classroom_pi,monkeypatch):
    s,c,ps=owned;j=job(s,c,ps)
    class BeforeSend(Gateway):
        def mark_sent(self,call_id,jid):request_cancel(s,jid);super().mark_sent(call_id,jid)
    monkeypatch.setattr(classroom_pi, 'generate', lambda *a, **kw: pytest.fail('must not transmit'))
    g=BeforeSend(s)
    with pytest.raises(Cancelled):g.call(j,ps[0]['id'],'screen','screen',{})
    assert s.one('SELECT state,sent_at FROM calls')=={'state':'not_sent','sent_at':None}
    assert s.request_count() == 0

@pytest.mark.parametrize('timeout',[False,True])
def test_inflight_cancel_late_receipt_or_unknown_without_resurrection(owned,timeout,classroom_pi,monkeypatch):
    s,c,ps=owned;j=job(s,c,ps);entered=threading.Event();release=threading.Event()
    def handler(*args, **kwargs):
        entered.set();assert release.wait(6)
        if timeout:raise TimeoutError('test timeout')
        return receipt()
    monkeypatch.setattr(classroom_pi, 'generate', handler)
    g=Gateway(s)
    with ThreadPoolExecutor(1) as pool:
        future=pool.submit(g.call,j,ps[0]['id'],'screen','screen',{})
        assert entered.wait(3);request_cancel(s,j['id']);finalize_cancellations(s)
        assert s.one('SELECT status FROM jobs')['status']=='cancelling'
        with pytest.raises(ValueError):resume_job(s,j['id'])
        release.set()
        if timeout:
            with pytest.raises(Cancelled):future.result()
        else:assert future.result()['needed']
    finalize_cancellations(s);first=s.all('SELECT * FROM calls');finalize_cancellations(s)
    assert s.all('SELECT * FROM calls')==first and len(first)==1
    assert s.one('SELECT status FROM jobs')['status']=='cancelled'
    with pytest.raises(Cancelled):g.call(j,ps[0]['id'],'next','screen',{})
    assert first[0]['state'] == ('unknown' if timeout else 'settled')
    s.recover();assert s.one('SELECT status FROM jobs')['status']=='cancelled'

def test_delete_busy_multiple_jobs_mixed_files_usage_and_pdf(owned,classroom_pi,monkeypatch):
    s,c,ps=owned;a,b=ps;j=job(s,c,ps);other=job(s,c,[a],'other');untouched=job(s,c,[b],'unrelated')
    saved={'text':'Saved note','source':'ai','status':'verified','boxes':[],'mark':'underline','anchors':[]}
    s.execute("UPDATE units SET notes=?,status='complete' WHERE job_id=? AND page_id=?",(dumps([saved]),j['id'],b['id']))
    entered=threading.Event();release=threading.Event()
    def handler(*args, **kwargs):entered.set();assert release.wait(6);return receipt()
    monkeypatch.setattr(classroom_pi, 'generate', handler)
    g=Gateway(s);original=s.one('SELECT path FROM files WHERE id=?',(a['file_id'],))['path']
    with ThreadPoolExecutor(1) as pool:
        future=pool.submit(g.call,j,a['id'],'screen','screen',{})
        assert entered.wait(3);d=deletion_impact(s,a['file_id'])
        with pytest.raises(ValueError):request_delete(s,a['file_id'],d['token'])
        request_delete(s,a['file_id'],d['token'],True)
        assert not process_deletions(s) and Path(original).exists()
        assert s.one('SELECT status FROM jobs WHERE id=?',(untouched['id'],))['status']=='queued'
        release.set();future.result()
    calls=s.all('SELECT * FROM calls');assert process_deletions(s)
    assert not Path(original).exists() and s.one('SELECT status FROM files WHERE id=?',(a['file_id'],))['status']=='deleted'
    assert s.one('SELECT status FROM jobs WHERE id=?',(other['id'],))['status']=='cancelled'
    assert json.loads(s.one('SELECT notes FROM units WHERE job_id=? AND page_id=?',(j['id'],b['id']))['notes'])==[saved]
    assert s.all('SELECT * FROM calls')==calls and len(calls)==1
    with fitz.open(export_pdf(s,j['id'])) as pdf:assert len(pdf)==1 and 'Saved note' in pdf[0].get_text()
    with pytest.raises(ValueError):resume_job(s,j['id'])
    with pytest.raises(ValueError):job(s,c,[a],'deleted')

def test_script_shared_ownership_and_historical_evidence(owned):
    s,c,ps=owned;seg=s.one('SELECT * FROM segments');original=seg['file_id']
    duplicate=add_script(s,c,seg['text']+'\n\nSeparate unique lecture section about conditions and exceptions.')
    assert s.one('SELECT COUNT(*) n FROM segment_sources WHERE segment_id=?',(seg['id'],))['n']==2
    j=job(s,c,ps);n={'text':'Past note','source':'lecture','source_file_id':original,'segment_id':seg['id'],'evidence':seg['text'],'status':'verified','anchors':[],'boxes':[],'mark':'underline'}
    s.execute("UPDATE units SET status='complete',notes=?",(dumps([n]),));s.execute("UPDATE jobs SET status='complete'")
    delete(s,original)
    updated=json.loads(s.one('SELECT notes FROM units')['notes'])[0]
    assert updated['source_deleted'] and updated['evidence']==n['evidence']
    assert s.one('SELECT file_id FROM segments WHERE id=?',(seg['id'],))['file_id']==duplicate
    with fitz.open(export_pdf(s,j['id'])) as pdf:assert '근거 원본 삭제됨' in pdf[0].get_text()
    delete(s,duplicate);assert not s.all('SELECT * FROM segments')
    next_job=job(s,c,ps,'after deletion');assert not json.loads(next_job['config'])['segment_ids']

def test_cache_reference_cleanup_and_failed_deletion_retry(owned,monkeypatch):
    s,c,ps=owned;a,b=ps
    for key in ('shared','only_a'):s.execute('INSERT INTO cache VALUES(?,?,0)',(key,'{}'))
    for key,fid in [('shared',a['file_id']),('shared',b['file_id']),('only_a',a['file_id'])]:s.execute('INSERT INTO cache_refs VALUES(?,?)',(key,fid))
    target=Path(s.one('SELECT path FROM files WHERE id=?',(a['file_id'],))['path']);real_unlink=Path.unlink
    def fail(path,*args,**kwargs):
        if path==target:raise PermissionError('in use')
        return real_unlink(path,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path,'unlink',fail);delete(s,a['file_id'])
    assert s.one('SELECT status FROM files WHERE id=?',(a['file_id'],))['status']=='delete_failed'
    assert target.exists() and s.one("SELECT * FROM cache WHERE key='shared'") and not s.one("SELECT * FROM cache WHERE key='only_a'")
    request_delete(s,a['file_id'],None,True);process_deletions(s);assert not target.exists()
    assert s.one('SELECT status,phase FROM file_deletions')=={'status':'complete','phase':'done'}
    assert not process_deletions(s)

def png(color,size=(100,100),dark=False):
    im=Image.new('RGB',size,color)
    if dark:ImageDraw.Draw(im).rectangle((50,50,51,51),fill='black')
    out=io.BytesIO();im.save(out,format='PNG');return out.getvalue()

def test_background_and_nested_content_not_just_overlap():
    assert template_background(png('white')) and not template_background(png('white',dark=True))
    assert same_nested_pixels(png('red'),png('red'),[0,0,1,1],[.2,.2,.5,.5])
    assert not same_nested_pixels(png('red'),png('blue'),[0,0,1,1],[.2,.2,.5,.5])

def test_plan_same_asset_same_placement_and_distinct_overlap(owned):
    s,c,ps=owned;p=ps[0];pdf=s.one('SELECT pdf FROM files WHERE id=?',(p['file_id'],))['pdf']
    visuals=[{'id':'a','kind':'image','hash':'same','bbox':[0,0,.7,.7]},{'id':'duplicate','kind':'image','hash':'same','bbox':[0,0,.7,.7]},{'id':'different','kind':'image','hash':'different','bbox':[.1,.1,.6,.6]}]
    result,_=plan_visuals(pdf,0,{'visuals':visuals})
    assert [v['id'] for v in result['regions']]==['a','different']

def test_small_different_overlays_and_callouts_are_preserved_in_group(owned):
    s,c,ps=owned;pdf=s.one('SELECT pdf FROM files WHERE id=?',(ps[0]['file_id'],))['pdf']
    visuals=[{'id':'photo','kind':'image','bbox':[.3,.3,.8,.7]}, {'id':'arrow','kind':'vector','bbox':[.2,.4,.31,.5]}, {'id':'different-pixels','kind':'image','bbox':[.4,.4,.42,.43]}]
    result,_=plan_visuals(pdf,0,{'visuals':visuals});group=result['regions'][0]
    assert len(result['regions'])==1 and set(group['members'])=={'photo','arrow','different-pixels'}
    assert group['bbox']==[.2,.3,.8,.7] and group['decision']=='detail'

@pytest.mark.parametrize('rotation',[0,90])
def test_crop_geometry_matches_raster_on_rotated_pdf(owned,rotation):
    s,c,ps=owned;path=Path(s.one('SELECT pdf FROM files WHERE id=?',(ps[0]['file_id'],))['pdf'])
    target=s.root/'files'/'rotated-test.pdf'
    with fitz.open(path) as d:d[0].set_rotation(rotation);d.save(target)
    raw,t=crop_bundle(target,0,[.1,.2,.7,.8],max_side=811)
    result=component_box([0,0,1000,1000],t)
    assert result==pytest.approx([max(0,min(1,v)) for v in t['page_box']],abs=1e-6)
    assert component_box([100,200,500,800],t)[0]==pytest.approx(t['page_box'][0]+.2*(t['page_box'][2]-t['page_box'][0]),abs=1e-6)
    with Image.open(io.BytesIO(raw)) as im:assert im.size==(t['width'],t['height'])
    with pytest.raises(ValueError):component_box([500,500,100,100],t)
    assert not valid_box([0,0,float('nan'),1])

def note(data,seg):
    line=next(r for r in data['lines'] if r['text']=='Testing')
    return {'anchors':[{'region_id':line['id'],'quote':'Testing','occurrence':0}],'target_label':'Testing','scope':'element','text':'Testing compares actual results with expected results.','source':'lecture','segment_id':seg['id'],'evidence':'Testing compares actual results with expected results.','mark':'underline','concerns':[]}

def test_title_retarget_local_fast_path_and_position_review(owned):
    s,c,ps=owned;data=json.loads(ps[0]['data']);seg=s.one('SELECT * FROM segments');n=note(data,seg)
    direct=validate_notes(data,[n],[seg])[0];assert local_review(direct) and direct['review']['mode']=='local'
    n['anchors']=[{'region_id':data['lines'][0]['id'],'quote':data['lines'][0]['text'],'occurrence':0}]
    corrected=validate_notes(data,[n],[seg])[0]
    assert corrected['anchor_correction'] and corrected['anchors'][0]['quote']=='Testing' and not local_review(corrected)
    n['target_label']='unknown';bad=validate_notes(data,[n],[seg])[0];assert bad['issues'] and not bad['boxes']

def test_ai_semantic_position_false_removes_highlight(owned):
    s,c,ps=owned;seg=s.one('SELECT * FROM segments');data=json.loads(ps[0]['data']);j=job(s,c,ps[:1])
    cfg=json.loads(j['config']);cfg['pipeline_version']='2026-09-23.precise-review.5';s.execute('UPDATE jobs SET config=? WHERE id=?',(dumps(cfg),j['id']))
    class Fake:
        def call(self,j,pid,stage,schema,payload,*args,**kwargs):
            if schema=='generate':
                n=note(data,seg);n['text']='Actual and expected outcomes are compared during testing.';return {'notes':[n]}
            if schema=='review':return {'reviews':[{'index':0,'supported':True,'relevant':True,'useful':True,'position_correct':False,'reason':'Wrong element','correction':'Choose testing label'}]}
            raise AssertionError(stage)
    Pipeline(s,Fake()).tick();n=json.loads(s.one('SELECT notes FROM units')['notes'])[0]
    assert n['status']=='needs_review' and not n['boxes']

def test_pi_role_settings_and_token_counts(owned, classroom_pi, monkeypatch):
    s, c, ps = owned
    j = job(s, c, ps)
    captured = []
    def generate(prompt, schema, model, images, thinking, *args, **kwargs):
        captured.append((model, thinking))
        return receipt()
    monkeypatch.setattr(classroom_pi, 'generate', generate)
    Gateway(s).call(j, ps[0]['id'], 'probe', 'screen', {}, role='review')
    assert captured == [('test-pi', 'low')]
    call = s.one('SELECT * FROM calls')
    assert json.loads(call['usage']) == {'input': 100, 'output': 40, 'cached': 12}
    assert json.loads(call['request_meta'])['role'] == 'review' and call['sent_at'] and call['attempt'] == 1


def test_delete_http_requires_review_and_excludes_original(owned):
    from app.main import create_app
    s,c,ps=owned;fid=ps[0]['file_id'];headers={'X-Notes-Client':'local'}
    with TestClient(create_app(s,False)) as client:
        d=client.get('/api/files/'+fid+'/deletion-impact').json()
        assert client.post('/api/files/'+fid+'/delete',json={'token':d['token']},headers=headers).status_code==400
        assert client.post('/api/files/'+fid+'/delete',json={'confirmed':True,'token':'stale'},headers=headers).status_code==400
        assert client.post('/api/files/'+fid+'/delete',json={'confirmed':True,'token':d['token']},headers=headers).status_code==200
        assert client.get('/api/pages/'+ps[0]['id']+'/image').status_code==404
        assert not any(p['id']==ps[0]['id'] for p in client.get('/api/courses/'+c).json()['pages'])
        process_deletions(s)
        assert not any(f['id']==fid for f in client.get('/api/courses/'+c).json()['files'])
