const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync(require('node:path').join(__dirname,'../static/app.js'),'utf8');
function setup(){
 const elements=new Map(),document={querySelector(s){if(!elements.has(s))elements.set(s,{value:'',hidden:true,textContent:'',close(){}});return elements.get(s)}};
 const ctx=vm.createContext({document,window:{},QuizUI:{closeExpanded(){}},setTimeout(){},clearTimeout(){}});
 vm.runInContext(source.slice(0,source.indexOf('function files('))+source.slice(source.indexOf('async function start('),source.indexOf('async function chooseJob(')),ctx);
 vm.runInContext(`S.courses=[{id:'A',name:'화학'},{id:'B',name:'언어'}];refreshCourse=async()=>{S.detail={jobs:[]}};pageOptions=()=>{};chosen=()=>[{id:S.cid+'page'}];globalThis.chooseJob=async()=>{};`,ctx);
 return {run:code=>vm.runInContext(code,ctx),elements,ctx};
}
test('course switch restores only its own draft',async()=>{
 const {run,elements}=setup();await run("chooseCourse('A')");
 elements.get('#instruction').value='화학 요청';elements.get('#instruction').oninput();
 await run("chooseCourse('B')");assert.equal(elements.get('#instruction').value,'');
 elements.get('#instruction').value='언어 요청';elements.get('#instruction').oninput();
 await run("chooseCourse('A')");assert.equal(elements.get('#instruction').value,'화학 요청');
 run("showCourseRequest()");
 await run("chooseCourse('B')");assert.equal(elements.get('#instruction').value,'언어 요청');assert.equal(run('courseRequest(S.cid).draft'),elements.get('#instruction').value);
});
test('late acceptance clears originating course only, even with identical text',async()=>{
 const {run,elements,ctx}=setup();let resolve,sent;
 ctx.send=(path,body)=>{sent={path,body};return new Promise(r=>resolve=r)};run('api=send');
 await run("chooseCourse('A')");elements.get('#instruction').value='같은 요청';
 const pending=run("start('notes')");await run("chooseCourse('B')");
 elements.get('#instruction').value='같은 요청';elements.get('#instruction').oninput();
 resolve({id:'jobA',instruction:sent.body.instruction});await pending;
 assert.equal(sent.path,'/courses/A/jobs');assert.equal(sent.body.instruction,'같은 요청');
 assert.equal(elements.get('#instruction').value,'같은 요청');assert.equal(run('courseRequest(S.cid).draft'),elements.get('#instruction').value);
 await run("chooseCourse('A')");assert.equal(elements.get('#instruction').value,'');assert.equal(run("courseRequest('A').draft"),'');
});
test('failed submission preserves originating draft',async()=>{
 const {run,elements}=setup();await run("chooseCourse('A')");elements.get('#instruction').value='남겨둘 요청';
 run("api=async()=>{throw Error('실패')}");await assert.rejects(run("start('notes')"));
 await run("chooseCourse('B')");await run("chooseCourse('A')");assert.equal(elements.get('#instruction').value,'남겨둘 요청');
});

function revisionSetup(){
 const h=setup();vm.runInContext(source.slice(source.indexOf('let revisionTarget=null;')).split('// Keep file lists compact')[0],h.ctx);
 h.run("S.cid='A';S.detail={jobs:[]};chosen=()=>[{id:'p2'},{id:'foreign'}];revisionTarget={course:'A',id:'savedA',current:'p1',units:[{page_id:'p1'},{page_id:'p2'}]}");
 return h;
}

test('revision scope limits selected pages to the saved job and current course',()=>{
 const {run,elements}=revisionSetup();
 for(const [scope,expected] of [['current',['p1']],['selected',['p2']],['all',['p1','p2']]]){
  run(`$('#revision-scope').value='${scope}'`);
  assert.deepEqual(Array.from(run('revisionPages().map(u=>u.page_id)')),expected);
 }
 run("S.cid='B'");assert.equal(run('revisionPages().length'),0);
});

test('revision submission targets saved job and leaves another course draft intact',async()=>{
 const {run,elements,ctx}=revisionSetup();let resolve,sent;
 ctx.send=(path,body)=>{sent={path,body};return new Promise(r=>resolve=r)};run('api=send');
 run("$('#revision-scope').value='current';$('#revision-instruction').value='쉽게 설명'");
 const pending=elements.get('#revision-form').onsubmit({preventDefault(){}});
 // Handler launches safe() asynchronously; let the request start before changing courses.
 await Promise.resolve();await run("chooseCourse('B')");
 elements.get('#instruction').value='다른 과목 요청';elements.get('#instruction').oninput();
 resolve({id:'revisedA',instruction:'쉽게 설명'});await pending;await new Promise(r=>setImmediate(r));
 assert.equal(sent.path,'/courses/A/jobs/savedA/revise');assert.deepEqual(Array.from(sent.body.page_ids),['p1']);
 assert.equal(elements.get('#instruction').value,'다른 과목 요청');assert.equal(run("courseRequest('A').draft"),'');
});

test('request drafts are isolated by course and work kind',async()=>{
 const {run,elements}=setup();await run("chooseCourse('A')");
 run("courseRequest('A','notes').draft='필기 요청';courseRequest('A','summary').draft='요약 요청';courseRequest('A','examples').draft='예제 요청'");
 for(const [kind,text] of [['notes','필기 요청'],['summary','요약 요청'],['examples','예제 요청']]){
  run(`S.kind='${kind}';showCourseRequest()`);assert.equal(elements.get('#instruction').value,text);
  if(kind!=='notes')assert.equal(run('courseRequest(S.cid).draft'),elements.get('#instruction').value);
 }
 await run("chooseCourse('B')");assert.equal(elements.get('#instruction').value,'');
 await run("chooseCourse('A')");assert.equal(elements.get('#instruction').value,'예제 요청');
});

test('late acceptance does not clear or open another work tab',async()=>{
 const {run,elements,ctx}=setup();let resolve;ctx.send=()=>new Promise(r=>resolve=r);run('api=send');
 await run("chooseCourse('A')");elements.get('#instruction').value='필기 요청';const pending=run("start('notes')");
 run("S.kind='examples';courseRequest('A','examples').draft='예제 요청';showCourseRequest();globalThis.opened=false;chooseJob=async()=>{opened=true}");
 resolve({id:'job-notes',instruction:'필기 요청'});await pending;
 assert.equal(elements.get('#instruction').value,'예제 요청');assert.equal(run('opened'),false);
 assert.equal(run("courseRequest('A','notes').draft"),'');assert.equal(run("courseRequest('A','examples').draft"),'예제 요청');
});
