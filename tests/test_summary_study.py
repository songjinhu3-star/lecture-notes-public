import json
import pytest
from fastapi.testclient import TestClient
from test_improvements import owned,add_script,delete
from test_exam_only import add_exam
from test_summaries import Notebook
from app.engine import Pipeline
from app.lifecycle import resume_job
from app.main import create_app
from app.store import uid,dumps
from app.summary_study import wants_exams


class Study(Notebook):
    def __init__(self,selected):
        super().__init__();self.selected=selected;self.payloads=[]
    def call(self,job,pid,stage,schema,payload,**kwargs):
        self.payloads.append((schema,payload,kwargs))
        if schema=='exam_types':return {'types':[],'uncertainties':[]}
        if schema=='study_exam_topics':
            return {'topics':[{'topic':'Testing의 실제 결과와 기대 결과 비교','source_page_ids':[payload['sources'][0]['page_id']]}],'notices':['기출 후기를 주제 참고자료로 사용했습니다.']}
        if schema=='study_scope':
            self.calls.append(stage)
            return {'selected_page_ids':[x for x in self.selected if x in {s['page_id'] for s in payload['sources']}],
                'focus':'Testing 비교 기준만, 자기점검 문제 제외','notices':[]}
        result=super().call(job,pid,stage,schema,payload,**kwargs)
        if schema.startswith('notebook_sheet'):
            result.update(pitfalls=[],recall=[],figures=[])
        return result


def drive(p,s,j):
    for _ in range(40):
        if not p.tick():return
        if s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='blocked':return
    pytest.fail('scheduler did not finish')


def test_exam_study_selects_only_relevant_sources_and_resumes(owned):
    s,c,ps=owned;exam=add_exam(s,c)
    other=uid();s.execute('INSERT INTO courses VALUES(?,?,1,0)',(other,'다른 과목'))
    foreign_exam=add_exam(s,other);add_script(s,other,'Testing FOREIGN_SECRET')
    g=Study([ps[1]['id']]);g.fail=True;p=Pipeline(s,g)
    request='기출 보고 관련 내용만 비교표로 정리해줘. 자기점검 문제는 빼줘.'
    # A saved annotation job is not required for a source-based study document.
    j=p.create_job(c,[x['id'] for x in ps],'summary',request,summary_settings={'pages':2})
    cfg=json.loads(s.one('SELECT config FROM jobs WHERE id=?',(j,))['config'])
    assert {x['file_id'] for x in cfg['summary_exam_sources']}=={exam}
    assert {r['file_id'] for r in s.all("SELECT file_id FROM job_files WHERE job_id=? AND kind='exam'",(j,))}=={exam}
    drive(p,s,j);assert s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='blocked'
    resume_job(s,j);drive(p,s,j)
    assert s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='complete'
    assert g.calls.count('notebook:scope:0')==1 and g.calls.count('notebook:generate')==1
    sent=[x for x in g.payloads if x[0]=='notebook_sheet_visual'];assert len(sent)==1
    payload=sent[0][1]
    assert payload['instruction']==request
    assert [r['page_id'] for r in payload['sources']]==[ps[1]['id']]
    assert payload['script_reference'] and 'FOREIGN_SECRET' not in dumps(payload)
    assert payload['study_plan']['exam_topics']
    assert '최우선' in payload['task'] and 'recall은 빈 배열' in payload['task']
    reviews=[x[1] for x in g.payloads if x[0]=='notebook_review']
    assert all(x['script_reference']==payload['script_reference'] and x['instruction']==request for x in reviews)
    with TestClient(create_app(s,False)) as client:
        response=client.get('/api/jobs/'+j);assert response.status_code==200
        study=response.json()['job']['summary_study'];assert study['selected_pages']==1 and study['exam_pages']==1
    delete(s,exam)
    assert not s.all("SELECT result FROM units WHERE job_id=? AND result LIKE '%notebook%'",(j,))
    assert foreign_exam not in dumps(payload)


def test_no_matching_material_does_not_generate_unrelated_summary(owned):
    s,c,ps=owned;g=Study([]);p=Pipeline(s,g)
    j=p.create_job(c,[x['id'] for x in ps],'summary','없는 주제만 정리')
    drive(p,s,j)
    assert s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='blocked'
    assert not any(x[0].startswith('notebook_sheet') for x in g.payloads)


def test_no_exam_is_actionable_and_plain_summary_uses_no_scope_calls(owned):
    s,c,ps=owned;p=Pipeline(s,Notebook())
    with pytest.raises(ValueError,match='기출을 참고하려면'):
        p.create_job(c,[ps[0]['id']],'summary','기출 관련 정리')
    j=p.create_job(c,[ps[0]['id']],'summary','')
    drive(p,s,j)
    assert s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='complete'
    assert not any('scope' in stage for stage in p.gateway.calls)


def test_bad_scope_ids_are_rejected(owned):
    s,c,ps=owned;g=Study([]);base=g.call
    def bad(*args,**kwargs):
        if args[3]=='study_scope':return {'selected_page_ids':['foreign'],'focus':'','notices':[]}
        return base(*args,**kwargs)
    g.call=bad;p=Pipeline(s,g);j=p.create_job(c,[ps[0]['id']],'summary','비교표로 만들어줘')
    drive(p,s,j)
    assert s.one('SELECT status FROM jobs WHERE id=?',(j,))['status']=='failed'
    assert not any(x[0].startswith('notebook_sheet') for x in g.payloads)


def test_exam_intent():
    assert wants_exams('기출보고 관련 내용만 정리해줘')
    assert wants_exams('과년도 시험 기준으로 정리')
    assert not wants_exams('기출은 제외하고 요약해줘')
    assert not wants_exams('기출을 참고하지 말고 전체 정리')
    assert not wants_exams('용어 비교표로 만들어줘')
