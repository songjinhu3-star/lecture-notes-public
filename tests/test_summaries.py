import json
import fitz
import pytest
from test_improvements import owned,delete
from test_questions import completed_base
from app.engine import Pipeline
from app.summaries import plan,settings,source_cards
from app.summary_pdf import export_notebook
from app.providers import Blocked
from app.lifecycle import resume_job


class Notebook:
    def __init__(self):self.calls=[];self.fail=False
    def call(self,job,pid,stage,schema,payload,**kwargs):
        self.calls.append(stage)
        if schema=='study_scope':return {'selected_page_ids':[x['page_id'] for x in payload['sources']],'focus':'요청대로 정리','notices':[]}
        if schema=='notebook_review':
            if self.fail:self.fail=False;raise Blocked('temporary interruption')
            return {'supported':True,'issues':[]}
        return {'title':'핵심 개념','overview':'시험 전에 복습하는 내용입니다.',
            'sections':[{'heading':'정의','points':['원본 본문을 개념별로 묶습니다.']}],
            'comparisons':[],'pitfalls':['조건을 함께 기억합니다.'],
            'recall':[{'question':'무엇을 복습하나요?','answer':'핵심 개념'}],
            'source_page_ids':[x['page_id'] for x in payload['sources']]}


def test_plan_covers_range_and_respects_file_boundaries():
    pages=[{'id':f'{file}-{i}','file_id':file} for file,n in [('a',28),('b',15),('c',20)] for i in range(n)]
    groups=plan(pages,5)
    assert len(groups)==5
    assert [p for g in groups.values() for p in g['page_ids']]==[p['id'] for p in pages]
    assert all(len({p.split('-')[0] for p in g['page_ids']})==1 for g in groups.values())
    assert len(plan(pages,2))==2
    for bad in (0,31,True,'5'):
        with pytest.raises(ValueError):settings({'pages':bad},63)


def test_notes_exclude_uncertain_deleted_and_ai():
    p={'id':'p','file_id':'f','file_name':'F','number':0,'data':'{"text":"Original"}'}
    notes=[{'text':'keep','status':'verified','source':'lecture'},
           {'text':'uncertain','status':'needs_review','source':'lecture'},
           {'text':'deleted','status':'verified','source':'lecture','source_deleted':True},
           {'text':'invented','status':'verified','source':'ai'}]
    assert [n['text'] for n in source_cards([p],{'p':notes})[0]['verified_notes']]==['keep']


def test_resume_export_and_cross_source_deletion(owned):
    s,c,ps=owned;base=completed_base(s,c,ps);g=Notebook();g.fail=True;p=Pipeline(s,g)
    jid=p.create_job(c,[x['id'] for x in ps],'summary','시험 전 복습',base,summary_settings={'pages':1})
    p.tick()
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='blocked'
    resume_job(s,jid)
    while p.tick():pass
    assert g.calls.count('notebook:generate')==1
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete'
    with fitz.open(export_notebook(s,jid)) as pdf:
        assert len(pdf)==1 and not pdf[0].get_images()
        assert '핵심 개념' in pdf[0].get_text()
    owner=s.one('SELECT page_id,result FROM units WHERE job_id=? AND result LIKE ?', (jid,'%notebook%'))
    other=next(x for x in ps if x['id']!=owner['page_id'])
    delete(s,other['file_id'])
    assert s.one('SELECT result FROM units WHERE job_id=? AND page_id=?',(jid,owner['page_id']))['result'] is None
    assert not s.all("SELECT * FROM steps WHERE job_id=? AND stage LIKE 'notebook:%'",(jid,))
