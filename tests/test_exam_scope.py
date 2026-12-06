from app.engine import Pipeline
from app.exam_scope import ordered_scope, item_plan
from test_exam_only import ExamSource, add_exam, results
from test_improvements import owned


def test_numbered_chapter_excludes_neighbors_and_binds_continuation():
    pages = [{'id':str(n), 'number':n-1, 'file_name':'exam.pdf', 'file_id':'exam'} for n in (8,9,10)]
    def item(n, page, refs):
        return {'id':f'{page}:{n}', 'question':f'{n}. 원문', 'source_page_ids':refs}
    inventory = {
        '8':[item(28,8,['8'])] + [item(n,8,['8']) for n in range(1,7)],
        '9':[item(n,9,['9','10'] if n==16 else ['9']) for n in range(7,17)],
        '10':[item(n,10,['10']) for n in (17,18,19,20,1)]}
    job = {'instruction':'시작은 8쪽 Ⅱ장 단답형 1번, 끝은 10쪽 단답형 20번의 답안입니다.'}
    selected, scoped = ordered_scope(None, job, None, pages, inventory)
    groups = item_plan(selected, 20)
    assert scoped and [q['question'] for q in selected] == [f'{n}. 원문' for n in range(1,21)]
    assert groups['9']['page_ids'] == ['9','10']
    assert groups['9']['exam_item_ids'].count('9:16') == 1


def test_sidebar_number_range_skips_adjacent_essay_and_keeps_cross_page_question():
    from app.exam_scope import numbered_bounds
    from app.exam_questions import scoped_inventory_notes
    text='Ⅲ장 · 「족보.pdf」 12~13쪽\nⅢ장 단답형 1번(가)부터 2번(나)까지만 출제하세요.'
    assert numbered_bounds(text)==(12,1,13,2)
    pages=[{'id':str(n),'file_id':'file','number':n-1,'file_name':'족보.pdf'} for n in [12,13]]
    linked={'question':'1. 첫 원문','format':'단답형','answer':'(가)','source_page_ids':['12','13']}
    next_item={'question':'2. 둘째 원문','format':'단답형','answer':'(나)','source_page_ids':['13']}
    essay={'question':'[문제 1] 서술하세요','format':'서술형','source_page_ids':['13']}
    chosen,_=ordered_scope(None,{'instruction':text},None,pages,{'12':[linked],'13':[next_item,essay]})
    assert chosen==[linked,next_item]
    warnings=['13쪽 맨 위의 "(가)"에 대응하는 문항 본문은 13쪽에 없어 추출하지 않았다.',
              '서술형 [문제 1]의 모범 답안은 다음 쪽에 있어 확인할 수 없다.',
              '단답형 2번의 조건을 읽을 수 없다.']
    assert scoped_inventory_notes(warnings,[next_item,essay],[linked],numbered_bounds(text))==warnings[-1:]
    assert scoped_inventory_notes(warnings[:1],[next_item],[],None)==warnings[:1]


def test_scoped_warning_requires_verified_decision_on_every_notice():
    from types import SimpleNamespace
    import pytest
    from app.exam_questions import verify_scope_notices
    from app.providers import Blocked
    checks=[{'page_id':'p','number':2,'notes':['조건 일부 불명확']}]
    selected=[{'source_page_ids':['p']}]
    pipeline=SimpleNamespace(step=lambda j,p,s,fn:fn(),gateway=SimpleNamespace(
        call=lambda *args:{'decisions':[{'index':0,'needs_review':True,'reason':'선택 문항의 조건 누락'}]}))
    with pytest.raises(Blocked,match='조건 누락'):
        verify_scope_notices(pipeline,{'instruction':'선택 범위'},{'page_id':'p'},checks,selected)


def test_invalid_item_retries_alone_and_receives_allowed_ids(owned):
    class FailSecond(ExamSource):
        def __init__(self):
            super().__init__(count=3)
            self.items = []
        def call(self,job,pid,stage,schema,payload,*args,**kwargs):
            value = super().call(job,pid,stage,schema,payload,*args,**kwargs)
            if schema == 'interactive_questions':
                self.items.append(payload['exam_questions'][0]['id'])
                if len(self.items)==2:
                    value['questions'][0]['source_page_ids']=['outside']
                if len(self.items)==3:
                    assert payload['required_source_page_ids'][0] in payload['previous_validation_error']
            return value
    store, course, _ = owned
    add_exam(store,course)
    gateway = FailSecond()
    pipeline = Pipeline(store,gateway)
    job = pipeline.create_job(course,[],'examples','기출만으로 3문제 만들어줘',
                              question_settings={'mode':'recall','count':3,'interactive':True})
    while pipeline.tick():
        pass
    assert len(results(store,job))==3
    first,second,retry,third=gateway.items
    assert retry==second and len({first,second,third})==3
