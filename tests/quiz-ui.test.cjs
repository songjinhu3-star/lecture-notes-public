const {test}=require('node:test');
const assert=require('node:assert/strict');
const {stats,wasWrong,lastGrade}=require('../static/quiz-ui.js');
const question=attempts=>({quiz:{attempts}});
const grade=verdict=>({status:'graded',verdict});
test('code fence markers are hidden while Python indentation and literal strings survive',()=>{
 const {questionText}=require('../static/quiz-ui.js');
 assert.equal(questionText('출력 결과는?\n```python\nfor i in range(3):\n    print("```", i < 2)\n```\n설명'),
  '출력 결과는?\nfor i in range(3):\n    print("```", i < 2)\n설명');
 assert.equal(questionText('```Python\r\nx = 1\r\n```'),'x = 1');
 assert.equal(questionText('일반 문제와 `x` 값'), '일반 문제와 `x` 값');
});
test('a corrected question remains in wrong-answer review',()=>{
 const q=question([grade('incorrect'),grade('correct')]);
 assert.equal(wasWrong(q),true);
 assert.equal(lastGrade(q).verdict,'correct');
 assert.deepEqual(stats([q]),{correct:1,incorrect:0,unanswered:0,wrong:1});
});
test('pending, failed, and uncertain grading are not recorded as wrong answers',()=>{
 const qs=[question([]),question([{status:'error'}]),question([{status:'pending'}]),question([grade('review')])];
 assert.deepEqual(stats(qs),{correct:0,incorrect:0,unanswered:4,wrong:0});
});
test('the latest definitive answer drives progress without erasing history',()=>{
 const q=question([grade('correct'),grade('incorrect'),{status:'error'}]);
 assert.deepEqual(stats([q]),{correct:0,incorrect:1,unanswered:0,wrong:1});
 assert.equal(q.quiz.attempts.length,3);
});

test('unknown counts as an explicit answer and remains in wrong review',()=>{
 const {answered,unknown}=require('../static/quiz-ui.js');
 assert.equal(answered({unknown:true}),true);assert.equal(unknown({unknown:true}),true);
 assert.equal(answered('   '),false);assert.equal(answered([]),false);
 const q=question([{...grade('incorrect'),answer:{unknown:true}}]);assert.equal(wasWrong(q),true);
});
test('a new batch hides old results without deleting history',()=>{
 const {newState,startBatch}=require('../static/quiz-ui.js'),s=newState();
 const q={quiz:{id:'q1',response_type:'text',attempts:[grade('correct')]}};
 s.tokens.set('q1',{id:'old'});s.batchDone.add('q1');s.drafts.set('q1','old answer');
 startBatch(s,[q]);assert.equal(s.mode,'batch');assert.equal(s.batchFinished,false);
 assert.equal(s.retry.has('q1'),true);assert.equal(s.batchDone.size,0);assert.equal(s.tokens.size,0);assert.equal(s.drafts.get('q1'),'');
 assert.equal(q.quiz.attempts.length,1);
});


test('switching grading modes keeps position, drafts, retry choices and saved history',()=>{
 const {newState,switchMode}=require('../static/quiz-ui.js'),s=newState();
 const qs=[{quiz:{id:'q1',response_type:'text',attempts:[{...grade('correct'),answer:'done'}]}},{quiz:{id:'q2',response_type:'text',attempts:[]}}];
 s.drafts.set('q1','done');s.drafts.set('q2','unsent');s.index=1;s.filter='starred';
 switchMode(s,qs,'batch');
 assert.equal(s.drafts.get('q1'),'done');assert.equal(s.drafts.get('q2'),'unsent');assert.equal(s.index,1);assert.equal(s.filter,'starred');assert.equal(s.retry.size,0);assert.equal(s.batchDone.has('q1'),true);
 switchMode(s,qs,'immediate');assert.equal(s.drafts.get('q2'),'unsent');assert.equal(s.index,1);assert.equal(qs[0].quiz.attempts.length,1);
});
test('legacy blank retry state recovers the server record while preserving unsent answers',()=>{
 const {newState,recoverLegacy}=require('../static/quiz-ui.js'),s=newState();s.legacy=true;
 const qs=[{quiz:{id:'q1',attempts:[{...grade('correct'),answer:'saved'}]}},{quiz:{id:'q2',attempts:[{...grade('incorrect'),answer:'previous'}]}}];
 s.retry=new Set(['q1','q2']);s.drafts.set('q1','');s.drafts.set('q2','unsent revision');
 recoverLegacy(s,qs);assert.equal(s.drafts.get('q1'),'saved');assert.equal(s.retry.has('q1'),false);assert.equal(s.drafts.get('q2'),'unsent revision');assert.equal(s.retry.has('q2'),true);
});
