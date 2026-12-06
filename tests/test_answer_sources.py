import json
import time
import pytest
from test_improvements import owned,add_script
from test_quiz import fixture,Grader,answer
from app.answer_sources import retrieve,pool,citations,guard_deleted
from app.answer_recheck import run
from app.quiz import question_id
from app.store import uid,dumps


def test_retrieves_material_and_script_but_not_other_course(owned):
    s,c,ps=owned;other=uid();s.execute('INSERT INTO courses VALUES(?,?,0,0)',(other,'Other'))
    add_script(s,other,'Testing secret from other course.')
    rows=retrieve(s,c,['Testing Maintenance'])
    assert {r['kind'] for r in rows}=={'material','script'}
    assert not any('secret' in r['text'] for r in rows)
    assert all(s.one('SELECT course_id FROM files WHERE id=?',(r['file_id'],))['course_id']==c for r in rows)
    with pytest.raises(ValueError):citations([{'source_id':rows[0]['id'],'quote':'invented source quotation'}],rows)
    assert citations([{'source_id':rows[0]['id'],'quote':rows[0]['text']}],rows)


def test_generation_uses_both_sources_without_expanding_question_scope(owned):
    from test_questions import Questions,completed_base
    from app.engine import Pipeline
    s,c,ps=owned;base=completed_base(s,c,ps);gateway=Questions();pipeline=Pipeline(s,gateway)
    jid=pipeline.create_job(c,[ps[0]['id']],'examples','',base,{'mode':'recall','count':1})
    while pipeline.tick():pass
    assert s.one('SELECT status FROM jobs WHERE id=?',(jid,))['status']=='complete'
    payload=gateway.sent[0]
    assert {r['kind'] for r in payload['answer_reference']}=={'material','script'}
    assert {r['page_id'] for r in payload['sources']}=={ps[0]['id']}


def test_semantic_grading_uses_lecture_and_script(owned):
    s,j,q=fixture(owned,question='Explain Testing',response_type='text',choices=[],correct_choice_ids=[])
    gateway=Grader();answer(s,j,q,gateway,'Testing compares actual and expected results.')
    payload=gateway.calls[0][0][4]
    assert {r['kind'] for r in payload['answer_reference']}=={'material','script'}


def test_answer_only_recheck_preserves_identity_choices_history_stars(owned):
    s,j,q=fixture(owned,question='Testing compares results?',answer='판단 유보',answer_status='review',correct_choice_ids=[])
    oldid=question_id(q);a=answer(s,j,q,Grader(),['A']);assert a['verdict']=='review'
    s.execute('INSERT INTO quiz_stars VALUES(?,?,?)',(j,oldid,time.time()))
    before=s.all('SELECT * FROM quiz_attempts WHERE job_id=?',(j,))
    class Reviewer:
        def call(self,job,pid,stage,schema,payload,*args,**kwargs):
            assert schema=='answer_recheck';entry=payload['items'][0]
            assert {r['kind'] for r in entry['answer_reference']}=={'material','script'}
            source=next(r for r in entry['answer_reference'] if r['kind']=='script')
            return {'reviews':[{'question_id':entry['question_id'],'answer':'가','explanation':'스크립트에서 확인했습니다.','answer_status':'confirmed',
                'correct_choice_ids':['A'],'accepted_answers':[],'rubric':'','evidence':[{'source_id':source['id'],'quote':source['text']}]}]}
    result=run(s,Reviewer());new=result[0]
    assert question_id(new)==oldid and new['question']==q['question'] and new['choices']==q['choices'] and new['source_page_ids']==q['source_page_ids']
    assert s.all('SELECT * FROM quiz_attempts WHERE job_id=?',(j,))==before
    assert s.one('SELECT question_id FROM quiz_stars WHERE job_id=?',(j,))['question_id']==oldid
    assert answer(s,j,new,Grader(),['A'],'after-review')['verdict']=='correct'
    assert s.one('SELECT status FROM answer_rechecks')['status']=='complete'
    s.execute("UPDATE files SET status='deleted' WHERE id=?",(new['answer_sources'][0]['file_id'],))
    guard_deleted(s,new);assert new['answer_status']=='review'
