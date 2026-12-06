import json
import io
import fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_improvements import owned,delete
from test_questions import completed_base
from test_summaries import Notebook
from app.engine import Pipeline
from app.store import dumps
from app.summary_pdf import export_notebook
from app.summary_visuals import selected,box
from app.lifecycle import resume_job
from app.main import create_app


def chart_page(s,p):
    f=s.one('SELECT * FROM files WHERE id=?',(p['file_id'],))
    with fitz.open(f['pdf']) as doc:
        page=doc[0]
        page.draw_line((80,320),(520,320),color=(0,0,0),width=2)
        page.draw_line((80,320),(80,100),color=(0,0,0),width=2)
        page.draw_polyline([(80,310),(190,265),(300,210),(410,150),(510,110)],color=(0,.4,.3),width=4)
        page.insert_text((500,345),'Time');page.insert_text((20,95),'Value')
        doc.saveIncr()
    data=json.loads(p['data']);data['visuals']=[{'kind':'vector','bbox':[.02,.2,.9,.9]}]
    s.execute('UPDATE pages SET data=? WHERE id=?',(dumps(data),p['id']))


class VisualNotebook(Notebook):
    def __init__(self):super().__init__();self.visual_calls=0;self.image_reviews=0
    def call(self,job,pid,stage,schema,payload,**kwargs):
        if schema=='notebook_visual':
            assert len(kwargs['images'])==1 and kwargs['images'][0].startswith(b'\x89PNG')
            self.visual_calls+=1
            return {'reading':'시간에 따라 값이 증가하는 그래프다.','figures':[{'bbox':[.02,.2,.92,.9],'description':'가로축은 시간, 세로축은 값. 우상향하는 선.'}]}
        if schema=='notebook_review':
            assert len(kwargs['images'])==1 and payload['figures'][0]['caption']
            self.image_reviews+=1
        result=super().call(job,pid,stage,schema,payload,**kwargs)
        if schema=='notebook_sheet_visual':
            candidate=payload['figure_candidates'][0]
            assert payload['sources'][0]['visual_reading']
            result['figures']=[{'figure_id':candidate['figure_id'],'caption':'시간이 증가할수록 값이 커지는 관계를 확인한다. 축의 이름과 변화를 함께 읽는다.'}]
        return result


def test_visual_analysis_resume_crop_endpoint_pdf_and_deleted_source(owned):
    s,c,ps=owned;chart_page(s,ps[0]);base=completed_base(s,c,ps);g=VisualNotebook();g.fail=True;p=Pipeline(s,g)
    jid=p.create_job(c,[ps[0]['id']],'summary','그림도 넣어줘',base,summary_settings={'pages':1})
    p.tick();assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='blocked'
    resume_job(s,jid)
    while p.tick():pass
    assert g.visual_calls==1 and g.image_reviews==2 and g.calls.count('notebook:generate')==1
    unit=s.one('SELECT result FROM units WHERE job_id=?',(jid,));figure=json.loads(unit['result'])['notebook']['figures'][0]
    assert figure['page_id']==ps[0]['id'] and figure['file_id']==ps[0]['file_id']
    with TestClient(create_app(s,False)) as client:
        url=f"/api/jobs/{jid}/summary/figures/{figure['figure_id']}"
        response=client.get(url);assert response.status_code==200 and response.headers['content-type']=='image/png'
        with Image.open(io.BytesIO(response.content)) as im:assert im.width>800 and im.height>500
        assert client.get(f'/api/jobs/{jid}/summary/figures/not-in-notebook').status_code==404
        with fitz.open(export_notebook(s,jid)) as pdf:
            assert any(page.get_images() for page in pdf)
            assert '시간이 증가할수록' in ''.join(page.get_text() for page in pdf)
            for page in pdf:
                for b in page.get_text('blocks'):assert b[1]>=0 and b[3]<page.rect.height
        delete(s,ps[0]['file_id']);assert client.get(url).status_code==404


def test_reject_unknown_figures_and_invalid_crops():
    for coords in ([0,0,2,1],[.9,0,.1,1],[0,0,float('nan'),1],[0,0,.01,1]):
        with pytest.raises(ValueError):box(coords)
    with pytest.raises(ValueError):selected({'source_page_ids':['p'],'figures':[{'figure_id':'invented','caption':'fake'}]},[])


def test_old_job_keeps_legacy_text_pipeline(owned):
    s,c,ps=owned;chart_page(s,ps[0]);base=completed_base(s,c,ps);g=Notebook();p=Pipeline(s,g)
    jid=p.create_job(c,[ps[0]['id']],'summary','',base,summary_settings={'pages':1})
    cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(jid,))['config']);cfg['summary_settings']['version']='revision-notebook.2'
    s.execute('UPDATE jobs SET config=? WHERE id=?',(dumps(cfg),jid))
    while p.tick():pass
    assert not any('visual' in stage for stage in g.calls)
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete'
