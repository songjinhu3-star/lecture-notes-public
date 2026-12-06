import copy
import json
import pytest
from test_core import prepared, sample
from app.engine import Pipeline
from app.providers import ProviderFailure
from app.original_notes import adapt_annotations, validate_alignment


def annotation(page,segment):
    line=json.loads(page['data'])['lines'][1]
    return dict(type='note',anchor_id=line['id'],quote=line['text'],occurrence=0,
        target_label=line['text'],box_2d=[0,0,0,0],text='첫 원소에서 찾으면 한 번의 비교로 종료된다.',
        source='lecture',segment_id=segment['id'],evidence='찾는 값이 첫 번째 원소라면 비교를 한 번만 하므로 최선은 O(1)입니다.',confidence='high')


def test_overflow_visible_six_study_nine(prepared):
    from app.summaries import source_cards as summary_cards
    from app.questions import source_cards as example_cards
    from app.providers import SCHEMAS
    s,c,ps=prepared;page=ps[0];seg=s.one('SELECT * FROM segments ORDER BY ordinal')
    a=dict(annotation(page,seg),supported=True,relevant=True,useful=True,position_correct=True)
    raw={'annotations':[dict(a,text=f'설명 {i}') for i in range(9)]}
    for schema in ('original_generate','original_revise'):
        assert 'maxItems' not in SCHEMAS[schema]['properties']['annotations']
    notes=adapt_annotations(raw,json.loads(page['data']),[seg],False,True)
    assert len([n for n in notes if not n.get('study_only')])==6
    assert all(n['status']=='verified' for n in notes)
    for cards in (summary_cards,example_cards):
        card=cards([dict(page,file_name='sample')],{page['id']:notes})[0]
        assert [n['text'] for n in card['verified_notes']]==[n['text'] for n in notes]


def test_alignment_rejects_missing_duplicate_and_foreign_pages():
    chunks=[{'chunk_id':0},{'chunk_id':1}];pages=[{'number':1}]
    for matches in ([{'chunk_id':0,'pages':[1]}],[{'chunk_id':0,'pages':[1]}]*2,
                    [{'chunk_id':0,'pages':[1]},{'chunk_id':1,'pages':[999]}]):
        with pytest.raises(ValueError):validate_alignment({'matches':matches},chunks,pages)


def test_revision_cannot_bypass_evidence_or_image_position_checks(prepared):
    s,c,ps=prepared;seg=s.one('SELECT * FROM segments ORDER BY ordinal');a=annotation(ps[0],seg)
    a.update(supported=True,relevant=True,useful=True,position_correct=True)
    raw={'annotations':[a]};data=json.loads(ps[0]['data'])
    assert adapt_annotations(raw,data,[seg],True,True)[0]['status']=='verified'
    a['evidence']='원문에 없는 근거를 만들었습니다'
    n=adapt_annotations(raw,data,[seg],True,True)[0];assert n['status']=='needs_review' and not n['boxes']
    a.update(source='ai',segment_id='',evidence='',anchor_id='visual',quote='',target_label='Testing',box_2d=[300,300,360,400])
    n=adapt_annotations(raw,data,[],False,True)[0];assert n['status']=='needs_review' and not n['boxes']
    a['position_correct']=False
    n=adapt_annotations(raw,data,[],True,True)[0];assert not n['boxes'] and n['status']=='needs_review'
    assert 'elements' not in data or not any(e['id'].startswith('original:') for e in data['elements'])


@pytest.mark.parametrize('empty_draft',[False,True])
@pytest.mark.parametrize('grounding',['pass','fixed','fail'])
def test_revision_recovers_missing_notes_and_resumes_without_regeneration(prepared,empty_draft,grounding):
    s,c,ps=prepared;seg=s.one('SELECT * FROM segments ORDER BY ordinal');a=annotation(ps[0],seg)
    pipeline=Pipeline(s);jid=pipeline.create_job(c,[ps[0]['id']]);calls=[]
    class Fake:
        def call(self,job,pid,stage,schema,payload,images=(),**kw):
            calls.append(schema)
            if schema=='original_align':
                return {'matches':[{'chunk_id':x['chunk_id'],'pages':[1],'reason':'same lesson'} for x in payload['scripts']]}
            if schema=='original_ground':return {'checks':[{'index':n['index'],'supported':grounding=='pass' or (grounding=='fixed' and calls.count(schema)>1),'reason':'exact evidence check'} for n in payload['notes']]}
            assert payload['image_attached']==bool(images)
            if schema=='original_generate':return {'annotations':[] if empty_draft else [copy.deepcopy(a)],'uncertainties':[]}
            if schema=='original_revise':
                if calls.count(schema)==1:raise ProviderFailure('review interrupted')
                revised={**a,'text':'첫 원소가 찾는 값이면 비교 한 번으로 끝난다.', 'supported':True,'relevant':True,'useful':True,'position_correct':True}
                return {'annotations':[revised],'uncertainties':[],'issues':['누락 보완' if empty_draft else '설명 다듬기']}
            raise AssertionError(schema)
    p=Pipeline(s,Fake());p.tick();unit=s.one('SELECT * FROM units WHERE job_id=?',(jid,))
    assert unit['status']=='failed' and unit['notes'] is not None
    s.execute("UPDATE jobs SET status='queued' WHERE id=?",(jid,));s.execute("UPDATE units SET status='pending' WHERE job_id=?",(jid,));p.tick()
    unit=s.one('SELECT * FROM units WHERE job_id=?',(jid,));notes=json.loads(unit['notes'])
    assert unit['status']==('needs_review' if grounding=='fail' else 'complete') and notes[0]['text']=='첫 원소가 찾는 값이면 비교 한 번으로 끝난다.'
    assert calls.count('original_generate')==1 and calls.count('original_revise')==(2 if grounding=='pass' else 3)
    assert calls.count('original_ground')==(1 if grounding=='pass' else 2)
    assert calls.count('original_align')==1
    assert Pipeline(s).create_job(c,[ps[0]['id']])==jid
