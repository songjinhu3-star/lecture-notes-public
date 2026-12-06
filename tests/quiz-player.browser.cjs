const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1280,height:900}}), errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>{window.unwantedScrolls=[];const original=Element.prototype.scrollIntoView;Element.prototype.scrollIntoView=function(...args){if(this.id==='viewer'||this.classList.contains('quiz-player'))window.unwantedScrolls.push(this.id||'quiz-player');return original.apply(this,args);};});
 const questions=[
 {question:'변수에 저장한 값은 무엇인가요?',answer:'정답 가',explanation:'설명 가',source_page_ids:['p1'],format:'객관식',quiz:{id:'q1',response_type:'single_choice',choices:[{id:'A',text:'가'},{id:'B',text:'나'}],attempts:[]}},
 {question:'핵심 개념을 쓰세요.',answer:'alpha',explanation:'설명 나',source_page_ids:['p1'],format:'서답형',quiz:{id:'q2',response_type:'text',choices:[],attempts:[]}},
 {question:'맞는 설명을 모두 고르세요.',answer:'가, 나',explanation:'설명 다',source_page_ids:['p1'],format:'복수 선택',quiz:{id:'q3',response_type:'multiple_choice',choices:[{id:'A',text:'가'},{id:'B',text:'나'}],attempts:[]}}
 ];
 const jobs=['notes','summary','examples'].map((kind,i)=>({id:kind,kind,status:'complete',created:1700000000+i,counts:[{status:'complete',n:1}],...(kind==='examples'?{question_settings:{mode:'recall',count:3}}:{})}));
 const unit={page_id:'p1',file_id:'f1',file_name:'검증 자료.pdf',number:0,title:'자료',status:'complete',notes:[],result:{questions}};
 const course={course:{id:'c1',name:'UI 검증 과목'},files:[{id:'f1',kind:'material',status:'ready',name:'검증 자료.pdf'}],pages:[{id:'p1',file_id:'f1',number:0,title:'자료',chapter_auto:'1장'}],jobs};
 const calls=[];
 const handleRoute=async route=>{
  const req=route.request(),url=new URL(req.url()),p=url.pathname;let data={};
  if(p==='/api/courses')data=[course.course];
  else if(p==='/api/courses/c1')data=course;
  else if(p==='/api/settings')data={settings:{provider:'chatgpt'}};
  else if(p==='/api/chatgpt/status')data={accounts:[],can_connect_here:false,using_subscription:false};
  else if(p==='/api/auth/status')data={enabled:false,authenticated:true};
  else if(p.endsWith('/star')){const q=questions.find(q=>q.quiz.id===p.split('/')[5]);q.quiz.starred=req.postDataJSON().starred;data={starred:q.quiz.starred};}
  else if(p.includes('/quiz/')){const b=req.postDataJSON(),qid=p.split('/')[5];calls.push(b);const q=questions.find(q=>q.quiz.id===qid);data={id:b.request_id,status:'graded',verdict:b.answer?.unknown?'incorrect':'correct',answer:b.answer,feedback:'채점 결과',method:'local',created:Date.now()/1000};q.quiz.attempts.push(data);}
  else if(p.startsWith('/api/jobs/')){const j=jobs.find(j=>j.id===p.split('/')[3]);data={job:j,units:[unit],request_count:0};}
  else if(p.includes('exam'))data={files:[],types:[]};
  await route.fulfill({json:data});
 };
 await page.route('**/api/**',handleRoute);
 await page.goto('http://127.0.0.1:8765/');
 await page.locator('#instruction').fill('필기만 용어를 쉽게');
 await page.locator('[data-work-kind=summary]').click();assert.equal(await page.locator('#instruction').inputValue(),'');
 await page.locator('#instruction').fill('요약만 핵심 위주');
 await page.locator('[data-work-kind=examples]').click();assert.equal(await page.locator('#instruction').inputValue(),'');
 await page.locator('#instruction').fill('문제 수와 유형은 알아서 정해줘');
 await page.locator('[data-work-kind=notes]').click();assert.equal(await page.locator('#instruction').inputValue(),'필기만 용어를 쉽게');
 await page.locator('[data-work-kind=summary]').click();assert.equal(await page.locator('#instruction').inputValue(),'요약만 핵심 위주');
 await page.locator('[data-work-kind=examples]').click();assert.equal(await page.locator('#instruction').inputValue(),'문제 수와 유형은 알아서 정해줘');
 assert.deepEqual(await page.evaluate(()=>window.unwantedScrolls),[]);
 await page.locator('[data-work-kind=examples]').click();
 await page.waitForSelector('.quiz-card');
 assert.equal(await page.locator('.quiz-card').count(),1);
 assert.equal(await page.locator('#saved-jobs [data-job]').count(),1);
 assert.match(await page.locator('#saved-jobs').innerText(),/암기/);
 await page.locator('[data-unknown]').check();await page.locator('.quiz-card button[type=submit]').click();await page.waitForSelector('.quiz-feedback');
 assert.deepEqual(calls[0].answer,{unknown:true});
 await page.locator('[data-mode]').selectOption('batch');
 assert.equal(await page.locator('.quiz-feedback').count(),0);assert.equal(await page.locator('.quiz-history').count(),1);
 await page.locator('[data-mode]').selectOption('immediate');assert.equal(await page.locator('.quiz-feedback').count(),1);assert.equal(await page.locator('[data-unknown]').isChecked(),true);
 await page.locator('[data-mode]').selectOption('batch');await page.locator('[data-new-batch]').click();
 await page.locator('[data-star]').click();await page.waitForFunction(()=>document.querySelector('[data-star]')?.getAttribute('aria-pressed')==='true');
 const other=await browser.newPage();await other.route('**/api/**',handleRoute);await other.goto('http://127.0.0.1:8765/');await other.locator('[data-work-kind=examples]').click();
 assert.equal(await other.locator('[data-star]').getAttribute('aria-pressed'),'true');assert.equal(await other.locator('.quiz-history').count(),1);
 await other.locator('[data-filter]').selectOption('starred');assert.equal(await other.locator('.quiz-player-head strong').innerText(),'1 / 1문제');await other.close();
 await page.locator('#answer-q1-0').check();await page.locator('[data-next]').click();
 await page.locator('.quiz-card textarea').fill('alpha');
 await page.locator('[data-mode]').selectOption('immediate');assert.equal(await page.locator('.quiz-card textarea').inputValue(),'alpha');
 await page.locator('[data-mode]').selectOption('batch');assert.equal(await page.locator('.quiz-card textarea').inputValue(),'alpha');
 await page.reload();await page.locator('[data-work-kind=examples]').click();
 assert.equal(await page.locator('.quiz-card textarea').inputValue(),'alpha');
 assert.equal(await page.locator('[data-mode]').inputValue(),'batch');
 await page.locator('[data-next]').click();await page.locator('[data-unknown]').check();
 assert.equal(calls.length,1);
 await page.locator('[data-prev]').click();assert.equal(await page.locator('.quiz-card textarea').inputValue(),'alpha');
 await page.locator('[data-finish]').click();await page.waitForSelector('.quiz-batch-summary');
 assert.equal(calls.length,4);assert.equal(await page.locator('.quiz-card').count(),1);assert.equal(await page.locator('.quiz-feedback').count(),1);
 await page.locator('[data-work-kind=notes]').click();assert.match(await page.locator('#saved-section h2').innerText(),/필기/);assert.equal(await page.locator('#saved-jobs [data-job]').count(),1);
 await page.locator('[data-work-kind=summary]').click();assert.match(await page.locator('#saved-section h2').innerText(),/요약/);assert.equal(await page.locator('#saved-jobs [data-job]').count(),1);
 await page.locator('[data-work-kind=examples]').click();await page.locator('[data-new-batch]').click();await page.locator('[data-finish]').click();assert.match(await page.locator('.quiz-player>[role=alert]').innerText(),/1번/);assert.equal(calls.length,4);
 const before=await page.evaluate(()=>({y:scrollY,top:document.querySelector('.quiz-stage').getBoundingClientRect().top,height:document.querySelector('.quiz-stage').getBoundingClientRect().height}));
 await page.locator('[data-next]').click();
 const after=await page.evaluate(()=>({y:scrollY,top:document.querySelector('.quiz-stage').getBoundingClientRect().top,height:document.querySelector('.quiz-stage').getBoundingClientRect().height}));
 assert.equal(after.height,before.height);assert.equal(after.y,before.y);
 await page.locator('[data-expand]').click();await page.screenshot({path:'output/quiz-player-desktop.png'});
 await page.setViewportSize({width:1280,height:800});await page.screenshot({path:'output/quiz-player-tablet.png'});
 await page.setViewportSize({width:390,height:844});await page.screenshot({path:'output/quiz-player-mobile.png'});
 assert.equal(await page.evaluate(()=>document.querySelector('.quiz-expanded').scrollWidth<=innerWidth),true); assert.equal(await page.locator('[data-next]').evaluate(e=>e.getBoundingClientRect().bottom<=innerHeight),true);
 assert.equal(await page.locator('.quiz-expanded').evaluate(e=>e.getBoundingClientRect().width),390);
 const mobileStage=await page.locator('.quiz-stage').boundingBox();assert.ok(mobileStage.height>500);
 await page.locator('.quiz-card textarea').focus();await page.setViewportSize({width:390,height:480});
 await page.waitForFunction(()=>Math.abs(document.querySelector('.quiz-expanded').getBoundingClientRect().height-(visualViewport?.height||innerHeight))<1);
 assert.equal(await page.locator('.quiz-expanded').evaluate(e=>e.getBoundingClientRect().top),0);assert.equal(await page.locator('[data-next]').evaluate(e=>e.getBoundingClientRect().bottom<=innerHeight),true);
 await page.locator('[data-next]').click();assert.equal(await page.locator('.quiz-expanded').evaluate(e=>e.getBoundingClientRect().top),0);
 await page.keyboard.press('Escape');assert.equal(await page.locator('.quiz-expanded').count(),0);
 assert.deepEqual(errors,[]);assert.deepEqual(await page.evaluate(()=>window.unwantedScrolls),[]);
 console.log('PASS: stars across clients, mode and draft preservation, fixed scroll position, fullscreen keyboard viewport,  tabs, one-card navigation, unknown, immediate grading, batch hidden answers, draft reload, final grading, missing-answer check, mobile width');
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});



