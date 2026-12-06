(function(){
 'use strict';
 const panel=$('#ai-chat-panel'),list=$('#ai-chat-messages'),input=$('#ai-chat-input'),error=$('#ai-chat-error'),modelSelect=$('#ai-chat-model'),effortSelect=$('#ai-chat-effort');
 let course=null,sending=false,active=false,signature='',loading=null,models=[],preference=null,modelsLoading=false,settingsSaving=0;
 let settingsWrites=Promise.resolve();
 const ownRequests=new Set(),appliedActions=new Set(),actionRows=new Map();let navigating=false;
 const pendingFiles=new Map(),uploadCounts=new Map();let attachmentsEnabled=false,attachmentVersion=0;
 const fileList=cid=>pendingFiles.get(cid)||[];
 const fileURL=(cid,id)=>'/api/courses/'+encodeURIComponent(cid)+'/ai-chat/attachments/'+encodeURIComponent(id);
 function attachmentHTML(a,cid,removable=false){const url=fileURL(cid,a.id);return `<div class="ai-attachment">${a.image_count?`<a href="${url}?preview=true" target="_blank" rel="noopener"><img src="${url}?preview=true" alt="${h(a.name)} 미리보기"></a>`:''}<a href="${url}" title="${h(a.notice||'원본 다운로드')}" download>${h(a.name)}<small>${Math.max(1,Math.round(a.size/1024)).toLocaleString()} KB${a.notice?' · '+h(a.notice):''}</small></a>${removable?`<button type="button" data-remove-attachment="${h(a.id)}" aria-label="${h(a.name)} 첨부 제거" ${sending||uploadCounts.get(cid)?'disabled':''}>×</button>`:''}</div>`;}
 function renderAttachments(){
  $('#ai-chat-attachments').hidden=!attachmentsEnabled;
  $('#ai-chat-pending-files').innerHTML=fileList(course).map(a=>attachmentHTML(a,course,true)).join('');
  $('#ai-chat-upload-state').textContent=uploadCounts.get(course)?'파일을 준비하고 있어요…':'';
  $('#ai-chat-attach').disabled=sending||!!uploadCounts.get(course)||fileList(course).length>=5;
 }
 async function uploadFiles(files){
  if(!attachmentsEnabled||!course||sending)return;
  const cid=course,selected=Array.from(files);if(!selected.length)return;
  if(fileList(cid).length+(uploadCounts.get(cid)||0)+selected.length>5){error.textContent='파일은 한 번에 5개까지 첨부할 수 있습니다.';return;}
  uploadCounts.set(cid,(uploadCounts.get(cid)||0)+selected.length);attachmentVersion++;renderAttachments();updateControls();error.textContent='';
  for(const file of selected){
   try{
    if(file.size>20*1024*1024)throw Error(file.name+': 파일당 20MB까지 첨부할 수 있습니다.');
    const form=new FormData();form.append('file',file);
    const a=await api('/courses/'+cid+'/ai-chat/attachments',form);
    pendingFiles.set(cid,[...fileList(cid).filter(x=>x.id!==a.id),a]);draft(cid).id=null;save(cid);
   }catch(e){if(course===cid)error.textContent=e.message;}
   finally{uploadCounts.set(cid,Math.max(0,(uploadCounts.get(cid)||0)-1));attachmentVersion++;if(course===cid){renderAttachments();updateControls();}}
  }
 }
 $('#ai-chat-attach').onclick=()=>$('#ai-chat-files').click();
 $('#ai-chat-files').onchange=e=>{const files=Array.from(e.target.files);e.target.value='';uploadFiles(files);};
 panel.addEventListener('paste',e=>{if(!attachmentsEnabled)return;const files=Array.from(e.clipboardData?.items||[]).filter(i=>i.kind==='file').map(i=>i.getAsFile()).filter(Boolean);if(files.length){e.preventDefault();uploadFiles(files);}});
 panel.addEventListener('dragover',e=>{if(attachmentsEnabled&&Array.from(e.dataTransfer?.types||[]).includes('Files')){e.preventDefault();panel.classList.add('drag-over');}});
 panel.addEventListener('dragleave',e=>{if(!panel.contains(e.relatedTarget))panel.classList.remove('drag-over');});
 panel.addEventListener('drop',e=>{panel.classList.remove('drag-over');if(attachmentsEnabled&&e.dataTransfer?.files.length){e.preventDefault();uploadFiles(e.dataTransfer.files);}});
 $('#ai-chat-pending-files').onclick=async e=>{
  const b=e.target.closest('[data-remove-attachment]');if(!b||sending)return;const cid=course,id=b.dataset.removeAttachment;
  b.disabled=true;attachmentVersion++;
  try{await api('/courses/'+cid+'/ai-chat/attachments/'+id+'/remove',{});pendingFiles.set(cid,fileList(cid).filter(a=>a.id!==id));draft(cid).id=null;save(cid);}
  catch(e){if(cid===course)error.textContent=e.message;}
  finally{attachmentVersion++;if(cid===course){renderAttachments();updateControls();}}
 };
 const efforts={none:'없음',minimal:'최소',low:'가볍게',medium:'보통',high:'깊게',xhigh:'아주 깊게',max:'최대',ultra:'Ultra'};
 const drafts=new Map(),prefix='notes-ai-chat-draft:';
 function draft(cid){if(!drafts.has(cid)){let saved={text:'',id:null};try{saved=JSON.parse(localStorage.getItem(prefix+cid)||'null')||saved;}catch{}drafts.set(cid,saved);}return drafts.get(cid);}
 function save(cid){try{localStorage.setItem(prefix+cid,JSON.stringify(draft(cid)));}catch{}}
 function updateControls(){input.disabled=sending;$('#ai-chat-send').disabled=sending||active||!!uploadCounts.get(course)||!modelSelect.value||!effortSelect.value||modelsLoading||!preference;$('#ai-chat-state').textContent=active?'답변 작성 중 · 패널을 닫아도 계속됩니다.':'Codex · ChatGPT 구독';$('#ai-chat-attach').disabled=sending||!!uploadCounts.get(course)||fileList(course).length>=5;}
 function answerHTML(text){return String(text).split(/(```[\s\S]*?```)/g).map(part=>part.startsWith('```')?'<pre><code>'+h(part.replace(/^```[^\n]*\n?/,'').replace(/```$/,''))+'</code></pre>':h(part).replace(/`([^`\n]+)`/g,'<code>$1</code>').replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>')).join('');}
 function fillEfforts(value){
  const model=models.find(m=>m.model===modelSelect.value);effortSelect.innerHTML=(model?.supportedReasoningEfforts||[]).map(e=>`<option value="${h(e.reasoningEffort)}">${h(efforts[e.reasoningEffort]||e.reasoningEffort)}</option>`).join('');
  effortSelect.value=[...effortSelect.options].some(o=>o.value===value)?value:model?.defaultReasoningEffort;effortSelect.disabled=!model;
 }
 function applyPreferences(){
  if(!models.length||!preference)return;
  modelSelect.innerHTML=models.map(m=>`<option value="${h(m.model)}">${h(m.displayName||m.model)}</option>`).join('');
  modelSelect.value=models.some(m=>m.model===preference.model)?preference.model:(models.find(m=>m.isDefault)||models[0]).model;
  modelSelect.disabled=false;fillEfforts(preference.reasoning_effort);updateControls();
  $('#ai-chat-model-state').textContent='다음 질문에 적용 · 이 과목의 AI 대화 설정';
 }
 async function loadModels(){
  if(modelsLoading)return;modelsLoading=true;updateControls();
  try{models=(await api('/ai-chat/models')).models||[];applyPreferences();}
  catch(e){error.textContent=e.message;$('#ai-chat-model-state').textContent='↻ 버튼으로 모델 목록을 다시 불러오세요.';}
  finally{modelsLoading=false;updateControls();}
 }
 async function saveSettings(){
  const cid=course,version=++settingsSaving;preference={model:modelSelect.value,reasoning_effort:effortSelect.value};updateControls();
  $('#ai-chat-model-state').textContent='설정 저장 중…';
  const selected={...preference};
  try{settingsWrites=settingsWrites.catch(()=>{}).then(()=>api('/courses/'+cid+'/ai-chat/settings',selected));await settingsWrites;if(cid===course&&version===settingsSaving)$('#ai-chat-model-state').textContent='저장됨 · 다음 질문부터 적용';}
  catch(e){if(cid===course&&version===settingsSaving){error.textContent=e.message;$('#ai-chat-model-state').textContent='설정 저장 실패 · 질문 전송 시 선택한 설정으로 다시 확인합니다.';}}
 }
 modelSelect.onchange=()=>{fillEfforts();safe(saveSettings);};effortSelect.onchange=()=>safe(saveSettings);$('#ai-chat-model-retry').onclick=loadModels;
 function screenNow(){
  const selected_text=String(window.getSelection()||'').slice(0,3000);
  if(!S.job||$('#viewer').hidden||S.job.job.kind!=='examples'||$('#question-results').hidden)return {};
  const job=S.job.job;
  const question=$('#question-results .quiz-card');
  return question?.getClientRects().length?{job_id:job.id,question_id:question.dataset.question,selected_text}:{};
 }
 function updateScreen(){
  const screen=screenNow(),hasScreen=!!screen.question_id;
  $('#ai-chat-screen').disabled=!hasScreen;
  $('.ai-screen-label').hidden=!hasScreen;
  $('#ai-chat-title').textContent=(S.detail?.course?.name||S.courses?.find(c=>c.id===course)?.name||'이 과목')+' · AI 대화';
 }
 function actionHTML(a){
  actionRows.set(a.id,a);
  const states={pending:'대기 중',executing:'실행 중',complete:'접수됨',confirmation:'확인 필요',failed:'실행 실패',cancelled:'취소됨',interrupted:'실행 확인 필요'};
  const r=a.result,canOpen=r&&['open_job','open_file','show_tab','delete_job','delete_file'].includes(r.type)&&a.job_status!=='deleted';
  const progress=a.progress?.total!=null?` · ${a.progress.done}/${a.progress.total}문항`:'';
  return `<div class="ai-chat-action"><strong>${h(a.title)}</strong><span>${h(a.job_status?label(a.job_status):states[a.status]||a.status)}${h(progress)}</span>${a.error?`<p>${h(a.error)}</p>`:''}${r?.message?`<p>${h(r.message)}</p>`:''}${r?.model?`<small>생성 모델: ${h(r.model)}</small>`:''}${canOpen?`<button type="button" data-chat-action="${h(a.id)}">${a.status==='confirmation'?'삭제 내용 확인':r.type==='open_job'?'작업 열기':'열기'}</button>`:''}</div>`;
 }
 async function navigateAction(a){
  const cid=course,r=a.result;if(!r||cid!==S.cid)return;
  await refreshCourse(true);if(cid!==S.cid)return;
  if(r.type==='show_tab')await chooseWorkKind(r.kind);
  else if(r.type==='open_job'){
   if(!S.detail.jobs.some(j=>j.id===r.job_id))throw Error('작업이 삭제되었거나 찾을 수 없습니다.');
   await chooseJob(r.job_id);if(cid!==S.cid||S.jobId!==r.job_id)return;
   if(r.page>1&&S.job.job.kind!=='examples'){S.page=Math.min(r.page-1,S.job.units.length-1);viewer();}
   $('#viewer').scrollIntoView({block:'start'});
  }else if(r.type==='open_file'){
   const file=S.detail.files.find(f=>f.id===r.file_id);if(!file)throw Error('자료를 찾을 수 없습니다.');
   $('#ai-file-title').textContent=file.name;const url='/api/files/'+encodeURIComponent(r.file_id)+'/open';
   $('#ai-file-frame').src=url;$('#ai-file-original').href=url;$('#ai-file-dialog').showModal();
  }else if(r.type==='delete_job')await openJobDelete(r.job_id);
  else if(r.type==='delete_file')await openDelete(r.file_id);
 }
 async function applyNewActions(messages){
  if(navigating)return;
  const cid=course;
  for(const m of messages){
   if(!ownRequests.has(m.request_id))continue;
   for(const a of m.actions||[]){
    if(course!==cid||S.cid!==cid)return;
    if(a.status!=='complete'||!a.result||a.result.chapter||appliedActions.has(a.id))continue;
    appliedActions.add(a.id);navigating=true;
    try{await navigateAction(a);}catch(e){error.textContent=e.message;}finally{navigating=false;}
   }
  }
 }
 async function refresh(){
  if(!course||loading===course)return;const cid=course,attachmentRead=attachmentVersion;loading=cid;
  try{
   const data=await api('/courses/'+cid+'/ai-chat');if(course!==cid)return;
   attachmentsEnabled=!!data.attachments_enabled;
   if(attachmentRead===attachmentVersion&&!uploadCounts.get(cid)&&!sending)pendingFiles.set(cid,data.pending_attachments||[]);
   renderAttachments();
   if(!preference){preference=data.preferences||{};applyPreferences();}
   active=data.messages.some(m=>['queued','running','cancelling'].includes(m.status));updateControls();
   if(!data.cli_available)$('#ai-chat-state').textContent='서버 PC에서 Codex CLI 연결을 확인해 주세요.';
   const next=JSON.stringify(data.messages);if(signature===next)return;signature=next;
   const bottom=list.scrollHeight-list.scrollTop-list.clientHeight<70||!list.children.length;
   list.innerHTML=data.messages.length?data.messages.map(m=>{
    const meta=m.context_meta||{},pending=['queued','running','cancelling'].includes(m.status);
    return `<article class="ai-chat-turn"><div class="ai-chat-user"><strong>나</strong><div>${h(m.question)}</div><div class="ai-attachment-list">${(m.attachments||[]).map(a=>attachmentHTML(a,cid)).join('')}</div></div><div class="ai-chat-assistant"><strong>${h(m.model||'AI')}${m.reasoning_effort?' · '+h(efforts[m.reasoning_effort]||m.reasoning_effort):''}</strong><div>${m.answer?answerHTML(m.answer):h(m.error||(m.status==='queued'?'답변 대기 중…':m.status==='running'?'자료와 풀이 기록을 읽고 답변을 작성하고 있어요…':m.status==='cancelling'?'중지 중…':'중지된 질문'))}</div>${pending?`<button type="button" data-chat-cancel="${h(m.id)}" ${m.status==='cancelling'?'disabled':''}>답변 중지</button>`:''}${meta.file_count!==undefined?`<details><summary>참고한 앱 정보</summary><p>${h(meta.course)} · 자료 목록 ${meta.file_count}개 · 과거 오답 ${meta.wrong_count}문제${meta.screen?' · 현재 화면 포함':''}</p>${meta.wrong_shown!==undefined?`<p>전달한 오답 기록 ${h(meta.wrong_shown)}/${h(meta.wrong_count)}개 · 현재 오답 ${h(meta.current_wrong_count)}개 · 별표 ${h(meta.starred_shown)}/${h(meta.starred_count)}개</p>`:''}${meta.image?'<p>현재 원본 페이지 이미지도 함께 전달했습니다.</p>':''}<p>기본 자료는 관련 부분을 발췌했습니다.</p><ul>${(meta.sources||[]).map(s=>`<li>${h(s)}</li>`).join('')}</ul>${meta.file_reads?.length?`<strong>직접 읽은 파일</strong><ul>${meta.file_reads.map(r=>`<li>${h(r.name)} · ${r.operation==='search_file'?'검색: '+h(r.query):h(r.start)+(r.end!==r.start?'~'+h(r.end):'')+h(r.unit||'쪽/구간')}${r.status==='failed'?' · '+h(r.error):r.operation==='search_file'?' · '+h((r.numbers||[]).join(', ')||'일치 없음')+(r.numbers?.length?h(r.unit):''):''}</li>`).join('')}</ul>`:''}</details>`:''}${(m.actions||[]).map(actionHTML).join('')}${m.usage?`<small>입력 ${Number(m.usage.input_tokens||0).toLocaleString()} · 출력 ${Number(m.usage.output_tokens||0).toLocaleString()} 토큰</small>`:''}</div></article>`;
   }).join(''):'<p class="ai-chat-empty">“어떤 강의자료가 있어?”<br>“내가 틀린 문제의 공통점을 알려 줘.”<br>“지금 보고 있는 부분을 쉽게 설명해 줘.”</p>';
   if(bottom)list.scrollTop=list.scrollHeight;
   await applyNewActions(data.messages);
  }catch(e){if(course===cid)error.textContent=e.message;}finally{if(loading===cid)loading=null;}
 }
 async function open(){
  if(!S.cid)return;
  course=S.cid;signature='';list.innerHTML='';error.textContent='';active=false;preference=null;modelSelect.disabled=true;effortSelect.disabled=true;
  input.value=draft(course).text||'';$('#ai-chat-title').textContent=(S.detail?.course?.name||'이 과목')+' · AI 대화';
  panel.hidden=false;document.body.classList.add('chat-open');$('#open-ai-chat').setAttribute('aria-expanded','true');
  $('#open-ai-chat').setAttribute('aria-label','Codex 대화 닫기');
  renderAttachments();updateScreen();updateControls();if(!models.length)loadModels();await refresh();
 }
 function close(){panel.hidden=true;document.body.classList.remove('chat-open');$('#open-ai-chat').setAttribute('aria-expanded','false');$('#open-ai-chat').setAttribute('aria-label','Codex 대화 열기');}
 $('#open-ai-chat').onclick=()=>panel.hidden?safe(open):close();
 $('#ai-chat-close').onclick=close;
 window.StudyChatUI={courseChanged(){$('#open-ai-chat').disabled=!S.cid;if(!panel.hidden){if(S.cid)safe(open);else close();}}};
 $('#open-ai-chat').disabled=!S.cid;
 input.oninput=()=>{const d=draft(course);d.text=input.value;d.id=null;save(course);};
 input.title='Enter로 전송 · Shift+Enter로 줄바꿈';
 input.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();e.stopPropagation();if(!e.repeat&&!sending&&!active)$('#ai-chat-form').requestSubmit();}};
 $('#ai-chat-form').onsubmit=async e=>{
  e.preventDefault();if($('#ai-chat-send').disabled||(!input.value.trim()&&!fileList(course).length))return;
  const cid=course,d=draft(cid),raw=input.value;d.text=raw;d.id=d.id||crypto.randomUUID();save(cid);
  const attachment_ids=fileList(cid).map(a=>a.id);
  ownRequests.add(d.id);
  sending=true;attachmentVersion++;error.textContent='';renderAttachments();updateControls();
  try{
   await api('/courses/'+cid+'/ai-chat',{question:raw,request_id:d.id,attachment_ids,screen:$('#ai-chat-screen').checked?screenNow():{},view:S.job&&!$('#viewer').hidden?{job_id:S.job.job.id,page:S.page+1}:null,model:modelSelect.value,reasoning_effort:effortSelect.value});
   pendingFiles.set(cid,fileList(cid).filter(a=>!attachment_ids.includes(a.id)));attachmentVersion++;
   if(draft(cid).text===raw){drafts.set(cid,{text:'',id:null});save(cid);if(course===cid)input.value='';}
   await refresh();list.scrollTop=list.scrollHeight;
  }catch(e){if(course===cid)error.textContent=e.message;}finally{sending=false;renderAttachments();updateControls();}
 };
 list.onclick=async e=>{const action=e.target.closest('[data-chat-action]');if(action){action.disabled=true;try{await navigateAction(actionRows.get(action.dataset.chatAction));}catch(e){error.textContent=e.message;}finally{action.disabled=false;}return;}const b=e.target.closest('[data-chat-cancel]');if(!b)return;b.disabled=true;try{await api('/courses/'+course+'/ai-chat/'+b.dataset.chatCancel+'/cancel',{});await refresh();}catch(e){error.textContent=e.message;b.disabled=false;}};
 $('#ai-file-close').onclick=()=>$('#ai-file-dialog').close();
 $('#ai-file-dialog').addEventListener('close',()=>{$('#ai-file-frame').src='about:blank';});
 const resize=$('#ai-chat-resize');let dragging=false;
 function width(value){const w=Math.round(Math.max(340,Math.min(640,innerWidth-650,value)));document.documentElement.style.setProperty('--ai-chat-width',w+'px');resize.setAttribute('aria-valuenow',w);try{localStorage.setItem('notes-ai-chat-width',w);}catch{}}
 try{width(Number(localStorage.getItem('notes-ai-chat-width'))||420);}catch{width(420);}
 resize.onpointerdown=e=>{dragging=true;resize.setPointerCapture(e.pointerId);e.preventDefault();};
 resize.onpointermove=e=>{if(dragging)width(innerWidth-e.clientX);};resize.onpointerup=resize.onlostpointercapture=()=>{dragging=false;};
 resize.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();e.stopPropagation();width(Number(resize.getAttribute('aria-valuenow'))+(e.key==='ArrowLeft'?20:-20));}};
 window.addEventListener('resize',()=>{if(innerWidth>1000)width(Number(resize.getAttribute('aria-valuenow')));});
 setInterval(()=>{if(classroomVisible()&&!panel.hidden&&!document.hidden){updateScreen();if(S.cid!==course)window.StudyChatUI.courseChanged();else refresh();}},1000);
})();
