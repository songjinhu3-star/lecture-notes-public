const test=require('node:test'),assert=require('node:assert/strict');
const {badgePositions,filterPages}=require('../static/note-ui.js');
const {rangePages}=require('../static/note-ui.js');
test('question ranges are inclusive per file and reject invalid endpoints',()=>{
 const ps=[{id:'a1',file_id:'a',number:0},{id:'a2',file_id:'a',number:1},{id:'a3',file_id:'a',number:2},{id:'b1',file_id:'b',number:0}];
 assert.deepEqual(rangePages(ps,[{file_id:'a',start:2,end:3}]),[ps[1],ps[2]]);
 assert.deepEqual(rangePages(ps,[{file_id:'a',start:2,end:2},{file_id:'b',start:1,end:1}]),[ps[1],ps[3]]);
 for(const [start,end] of [[0,1],[3,2],[1,4],[1.5,2]])assert.throws(()=>rangePages(ps,[{file_id:'a',start,end}]));
});
test('select several files, none, all, and intersect chapter',()=>{
 const ps=[{file_id:'a',chapter_auto:'1'},{file_id:'b',chapter_auto:'1'},{file_id:'c',chapter_auto:'2'},{file_id:'c',chapter_auto:'1',chapter_manual:'3'}];
 assert.deepEqual(filterPages(ps,new Set(['a','c']),''),[ps[0],ps[2],ps[3]]);
 assert.deepEqual(filterPages(ps,new Set(),''),[]);
 assert.deepEqual(filterPages(ps,null,''),ps);
 assert.deepEqual(filterPages(ps,new Set(['a','c']),'1'),[ps[0]]);
});
test('numbers follow anchor ends and preserve note indices',()=>{
 const out=badgePositions([{boxes:[[.1,.3,.2,.35]]},{boxes:[]},{boxes:[[.1,.3,.2,.35],[.4,.5,.6,.55]]}]);
 assert.deepEqual(out,[{i:0,x:212,y:297},{i:2,x:612,y:497}]);
});
test('shared anchors separate and edge labels stay inside original',()=>{
 const out=badgePositions(Array.from({length:3},()=>({boxes:[[.9,0,1,.1]]})));
 assert.equal(new Set(out.map(p=>p.y)).size,3);
 assert.ok(out.every(p=>p.x>=12&&p.x<=988&&p.y>=12&&p.y<=988));
});
