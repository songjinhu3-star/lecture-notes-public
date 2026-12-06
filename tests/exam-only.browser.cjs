const {chromium}=require('playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:900,height:1000}}),errors=[],sent=[];
 page.on('pageerror',e=>errors.push(e.message));
 const course={course:{id:'exam-course',name:'기출 전용 검증'},files:[{id:'e1',kind:'exam',name:'중간고사 기출.pdf',status:'ready'}],pages:[],jobs:[],exam_profile:{files:[],types:[]}};
 await page.route('**/api/**',async route=>{
  const req=route.request(),path=new URL(req.url()).pathname;let data={};
  if(path==='/api/courses')data=[course.course];
  else if(path==='/api/courses/exam-course')data=course;
  else if(path==='/api/courses/exam-course/jobs'){sent.push(req.postDataJSON());data={id:'example-job',kind:'examples',instruction:sent.at(-1).instruction,reused:false};}
  else if(path==='/api/jobs/example-job')data={job:{id:'example-job',kind:'examples',status:'queued',instruction:sent.at(-1).instruction,question_settings:sent.at(-1).question_settings},units:[],budget:{}};
  else if(path==='/api/settings')data={settings:{provider:'chatgpt'}};
  else if(path==='/api/chatgpt/status')data={accounts:[],can_connect_here:false,using_subscription:false};
  else if(path==='/api/auth/status')data={enabled:false,authenticated:true};
  await route.fulfill({json:data});
 });
 await page.goto('http://127.0.0.1:8765/');await page.locator('[data-work-kind=examples]').click();
 assert.equal(await page.locator('#run-examples').isEnabled(),true);
 await page.locator('#instruction').fill('기출만 보고 빠짐없이 원문 그대로 만들어줘');
 await page.locator('#run-examples').click();
 assert.equal(await page.locator('#question-source').count(),0);
 assert.equal(await page.locator('textarea#question-instruction-preview').count(),0);
 assert.match(await page.locator('#question-instruction-preview').innerText(),/기출만/);
 assert.equal(await page.locator('#question-count').inputValue(),'10');
 assert.equal(await page.locator('#confirm-questions').isEnabled(),true);
 assert.match(await page.locator('#question-scope-summary').innerText(),/요청 우선/);
 await page.screenshot({path:'output/exam-only-dialog.png'});
 await page.locator('#confirm-questions').click();await page.waitForFunction(()=>!document.querySelector('#questions-dialog').open);
 assert.equal(sent.length,1);assert.deepEqual(sent[0].page_ids,[]);assert.equal(sent[0].question_settings.count,10);assert.equal(sent[0].question_settings.source_mode,'exam');assert.equal(sent[0].base_job,undefined);
 assert.equal(await page.locator('#instruction').inputValue(),'');
 await page.locator('#instruction').fill('기출만 보고 20개만들어라');
 await page.locator('#run-examples').click();
 await page.locator('#confirm-questions').click();await page.waitForFunction(()=>!document.querySelector('#questions-dialog').open);
 assert.equal(sent[1].instruction,'기출만 보고 20개만들어라');assert.equal(sent[1].question_settings.count,10);assert.equal(sent[1].question_settings.request_priority,true);
 assert.deepEqual(errors,[]);console.log('PASS original dialog, default 10, request priority, exam-only without materials, submit and receipt');await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
