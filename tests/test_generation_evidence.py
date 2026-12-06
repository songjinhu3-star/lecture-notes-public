import pytest
from app import answer_sources
from app.questions import validate_questions


def test_searches_topics_across_batch_without_repeated_headers():
    cards=[{'original_text':f'2026 대학 강의\n※ 무단 복제 금지\nTopic {i}\n{i}', 'verified_notes':[]} for i in range(14)]
    queries=answer_sources.generation_queries(cards)
    assert len(queries)==12 and queries[0]=='Topic 0' and queries[-1]=='Topic 13'
    assert all('강의' not in q and '복제' not in q for q in queries)


def test_script_retrieval_has_own_budget_and_no_instruction_noise(monkeypatch):
    rows=[{'id':f'{kind}:{i}','kind':kind,'text':f'photosynthesis {i} '+('content '*700)}
          for kind in ('material','script') for i in range(12)]
    monkeypatch.setattr(answer_sources,'pool',lambda *args:rows)
    result=answer_sources.generation_reference(None,'course',[
        {'original_text':f'photosynthesis {i}','verified_notes':[]} for i in range(12)])
    assert result and result[0]['kind']=='script'
    assert {r['kind'] for r in result}=={'script','material'}
    assert sum(len(r['text']) for r in result if r['kind']=='script')<=18000
    assert sum(len(r['text']) for r in result if r['kind']=='material')<=10000


def test_empty_evidence_does_not_search_generic_instructions(monkeypatch):
    monkeypatch.setattr(answer_sources,'pool',lambda *args:pytest.fail('no subject to search'))
    assert answer_sources.generation_reference(None,'course',[{'original_text':'※ 무단 복제 금지','verified_notes':[]}])==[]


def test_count_error_reports_returned_zero_without_accepting_empty_output():
    with pytest.raises(ValueError,match='4문제를 요청했지만 AI가 0문제'):
        validate_questions({'questions':[]},4,{'page'},'recall',[])
