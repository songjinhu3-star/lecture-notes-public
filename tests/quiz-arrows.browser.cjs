const {chromium}=require('playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const page=await browser.newPage(),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.setContent('<input id="request"><div id="quiz"></div><dialog><button>닫기</button></dialog>');
  await page.addScriptTag({path:'static/quiz-ui.js'});
  await page.evaluate(()=>{
   const ctx={job:{id:'arrows',status:'complete'},wanted:3,range:'자료',units:[],notice:()=>{},api:()=>{throw Error('Navigation must not submit answers');},questions:[1,2,3].map(i=>({question:'문제 '+i,source_page_ids:[],quiz:{id:'q'+i,response_type:'text',choices:[],attempts:[]}}))};
   // Repeated refreshes must not register duplicate keyboard listeners.
   for(let i=0;i<3;i++)QuizUI.render(document.querySelector('#quiz'),ctx);
  });
  const current=()=>page.locator('.quiz-card').getAttribute('data-question');
  const blur=()=>page.evaluate(()=>document.activeElement.blur());
  await page.keyboard.press('ArrowLeft');assert.equal(await current(),'q1');
  await page.keyboard.press('ArrowRight');assert.equal(await current(),'q2');
  await page.locator('textarea').fill('saved draft');
  await page.keyboard.press('ArrowRight');assert.equal(await current(),'q2');
  await blur();await page.keyboard.press('ArrowRight');assert.equal(await current(),'q3');
  await page.keyboard.press('ArrowRight');assert.equal(await current(),'q3');
  await page.keyboard.press('ArrowLeft');assert.equal(await current(),'q2');
  assert.equal(await page.locator('textarea').inputValue(),'saved draft');
  await page.locator('#request').focus();await page.keyboard.press('ArrowLeft');assert.equal(await current(),'q2');
  await page.locator('[data-mode]').focus();await page.keyboard.press('ArrowLeft');assert.equal(await current(),'q2');
  await blur();await page.keyboard.press('Control+ArrowRight');assert.equal(await current(),'q2');
  await page.evaluate(()=>document.querySelector('dialog').showModal());
  await page.keyboard.press('ArrowRight');assert.equal(await current(),'q2');
  await page.evaluate(()=>document.querySelector('dialog').close());
  await page.evaluate(()=>document.querySelector('#quiz').hidden=true);
  await page.keyboard.press('ArrowRight');assert.equal(await current(),'q2');
  await page.evaluate(()=>document.querySelector('#quiz').hidden=false);
  await page.locator('[data-expand]').click();await page.keyboard.press('ArrowRight');assert.equal(await current(),'q3');
  await page.keyboard.press('ArrowLeft');assert.equal(await current(),'q2');
  assert.deepEqual(errors,[]);
  console.log('PASS arrow navigation, boundaries, drafts, input/select protection, modifiers, dialog, hidden tab and fullscreen');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
