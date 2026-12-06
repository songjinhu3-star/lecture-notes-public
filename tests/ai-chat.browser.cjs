const {chromium}=require('playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:900}}),errors=[],sent=[],history={c1:[],c2:[]};
  page.on('pageerror',e=>errors.push(e.message));
  const jobs=[],mutations=[],pendingFiles={c1:[],c2:[]};let attachmentCounter=0;const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j4WQAAAAASUVORK5CYII=','base64');
  const courses=[{id:'c1',name:'프로그래밍'},{id:'c2',name:'화학'}];
  await page.route('**/api/**',async route=>{
   const req=route.request(),p=new URL(req.url()).pathname;let data={};if(req.method()==='POST')mutations.push(p);
   if(p.endsWith('/ai-chat/attachments')){
    const cid=p.split('/')[3],raw=req.postDataBuffer().toString('latin1');
    if(raw.includes('bad.exe')){await route.fulfill({status:400,json:{detail:'지원하지 않는 형식'}});return;}
    const isImage=raw.includes('.png');data={id:'attachment-'+(++attachmentCounter),name:isImage?'screenshot.png':'code.txt',kind:isImage?'image':'document',image_count:isImage?1:0,size:20,notice:''};pendingFiles[cid].push(data);
   }else if(p.includes('/ai-chat/attachments/')&&p.endsWith('/remove')){const cid=p.split('/')[3],id=p.split('/')[6];pendingFiles[cid]=pendingFiles[cid].filter(a=>a.id!==id);data={ok:true};}
   else if(p.includes('/ai-chat/attachments/')){await route.fulfill({contentType:'image/png',body:png});return;}
   else if(p==='/api/ai-chat/models')data={models:[{model:'model-a',displayName:'Model A',defaultReasoningEffort:'low',supportedReasoningEfforts:[{reasoningEffort:'low'},{reasoningEffort:'high'}],isDefault:true},{model:'model-b',displayName:'Model B',defaultReasoningEffort:'medium',supportedReasoningEfforts:[{reasoningEffort:'medium'}]}]};
   else if(p.endsWith('/ai-chat/settings'))data=req.postDataJSON();
   else if(p==='/api/courses')data=courses;
   else if(/^\/api\/courses\/c[12]$/.test(p))data={course:courses.find(c=>p.endsWith(c.id)),files:[],pages:[],jobs,exam_profile:{files:[],types:[]}};
   else if(p.endsWith('/ai-chat')){
    const cid=p.split('/')[3];
    if(req.method()==='POST'){const body=req.postDataJSON();sent.push(body);history[cid].push({id:'m'+sent.length,question:body.question,request_id:body.request_id,status:'running',context_meta:{},created:1,attachments:pendingFiles[cid].filter(a=>(body.attachment_ids||[]).includes(a.id))});pendingFiles[cid]=pendingFiles[cid].filter(a=>!(body.attachment_ids||[]).includes(a.id));data={id:'m'+sent.length};}
    else data={messages:history[cid],cli_available:true,attachments_enabled:true,pending_attachments:pendingFiles[cid],preferences:{model:'model-a',reasoning_effort:'low'}};
   }else if(p.endsWith('/cancel')){const cid=p.split('/')[3];history[cid].at(-1).status='interrupted';history[cid].at(-1).error='중지했습니다.';data={ok:true};}
   else if(p==='/api/jobs/generated')data={job:jobs[0],units:[],budget:{}};
   else if(p==='/api/files/test-file/deletion-impact')data={file:{id:'test-file',name:'test.pdf'},policy:'삭제 확인',common_policy:'원본 삭제',jobs:[],active_jobs:[]};
   else if(p==='/api/settings')data={settings:{provider:'chatgpt'}};
   else if(p==='/api/chatgpt/status')data={accounts:[],can_connect_here:false};
   else if(p==='/api/auth/status')data={enabled:false,authenticated:true};
   await route.fulfill({json:data});
  });
  await page.goto('http://127.0.0.1:8765/');await page.locator('#open-ai-chat').click();
  assert.match(await page.locator('#ai-chat-title').innerText(),/프로그래밍/);
  assert.equal(await page.locator('.ai-screen-label').isVisible(),false);
  assert.equal(await page.locator('#ai-chat-screen-label').count(),0);
  assert.equal(await page.locator('.app-topbar #open-ai-chat').count(),1);
  await page.waitForFunction(()=>!document.querySelector('#ai-chat-model').disabled);
  await page.locator('#ai-chat-model').selectOption('model-b');
  assert.equal(await page.locator('#ai-chat-effort').inputValue(),'medium');
  const panelBox=await page.locator('#ai-chat-panel').boundingBox(),mainBox=await page.locator('main').boundingBox();
  assert.ok(mainBox.x+mainBox.width<=panelBox.x+1);
  await page.locator('#instruction').fill('자료 화면도 조작 가능');
  await page.evaluate(bytes=>{const dt=new DataTransfer();dt.items.add(new File([Uint8Array.from(bytes)],'screenshot.png',{type:'image/png'}));document.querySelector('#ai-chat-input').dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}));},Array.from(png));
  await page.waitForFunction(()=>document.querySelectorAll('#ai-chat-pending-files .ai-attachment').length===1&&!document.querySelector('#ai-chat-send').disabled);
  await page.locator('#ai-chat-files').setInputFiles({name:'code.txt',mimeType:'text/plain',buffer:Buffer.from('hello')});
  await page.waitForFunction(()=>document.querySelectorAll('#ai-chat-pending-files .ai-attachment').length===2&&!document.querySelector('#ai-chat-send').disabled);
  await page.locator('[data-remove-attachment="attachment-2"]').click();
  await page.waitForFunction(()=>document.querySelectorAll('#ai-chat-pending-files .ai-attachment').length===1);
  await page.locator('#ai-chat-files').setInputFiles({name:'bad.exe',mimeType:'application/octet-stream',buffer:Buffer.from('bad')});
  await page.waitForFunction(()=>document.querySelector('#ai-chat-error').textContent.includes('지원하지'));
  assert.equal(await page.locator('#ai-chat-pending-files img').count(),1);
  await page.locator('#ai-chat-input').fill('줄바꿈');await page.locator('#ai-chat-input').press('Shift+Enter');
  assert.equal(await page.locator('#ai-chat-input').inputValue(),'줄바꿈\n');assert.equal(sent.length,0);
  await page.locator('#ai-chat-input').evaluate(el=>{el.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true,cancelable:true}));el.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',keyCode:229,bubbles:true,cancelable:true}));});
  assert.equal(sent.length,0);
  await page.locator('#ai-chat-input').fill('내가 틀린 문제를 설명해 줘');await page.locator('#ai-chat-input').press('Enter');
  await page.waitForFunction(()=>document.querySelector('#ai-chat-input').value==='');
  assert.equal(sent.length,1);assert.deepEqual(sent[0].attachment_ids,['attachment-1']);assert.equal(await page.locator('#ai-chat-pending-files .ai-attachment').count(),0);assert.equal(sent[0].model,'model-b');assert.equal(sent[0].reasoning_effort,'medium');assert.deepEqual(sent[0].screen,{});
  assert.equal(await page.locator('#ai-chat-send').isDisabled(),true);
  await page.locator('[data-chat-cancel]').click();await page.waitForFunction(()=>!document.querySelector('#ai-chat-send').disabled);
  await page.locator('#ai-chat-input').fill('프로그래밍 초안');await page.locator('#ai-chat-close').click();
  await page.locator('[data-course=c2]').click();await page.locator('#open-ai-chat').click();
  assert.equal(await page.locator('#ai-chat-input').inputValue(),'');assert.equal(await page.locator('.ai-chat-turn').count(),0);
  await page.locator('#ai-chat-close').click();await page.locator('[data-course=c1]').click();await page.locator('#open-ai-chat').click();
  assert.equal(await page.locator('#ai-chat-input').inputValue(),'프로그래밍 초안');await page.locator('.ai-chat-turn').waitFor();assert.equal(await page.locator('.ai-chat-turn').count(),1);
  history.c1[0]={...history.c1[0],status:'complete',answer:'<script>안전한 텍스트</script>\n반복문 조건을 다시 확인해 보세요.',context_meta:{course:'프로그래밍',file_count:3,wrong_count:2,sources:['반복문.pdf · 4쪽'],screen:'현재 문제'}};
  await page.waitForFunction(()=>document.querySelector('.ai-chat-assistant').textContent.includes('반복문 조건'));
  assert.equal(await page.locator('.ai-chat-assistant script').count(),0);
  await page.screenshot({path:'output/ai-chat-desktop.png'});
  await page.setViewportSize({width:390,height:844});await page.screenshot({path:'output/ai-chat-mobile.png'});
  assert.equal(await page.locator('#ai-chat-panel').evaluate(el=>el.scrollWidth<=el.clientWidth),true);
  assert.ok((await page.locator('#ai-chat-send').boundingBox()).y<844);
  await page.locator('#ai-chat-close').click();
  await page.evaluate(()=>{
   S.job={job:{id:'visible-job',kind:'examples'},units:[]};
   document.querySelector('#viewer').hidden=false;
   document.querySelector('#question-results').hidden=false;
   document.querySelector('#question-results').innerHTML='<article class="quiz-card" data-question="visible-question">현재 문제</article>';
  });
  await page.locator('#open-ai-chat').click();
  assert.equal(await page.locator('#ai-chat-screen').isChecked(),true);
  assert.equal(await page.locator('.ai-screen-label').isVisible(),true);
  assert.match(await page.locator('.ai-screen-label').innerText(),/페이지도 함께 보기/);
  await page.evaluate(()=>document.querySelector('.quiz-card').dataset.question='next-question');
  await page.locator('#ai-chat-input').fill('지금 이 문제 설명해 줘');await page.locator('#ai-chat-send').click();
  await page.waitForFunction(()=>document.querySelector('#ai-chat-input').value==='');
  assert.equal(sent.at(-1).screen.job_id,'visible-job');assert.equal(sent.at(-1).screen.question_id,'next-question');
  await page.setViewportSize({width:1440,height:900});
  await page.locator('[data-course=c2]').click();
  await page.waitForFunction(()=>document.querySelector('#ai-chat-title').textContent.includes('화학'));
  assert.equal(await page.locator('#ai-chat-panel').isVisible(),true);
  assert.equal(await page.locator('#ai-chat-input').inputValue(),'');
  await page.locator('#ai-chat-input').fill('문제 3개 만들어줘');await page.locator('#ai-chat-send').click();
  await page.waitForFunction(()=>document.querySelector('#ai-chat-input').value==='');
  jobs.push({id:'generated',kind:'examples',status:'queued',counts:[]});
  history.c2[0]={...history.c2[0],status:'complete',answer:'생성 요청',actions:[{id:'create-action',title:'예제 생성',status:'complete',job_status:'queued',result:{type:'open_job',job_id:'generated',page:1,message:'접수 완료'}}]};
  await page.waitForFunction(()=>S.jobId==='generated'&&S.kind==='examples');
  assert.equal(await page.locator('[data-chat-action="create-action"]').count(),1);
  await page.locator('[data-work-kind="notes"]').click();
  await page.waitForTimeout(1300);assert.equal(await page.evaluate(()=>S.kind),'notes');
  await page.locator('[data-chat-action="create-action"]').click();await page.waitForFunction(()=>S.jobId==='generated');
  history.c2[0].actions.push({id:'delete-action',title:'test.pdf 삭제 확인',status:'confirmation',result:{type:'delete_file',file_id:'test-file'}});
  await page.locator('[data-chat-action="delete-action"]').waitFor();
  assert.equal(await page.locator('#delete-dialog').isVisible(),false);
  await page.locator('[data-chat-action="delete-action"]').click();await page.locator('#delete-dialog').waitFor({state:'visible'});assert.equal(await page.locator('#delete-dialog').isVisible(),true);
  assert.ok(!mutations.some(p=>p.endsWith('/delete')));
  await page.locator('[data-close="delete-dialog"]').first().click();
  await page.evaluate(bytes=>{const dt=new DataTransfer();dt.items.add(new File([Uint8Array.from(bytes)],'screenshot.png',{type:'image/png'}));document.querySelector('#ai-chat-panel').dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));},Array.from(png));
  await page.waitForFunction(()=>document.querySelectorAll('#ai-chat-pending-files .ai-attachment').length===1&&!document.querySelector('#ai-chat-send').disabled);
  await page.locator('#ai-chat-input').fill('');await page.locator('#ai-chat-send').click();
  await page.waitForFunction(()=>document.querySelectorAll('#ai-chat-pending-files .ai-attachment').length===0);
  assert.equal(sent.at(-1).question,'');assert.equal(sent.at(-1).attachment_ids.length,1);
  assert.deepEqual(errors,[]);console.log('PASS AI chat send, cancel, course drafts/history, escaped replies and mobile layout');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
