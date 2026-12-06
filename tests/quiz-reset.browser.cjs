const {chromium}=require('playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:390,height:844}});
  await page.route('https://quiz.test/',r=>r.fulfill({contentType:'text/html',body:'<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><div id="quiz"></div>'}));
  async function mount(){
   await page.goto('https://quiz.test/');await page.addStyleTag({path:'static/style.css'});await page.addScriptTag({path:'static/quiz-ui.js'});
   await page.evaluate(()=>{
    window.sent=[];
    const quiz=(id,type,answer)=>({id,response_type:type,starred:true,choices:[{id:'A',text:'가'},{id:'B',text:'나'}],attempts:[{id:'old-'+id,status:'graded',verdict:'correct',answer,feedback:'이전 해설',created:1}]});
    window.ctx={job:{id:'reset-test',status:'complete'},wanted:2,range:'범위',units:[],notice:()=>{},questions:[
     {question:'첫 문제',answer:'가',explanation:'첫 해설',quiz:quiz('one','single_choice',['A'])},
     {question:'둘째 문제',answer:'답',explanation:'둘째 해설',quiz:quiz('two','text','이전 답')}],
     api:async(url,body)=>{sent.push(body);return {id:'new-'+sent.length,status:'graded',verdict:'correct',answer:body.answer,feedback:'새 해설',created:Date.now()/1000}}};
    QuizUI.render(document.querySelector('#quiz'),ctx);
   });
  }
  await mount();assert.equal(await page.locator('.answer').count(),1);
  await page.locator('[data-new-batch]').click();
  assert.equal(await page.locator('[data-mode]').inputValue(),'immediate');
  assert.equal(await page.locator('.answer').count(),0);assert.equal(await page.locator('input:checked').count(),0);
  assert.match(await page.locator('.quiz-history summary').innerText(),/1회/);
  assert.equal(await page.locator('[data-star]').getAttribute('aria-pressed'),'true');
  await page.locator('[data-next]').click();assert.equal(await page.locator('textarea').inputValue(),'');
  await mount();assert.equal(await page.locator('textarea').inputValue(),'');assert.equal(await page.locator('.answer').count(),0);
  await page.locator('[data-mode]').selectOption('batch');assert.equal(await page.locator('textarea').inputValue(),'');
  await page.locator('[data-mode]').selectOption('immediate');assert.equal(await page.locator('.answer').count(),0);
  await page.locator('[data-prev]').click();await page.locator('input[value=A]').check();await page.locator('button[type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('.quiz-history summary').textContent.includes('2회'));
  assert.equal(await page.evaluate(()=>sent.length),1);
  await page.locator('[data-mode]').selectOption('batch');await page.locator('[data-new-batch]').click();
  assert.equal(await page.locator('[data-mode]').inputValue(),'batch');assert.equal(await page.locator('input:checked').count(),0);
  await page.locator('[data-mode]').selectOption('immediate');assert.equal(await page.locator('.answer').count(),0);
  await page.locator('input[value=A]').check();await page.locator('button[type=submit]').click();
  await page.waitForFunction(()=>sent.length===2&&document.querySelector('.quiz-history summary').textContent.includes('3회'));
  assert.notEqual(...await page.evaluate(()=>sent.map(a=>a.request_id)));
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.locator('[data-expand]').click();await page.locator('[data-options]').click();
  assert.equal(await page.locator('[data-new-batch]').isVisible(),true);
  console.log('PASS reset in both modes, refresh, blank text/choices, preserved history/stars, fresh submissions, mobile/fullscreen');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
