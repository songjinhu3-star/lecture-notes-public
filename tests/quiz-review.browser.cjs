const {chromium}=require('playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const page=await browser.newPage();
  await page.route('https://quiz.test/',r=>r.fulfill({contentType:'text/html',body:'<!doctype html><div id="quiz"></div>'}));
  await page.goto('https://quiz.test/');await page.addScriptTag({path:'static/quiz-ui.js'});
  await page.evaluate(()=>{
   window.submitted=[];
   const q={question:'원문 문제',answer:'판단 유보',explanation:'정답을 확정하기 어렵습니다.',source_page_ids:['p'],format:'객관식',quiz:{id:'q',response_type:'single_choice',choices:[{id:'A',text:'가'},{id:'B',text:'나'}],answer_status:'review',attempts:[]}};
   QuizUI.render(document.querySelector('#quiz'),{job:{id:'test-review',status:'complete'},questions:[q],units:[{page_id:'p',file_name:'기출.pdf',number:0}],wanted:1,range:'기출',notice:e=>{throw Error(e)},api:async(url,body)=>{
    submitted.push(body);return {id:'a'+submitted.length,status:'graded',verdict:'review',feedback:'자동 채점에서 제외합니다.',answer:body.answer,created:Date.now()/1000};
   }});
  });
  assert.match(await page.locator('form').innerText(),/정답 검토 필요/);
  await page.locator('[data-unknown]').check();await page.locator('button[type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('.quiz-history')?.textContent.includes('채점 보류'));
  assert.match(await page.locator('.quiz-history').textContent(),/채점 보류/);
  assert.doesNotMatch(await page.locator('.quiz-history').textContent(),/복습 필요/);
  await page.locator('[data-mode]').selectOption('batch');
  assert.equal(await page.locator('.quiz-history').count(),1);
  await page.locator('[data-mode]').selectOption('immediate');
  assert.match(await page.locator('.quiz-history').textContent(),/채점 보류/);
  assert.equal(await page.evaluate(()=>submitted.length),1);
  console.log('PASS: review notice, preserved answers, withheld grading and mode history');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
