const $=s=>document.querySelector(s),h=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const names={pending:'대기',storing:'원본 저장 중',processing:'추출 중',ready:'준비됨',queued:'대기',running:'처리 중',complete:'처리 완료',failed:'실패',blocked:'확인 후 재개',needs_review:'검토 필요',no_notes:'추가 필기 없음',notes:'필기',summary:'요점정리',examples:'문제',exam:'기출 유형 분석',prepare:'준비',visuals:'시각 분석',align:'스크립트 연결',generate:'필기 생성',review:'품질 검토',done:'처리 종료'};
Object.assign(names,{'questions:exam-inventory':'기출 원문·문항 수 확인','questions:request-plan':'요청에 맞춘 출제 계획',paused:'일시 중지',cancelling:'취소 정리 중',cancelled:'취소됨',partial:'일부 결과 보존',deleted:'삭제됨',delete_requested:'삭제 대기',deleting:'삭제 중',delete_failed:'삭제 실패',visual_plan:'시각 영역 선별',not_sent:'전송 전 취소'});
Object.assign(names,{original_image_plan:'원본 확인',original_generate:'원본에 필기 작성',original_revise:'근거 대조·필기 보완',original_ground:'필기와 인용문 대조',original_repair:'부족한 근거 보완',original_ground_repair:'수정된 인용문 확인'});
const label=x=>names[x]||(x?.startsWith('notebook:exam-topics:')?'기출 주제 읽기':x?.startsWith('notebook:scope:')?'요청에 맞는 내용 선별':x?.startsWith('original_align')?'강의와 자료 연결':x?.startsWith('screen:')?'그림 선별':x?.startsWith('visual:')?'그림 정밀 분석':x);
const S={kind:'notes',courses:[],cid:null,detail:null,job:null,jobId:null,page:0,selected:new Set(),fileSelection:null,courseJSON:'',jobJSON:'',busy:false};let timer;
function notice(text,keep=false){$('#notice').textContent=text;$('#notice').hidden=false;clearTimeout(timer);if(!keep)timer=setTimeout(()=>$('#notice').hidden=true,7000)}
async function api(path,body,method){const opts={headers:{'X-Notes-Client':'local'},method:method||(body?'POST':'GET')};if(body instanceof FormData)opts.body=body;else if(body){opts.headers['Content-Type']='application/json';opts.body=JSON.stringify(body)}const r=await fetch('/api'+path,opts),d=await r.json();if(r.status===401){location.assign('/login');throw Error('다시 로그인해 주세요.')}if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'입력값을 확인하세요.');return d}
const networkMessage='서버에 연결할 수 없습니다. 서버 실행 상태를 확인하세요.';
async function safe(fn){try{return await fn()}catch(e){notice(e.message==='Failed to fetch'?networkMessage:e.message,true)}}
function renderCourses(){
  $('#courses').innerHTML=S.courses.map(c=>`<button type="button" draggable="true" class="course-item ${S.cid===c.id?'active':''}" data-course="${h(c.id)}" aria-current="${S.cid===c.id}">${h(c.name)}</button>`).join('');
}
async function loadCourses(){S.courses=await api('/courses');renderCourses();$('#welcome').hidden=S.courses.length>0;if(!S.cid&&S.courses.length){
  const params=new URLSearchParams(location.search);
  const cid=S.courses.find(c=>c.id===params.get('course'))?.id || S.courses[0].id;
  await chooseCourse(cid);
  const job=params.get('job');
  if(job && S.detail?.jobs.some(j=>j.id===job)) await chooseJob(job);
}}
window.lectureClassroom = {
  async openJob(course,job) {
    await chooseCourse(course);
    if (S.cid!==course || !S.detail?.jobs.some(item=>item.id===job)) throw Error('저장된 강의실 작업을 찾을 수 없어요.');
    await chooseJob(job);
    if (S.cid===course && S.jobId===job) location.hash='classroom';
  }
};
const courseRequests=new Map();
function courseRequest(id,kind=S.kind){const key=JSON.stringify([id,kind]);if(!courseRequests.has(key))courseRequests.set(key,{draft:''});return courseRequests.get(key)}
function showCourseRequest(){const request=courseRequest(S.cid);$('#instruction').value=request.draft;$('.instruction-label').textContent=(S.courses.find(c=>c.id===S.cid)?.name||'이 과목')+' · '+({notes:'필기',summary:'요약',examples:'예제'}[S.kind])+'에 반영할 질문이나 요청'}
$('#instruction').oninput=()=>{if(S.cid)courseRequest(S.cid).draft=$('#instruction').value};
async function chooseCourse(id){QuizUI.closeExpanded();if(S.cid)courseRequest(S.cid).draft=$('#instruction').value;S.cid=id;showCourseRequest();$('#questions-dialog').close();$('#revision-dialog').close();S.detail=null;S.job=null;S.jobId=null;S.selected=new Set();S.courseJSON='';S.jobJSON='';$('#viewer').hidden=true;S.fileSelection=null;$('#chapter-scope').value='';renderCourses();window.StudyChatUI?.courseChanged();await refreshCourse(true)}
function fileOpenLinks(f){
 if(['storing','delete_requested','deleting','delete_failed','deleted'].includes(f.status))return '';
 const url='/api/files/'+encodeURIComponent(f.id)+'/open';
 return `<a class="file-open" href="${url}" target="_blank" rel="noopener" aria-label="${h(f.name)} 열기">열기 ↗</a><a class="file-open" href="${url}?download=true" aria-label="${h(f.name)} 원본 다운로드">원본 다운로드</a>`;
}
function files(kind,target){const fs=S.detail.files.filter(f=>f.kind===kind);$('#'+kind+'-count').textContent=fs.length+'개';$(target).innerHTML=fs.length?fs.map(f=>`<li class="file-row"><span class="filename">${h(f.name)}</span><small>${h(label(f.status))}</small>${f.error?`<span class="error">${h(f.error)}</span>`:''}<div class="file-actions">${fileOpenLinks(f)}${f.status==='failed'?`<button data-retry-file="${f.id}">추출 재시도</button>`:''}<button data-delete-file="${f.id}" ${['delete_requested','deleting','storing'].includes(f.status)?'disabled':''}>${f.status==='delete_failed'?'삭제 재시도':'삭제'}</button></div></li>`).join(''):'<li class="subtle">여러 파일을 한꺼번에 추가할 수 있습니다.</li>'}
function filtered(){return NoteUI.filterPages(S.detail?.pages||[],S.fileSelection,$('#chapter-scope').value)}
function chosen(){return filtered().filter(p=>S.selected.has(p.id))}
function pageOptions(){const ps=filtered();$('#selection-count').textContent=`${chosen().length} / ${ps.length}페이지 선택`;$('#page-options').innerHTML=`<label><input type="checkbox" id="select-all" ${ps.length&&ps.every(p=>S.selected.has(p.id))?'checked':''}> 이 범위 전체 선택</label>`+ps.map(p=>`<label><input type="checkbox" data-page="${p.id}" ${S.selected.has(p.id)?'checked':''}><span>${h(S.detail.files.find(f=>f.id===p.file_id)?.name||'')} · ${p.number+1}쪽 · ${h(p.title)}</span></label>`).join('');$('#run-notes').disabled=S.busy||!chosen().length;$('#run-summary').disabled=S.busy||!chosen().length;$('#run-examples').disabled=S.busy||(!S.detail.pages.length&&!S.detail.files.some(f=>f.kind==='exam'&&f.status==='ready'))}
function fileOptions(){const fs=S.detail.files.filter(f=>f.kind==='material'&&f.status==='ready');if(S.fileSelection!==null)S.fileSelection=new Set([...S.fileSelection].filter(id=>fs.some(f=>f.id===id)));const all=S.fileSelection===null;$('#file-selection-label').textContent=all?'전체 자료':S.fileSelection.size===1?fs.find(f=>S.fileSelection.has(f.id))?.name||'자료 선택':`${S.fileSelection.size}개 파일 선택`;$('#file-options').innerHTML=`<label><input type="checkbox" id="all-files" ${all?'checked':''}> 전체 자료</label>`+fs.map(f=>`<label><input type="checkbox" data-scope-file="${f.id}" ${all||S.fileSelection.has(f.id)?'checked':''}><span>${h(f.name)}</span></label>`).join('');$('#all-files').indeterminate=!all&&S.fileSelection.size>0;}
function scope(){const c=$('#chapter-scope').value;fileOptions();$('#chapter-scope').innerHTML='<option value="">전체 범위</option>'+[...new Set(S.detail.pages.map(p=>p.chapter_manual||p.chapter_auto))].map(c=>`<option value="${h(c)}">${h(c)}</option>`).join('');$('#chapter-scope').value=c;pageOptions()}
function saved(){renderWorkTabs();const js=S.detail.jobs.filter(j=>j.kind===S.kind);$('#saved-jobs').innerHTML=js.length?js.map((j,i)=>{const done=j.counts.filter(c=>['complete','no_notes','needs_review'].includes(c.status)).reduce((a,c)=>a+c.n,0),total=j.counts.reduce((a,c)=>a+c.n,0);return`<div class="saved-job"><button data-job="${j.id}" class="${S.job?.job.id===j.id?'active':''}">${h(j.title||`${jobKind(j)} ${js.length-i}`)} · ${h(label(j.status))} (${done}/${total})${j.counts.some(c=>c.status==='needs_review')?' · 검토 필요 '+j.counts.find(c=>c.status==='needs_review').n+'쪽':''}</button><button data-rename-job="${j.id}" aria-label="${h(j.title||jobKind(j))} 이름 변경">이름 변경</button>${['queued','running','cancelling'].includes(j.status)?`<button data-cancel-job="${j.id}" ${j.status==='cancelling'?'disabled':''}>${j.status==='cancelling'?'정리 중':'취소'}</button>`:`<button data-delete-job="${j.id}" aria-label="${jobKind(j)} ${js.length-i} 삭제">삭제</button>`}</div>`}).join(''):'<span class="subtle">아직 이 종류의 저장된 결과가 없습니다.</span>'}

function renderWorkTabs(){
 const labels={notes:'필기',summary:'요약',examples:'예제'};
 document.querySelectorAll('[data-work-kind]').forEach(b=>{const active=b.dataset.workKind===S.kind;b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active));});
 for(const kind of ['notes','summary','examples'])$('#run-'+kind).hidden=kind!==S.kind;
 $('#summary-length').closest('label').hidden=S.kind!=='summary';
 $('#instruction').placeholder=S.kind==='summary'?'예: 기출을 보고 관련 내용만 정리해줘. / 헷갈리는 개념을 비교표로 만들어줘. / 서술형 답안에 필요한 내용을 정리해줘.':'예: 이번 작업에 반영할 내용을 적어 주세요.';
 $('.actions>.subtle').hidden=S.kind!=='summary';
 $('#saved-section h2').textContent='저장된 '+labels[S.kind];
}
async function chooseWorkKind(kind){
 if(S.kind===kind)return;QuizUI.closeExpanded();if(S.cid)courseRequest(S.cid,S.kind).draft=$('#instruction').value;S.kind=kind;showCourseRequest();S.job=null;S.jobId=null;S.jobJSON='';$('#viewer').hidden=true;saved();
 const latest=S.detail.jobs.find(j=>j.kind===kind);if(latest)await chooseJob(latest.id);
}
$('#work-tabs').onclick=e=>{const b=e.target.closest('[data-work-kind]');if(b)safe(()=>chooseWorkKind(b.dataset.workKind));};

async function refreshCourse(force=false){if(!S.cid)return;const id=S.cid,d=await api('/courses/'+id);if(id!==S.cid)return;const serial=JSON.stringify(d);if(force||serial!==S.courseJSON){const old=new Set(S.detail?.pages.map(p=>p.id)||[]);S.detail=d;S.courseJSON=serial;d.pages.forEach(p=>{if(!old.has(p.id))S.selected.add(p.id)});$('#welcome').hidden=true;$('#workspace').hidden=false;$('#course-name').textContent=d.course.name;files('material','#materials');files('script','#scripts');renderExams();scope();saved()}}
async function upload(input,kind){const fs=[...input.files];input.value='';for(const file of fs){notice(file.name+' 업로드 중…',true);const form=new FormData();form.append('file',file);await api(`/courses/${S.cid}/upload/${kind}`,form)}notice('업로드했습니다. 서버에서 원본을 추출하고 있습니다.');await refreshCourse(true)}
async function start(kind,options={}){
 if(S.busy)return;
 const examOnly=kind==='examples'&&options.question_settings?.source_mode==='exam';
 const pages=examOnly?[]:options.pages||chosen();if(!pages.length&&!examOnly)throw Error('분석할 페이지를 선택하세요.');
 const base=S.job?.job.kind==='notes'?S.job.job.id:S.detail.jobs.find(j=>j.kind==='notes')?.id;
 if(kind==='examples'&&!examOnly&&!base)throw Error('필기하기를 먼저 진행해 주세요.');
 const raw=$('#instruction').value,instruction=raw.trim(),course=S.cid;
 courseRequest(course,kind).draft=raw;
 S.busy=true;pageOptions();$('#instruction').readOnly=true;$('#confirm-questions').disabled=true;
 try{
  const d=await api(`/courses/${course}/jobs`,{page_ids:pages.map(p=>p.id),kind,instruction,base_job:base,question_settings:options.question_settings,summary_settings:kind==='summary'?{pages:$('#summary-length').value?Number($('#summary-length').value):null}:undefined});
  const request=courseRequest(course,kind);
  if(request.draft===raw)request.draft='';
  if(S.cid===course&&S.kind===kind)showCourseRequest();
  if(kind==='examples')$('#questions-dialog').close();
  if(S.cid===course){await refreshCourse(true);if(S.cid===course&&S.kind===kind)await chooseJob(d.id)}
  if(S.cid===course&&S.kind===kind)notice(instruction?'요청을 작업에 전달하고 입력칸을 비웠습니다.':'작업을 저장했습니다.');
 }finally{S.busy=false;$('#instruction').readOnly=false;$('#confirm-questions').disabled=false;if(S.detail)pageOptions()}
}
async function chooseJob(id){const selected=S.detail.jobs.find(j=>j.id===id);if(selected&&selected.kind!==S.kind){courseRequest(S.cid,S.kind).draft=$('#instruction').value;S.kind=selected.kind;showCourseRequest();}renderWorkTabs();S.jobId=id;S.page=0;S.jobJSON='';await refreshJob(id);if(S.jobId!==id)return;saved()}
async function refreshJob(id=S.jobId){if(!id)return;const course=S.cid,d=await api('/jobs/'+id);if(course!==S.cid||id!==S.jobId)return;const serial=JSON.stringify(d);if(serial!==S.jobJSON){S.job=d;S.jobJSON=serial;S.page=Math.min(S.page,d.units.length-1);viewer()}}
const unit=()=>S.job?.units[S.page];
function marks(n,i){return n.boxes.map(b=>{const[x,y,x1,y1]=b.map(v=>v*1000),c=n.source==='ai'?'#447cbf':'#c48220';if((x1-x)*(y1-y)>80000)return`<rect data-note="${i}" x="${x-2}" y="${y-2}" width="${x1-x+4}" height="${y1-y+4}" rx="4" fill="none" stroke="${c}" stroke-width="2" vector-effect="non-scaling-stroke"/>`;if(n.mark==='circle')return`<ellipse data-note="${i}" cx="${(x+x1)/2}" cy="${(y+y1)/2}" rx="${(x1-x)/2+2}" ry="${(y1-y)/2+2}" fill="none" stroke="${c}" stroke-width="2" vector-effect="non-scaling-stroke"/>`;if(n.mark==='highlight')return`<rect data-note="${i}" x="${x}" y="${y}" width="${x1-x}" height="${y1-y}" fill="${c}" fill-opacity=".18"/>`;return`<line data-note="${i}" x1="${x}" x2="${x1}" y1="${y1+1}" y2="${y1+1}" stroke="${c}" stroke-width="2" vector-effect="non-scaling-stroke"/>`}).join('')}
function annotationLayer(notes){
  const numbers=NoteUI.badgePositions(notes).map(({i,x,y})=>{const color=notes[i].source==='ai'?'#447cbf':'#a96d17';return `<g data-note="${i}" role="button" aria-label="필기 ${i+1} 보기"><circle data-note="${i}" cx="${x}" cy="${y}" r="11" fill="${color}" stroke="white" stroke-width="1.5"/><text data-note="${i}" x="${x}" y="${y+5}" text-anchor="middle" fill="white" font-size="15" font-family="sans-serif" font-weight="bold">${i+1}</text></g>`}).join('');
  return notes.map(marks).join('')+numbers;
}
function memo(n,i){return`<article class="memo ${n.source==='ai'?'ai':''}" id="memo-${i}"><div class="memo-head"><span>${i+1}. ${n.source==='document'?'빈칸 답 · 원본 자료':n.source==='ai'?'AI 보충':n.status==='verified'?'강의 설명':'강의 연결 미확정 후보'}</span>${n.status!=='verified'?'<span class="review-needed">검토 필요</span>':''}</div><div class="memo-body">${h(n.text)}</div>${n.source_deleted?'<p class="source-deleted">근거 원본 삭제됨 · 과거 결과</p>':''}<details><summary>근거와 검토 결과</summary>${n.evidence?`<blockquote>${h(n.evidence)}</blockquote><p>${h(S.detail.files.find(f=>f.id===n.source_file_id)?.name||n.source_file_name||n.source_file_id||'')} · ${h(n.source_location||'')}${n.segment_id?'<br>구간 '+h(n.segment_id):''}</p>`:'<p>AI가 추가한 설명입니다. 교수님의 발언으로 인용하지 마세요.</p>'}<p>원문: ${(n.anchors||[]).map(a=>h(a.quote||'시각 영역')).join(' / ')}</p>${n.review?`<p>${n.review.mode==='local'?'로컬 검증':'품질 검토'}: ${h(n.review.reason)}</p>${n.review.position_correct===false?'<p class="review-needed">위치 미확정 · 원본 강조를 숨겼습니다.</p>':''}${n.review.correction?`<p>${h(n.review.correction)}</p>`:''}`:''}${[...(n.issues||[]),...(n.concerns||[])].map(x=>`<p class="review-needed">${h(x)}</p>`).join('')}</details></article>`}
function viewer(){const{job,units,request_count}=S.job,u=unit();if(!u)return;$('#viewer').hidden=false;$('#page-total').textContent=' / '+units.length;$('#page-number').value=S.page+1;$('#page-number').max=units.length;$('#prev-page').disabled=S.page<=0;$('#next-page').disabled=S.page>=units.length-1;$('#viewer-title').textContent=`${u.file_name||'삭제한 자료'} · 원본 ${(u.number??0)+1}쪽`;$('#pdf-link').href='/api/jobs/'+job.id+'/pdf';$('#pdf-link').hidden=!['notes','summary'].includes(job.kind)||!units.some(x=>!x.origin_deleted);const done=units.filter(x=>['complete','no_notes','needs_review'].includes(x.status)).length,failed=units.filter(x=>x.status==='failed').length,running=units.find(x=>x.status==='running');$('#job-progress').innerHTML=`<strong>${h(label(job.status))}</strong>${units.some(x=>x.status==='needs_review')?`<span class="failure">검토 필요 ${units.filter(x=>x.status==='needs_review').length}쪽</span>`:''}<progress value="${done}" max="${units.length}"></progress><span>${done}/${units.length}페이지 처리 완료${running?' · '+h(label(running.stage)):''}</span><span ${job.kind==='examples'?'hidden':''}>모델 요청 ${Number(request_count)||0}회</span>${failed?`<span class="failure">실패 ${failed}페이지</span>`:''}${['queued','running','cancelling'].includes(job.status)?`<button data-cancel-job="${job.id}" ${job.status==='cancelling'?'disabled':''}>${job.status==='cancelling'?'응답 정리 중':'작업 취소'}</button>`:''}${['blocked','failed','paused','cancelled'].includes(job.status)?'<button id="resume-job">저장된 지점부터 재개</button>':''}${job.status==='cancelling'?'<span class="subtle">이미 보낸 요청의 상태를 확인하고 있습니다.</span>':''}${job.error?`<span class="failure">${h(job.error)}</span>`:''}`;$('.paper').hidden=!!u.origin_deleted;$('#deleted-page').hidden=!u.origin_deleted;$('#save-page').disabled=!!u.origin_deleted;if(u.origin_deleted){$('#page-image').removeAttribute('src');$('#annotations').innerHTML=''}else if(job.kind!=='summary'){const src='/api/pages/'+u.page_id+'/image';if($('#page-image').getAttribute('src')!==src)$('#page-image').src=src;$('#page-image').alt=u.title+' 원본';$('#annotations').innerHTML=job.kind==='notes'?annotationLayer(u.notes):''}$('#margin-notes').innerHTML=job.kind!=='notes'?`<div class="result-text">${h(u.result?.text||u.error||label(u.status))}</div>`:u.notes.length?u.notes.map(memo).join(''):`<p class="empty-note">${h(u.error||label(u.status))}${u.status==='needs_review'?'<br>시각 분석 기록의 불확실한 부분을 확인하세요.':''}</p>`;const p=S.detail.pages.find(p=>p.id===u.page_id);$('#manual-chapter').value=p?.chapter_manual||'';$('#manual-chapter').placeholder=p?.chapter_auto||'자동 분류';$('#visual-mode').value=p?.visual_mode||'auto';$('#audit-content').innerHTML='';renderJobExtras()}
async function usage(){const d=await api('/usage'),calls=d.calls;$('#usage-content').innerHTML=`<p>ChatGPT 구독 요청 ${Number(d.request_count)||0}회</p>`+(calls.map(c=>`<div class="usage-call"><strong>${h(c.file_name||'자료 기록')} ${c.number==null?'':(c.number+1)+'쪽'} · ${h(label(c.stage))}</strong><p>${h(c.model)} · ${h(label(c.state))} · ${c.attempt||1}회차</p>${c.error?`<p>${h(c.error)}</p>`:''}${c.state==='unknown'?`<button data-resolve-subscription="${h(String(c.id))}">구독 기록 확인 후 재시도 허용</button>`:''}</div>`).join('')||'<p>표시할 구독 요청이 없습니다.</p>');if(!$('#usage-dialog').open)$('#usage-dialog').showModal()}
$('#add-course').onclick=$('#first-course').onclick=()=>{$('#course-dialog').showModal();$('#new-course-name').focus()};
$('#course-form').onsubmit=e=>{e.preventDefault();safe(async()=>{const c=await api('/courses',{name:$('#new-course-name').value});$('#course-dialog').close();$('#new-course-name').value='';await loadCourses();await chooseCourse(c.id)})};
const courseList=$('#courses');
let draggedCourse=null, savingCourseOrder=false;
function clearCourseDrop(){
  for(const row of courseList.querySelectorAll('[data-drop]'))delete row.dataset.drop;
}
async function saveCourseOrder(id,target,after){
  if(savingCourseOrder || id===target)return;
  const ids=S.courses.map(c=>c.id);
  if(!ids.includes(id)||!ids.includes(target))return;
  const next=ids.filter(value=>value!==id);
  next.splice(next.indexOf(target)+Number(after),0,id);
  if(next.every((v,i)=>v===ids[i]))return;
  savingCourseOrder=true;
  try{await api('/courses/order',{ids:next});await loadCourses();}finally{savingCourseOrder=false;}
}
courseList.onclick=e=>{const row=e.target.closest('[data-course]');if(row)safe(()=>chooseCourse(row.dataset.course));};
courseList.ondragstart=e=>{
  const row=e.target.closest('[data-course]');
  if(!row||savingCourseOrder){e.preventDefault();return;}
  draggedCourse=row.dataset.course;e.dataTransfer.effectAllowed='move';
  e.dataTransfer.setData('text/plain',draggedCourse);
};
courseList.ondragover=e=>{
  const row=e.target.closest('[data-course]');
  if(!row||!draggedCourse)return;
  e.preventDefault();clearCourseDrop();
  const rect=row.getBoundingClientRect();
  row.dataset.drop=e.clientY>rect.top+rect.height/2?'after':'before';
};
courseList.ondrop=e=>{
  const row=e.target.closest('[data-course]'),id=draggedCourse;
  if(!row||!id)return;
  e.preventDefault();const after=row.dataset.drop==='after';
  clearCourseDrop();draggedCourse=null;safe(()=>saveCourseOrder(id,row.dataset.course,after));
};
courseList.ondragend=()=>{draggedCourse=null;clearCourseDrop();};
courseList.onkeydown=e=>{
  if(!e.altKey||!['ArrowUp','ArrowDown'].includes(e.key))return;
  const row=e.target.closest('[data-course]');if(!row)return;
  e.preventDefault();const after=e.key==='ArrowDown',target=after?row.nextElementSibling:row.previousElementSibling;
  if(target)safe(async()=>{await saveCourseOrder(row.dataset.course,target.dataset.course,after);courseList.querySelector('[data-course="'+CSS.escape(row.dataset.course)+'"]')?.focus();});
};
$('#delete-course').onclick=()=>safe(async()=>{if(!confirm('이 과목을 목록에서 삭제할까요? 원본과 사용 기록은 데이터 폴더에 보존됩니다.'))return;await api('/courses/'+S.cid,null,'DELETE');S.cid=null;S.job=null;S.jobId=null;$('#workspace').hidden=true;await loadCourses()});
$('#exam-input').onchange=e=>safe(()=>upload(e.target,'exam'));
$('#material-input').onchange=e=>safe(()=>upload(e.target,'material'));$('#script-input').onchange=e=>safe(()=>upload(e.target,'script'));
$('.uploads').onclick=e=>{const resume=e.target.closest('[data-resume-exam]');if(resume)return safe(async()=>{await api('/jobs/'+resume.dataset.resumeExam+'/resume',{});await refreshCourse(true)});const cancel=e.target.closest('[data-cancel-job]');if(cancel)return safe(()=>cancelJob(cancel.dataset.cancelJob));const del=e.target.closest('[data-delete-file]');if(del)return safe(()=>openDelete(del.dataset.deleteFile));const b=e.target.closest('[data-retry-file]');if(b)safe(async()=>{await api('/files/'+b.dataset.retryFile+'/retry',{});await refreshCourse(true)})};
$('#chapter-scope').onchange=pageOptions;
$('#file-options').onchange=e=>{const fs=S.detail.files.filter(f=>f.kind==='material'&&f.status==='ready');if(e.target.id==='all-files')S.fileSelection=e.target.checked?null:new Set();else if(e.target.dataset.scopeFile){if(S.fileSelection===null)S.fileSelection=new Set(fs.map(f=>f.id));if(e.target.checked)S.fileSelection.add(e.target.dataset.scopeFile);else S.fileSelection.delete(e.target.dataset.scopeFile);if(S.fileSelection.size===fs.length)S.fileSelection=null;}fileOptions();pageOptions()};
$('#page-options').onchange=e=>{if(e.target.id==='select-all')filtered().forEach(p=>e.target.checked?S.selected.add(p.id):S.selected.delete(p.id));else if(e.target.dataset.page)e.target.checked?S.selected.add(e.target.dataset.page):S.selected.delete(e.target.dataset.page);pageOptions()};
$('#run-notes').onclick=()=>safe(()=>start('notes'));$('#run-summary').onclick=()=>safe(()=>start('summary'));$('#run-examples').onclick=()=>safe(openQuestions);
$('#saved-jobs').onclick=e=>{const rename=e.target.closest('[data-rename-job]');if(rename)return openJobRename(rename.dataset.renameJob);const del=e.target.closest('[data-delete-job]');if(del)return safe(()=>openJobDelete(del.dataset.deleteJob));const cancel=e.target.closest('[data-cancel-job]');if(cancel)return safe(()=>cancelJob(cancel.dataset.cancelJob));const b=e.target.closest('[data-job]');if(b)safe(()=>chooseJob(b.dataset.job))};
$('#prev-page').onclick=()=>{S.page--;viewer()};$('#next-page').onclick=()=>{S.page++;viewer()};$('#page-number').onchange=e=>{S.page=Math.max(0,Math.min(S.job.units.length-1,(parseInt(e.target.value)||1)-1));viewer()};
$('#annotations').onclick=e=>{const i=e.target.dataset.note;if(i==null)return;document.querySelectorAll('.memo.focused').forEach(e=>e.classList.remove('focused'));const el=$('#memo-'+i);el?.classList.add('focused');el?.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion:reduce)').matches?'auto':'smooth',block:'nearest'})};
$('#job-progress').onclick=e=>{const cancel=e.target.closest('[data-cancel-job]');if(cancel)return safe(()=>cancelJob(cancel.dataset.cancelJob));if(e.target.id==='resume-job')safe(async()=>{await api('/jobs/'+S.job.job.id+'/resume',{});await refreshJob();notice('저장된 성공 단계는 재사용하고 남은 작업을 재개합니다.')})};
$('#save-page').onclick=()=>safe(async()=>{await api('/pages/'+unit().page_id,{chapter_manual:$('#manual-chapter').value,visual_mode:$('#visual-mode').value},'PATCH');await refreshCourse(true);notice('분류를 저장했습니다. 다음 분석에 반영됩니다.')});
$('#load-audit').onclick=()=>safe(async()=>{const d=await api(`/jobs/${S.job.job.id}/pages/${unit().page_id}/audit`);$('#audit-content').innerHTML=d.steps.map(s=>`<details><summary>${h(label(s.stage))} · ${h(label(s.status))} · 시도 ${s.attempts}회</summary><pre>${h(s.value?JSON.stringify(JSON.parse(s.value),null,2):s.error)}</pre></details>`).join('')+`<p>이 페이지의 실제 API 요청: ${d.calls.length}건</p>`});
$('#open-usage').onclick=()=>safe(usage);
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>$('#'+b.dataset.close).close());
$('#usage-content').onclick=e=>{const subscription=e.target.closest('[data-resolve-subscription]');if(subscription){if(confirm('ChatGPT 사용 기록을 확인하셨나요? 이전 응답은 복구되지 않으며 다시 요청하면 구독 사용량이 추가로 소비될 수 있습니다. 재시도를 허용할까요?'))safe(async()=>{await api('/chatgpt/calls/'+subscription.dataset.resolveSubscription+'/resolve',{confirmed:true});await usage();notice('재시도를 허용했습니다. 해당 작업에서 저장 지점부터 재개를 눌러 주세요.');});return;}};
const classroomVisible = () => ['#classroom', '#split'].includes(location.hash);
let classroomLoaded = false, classroomRefreshing = false;
async function syncClassroom() {
  if (!classroomVisible() || document.hidden || S.busy || classroomRefreshing) return;
  classroomRefreshing = true;
  try {
    if (!classroomLoaded) {
      const indicator=$('#course-loading');
      const delay=setTimeout(()=>{indicator.hidden=false},180);
      try {
        await loadCourses();
        classroomLoaded = true;
      } finally {
        clearTimeout(delay);
        indicator.hidden=true;
      }
    } else {
      await refreshCourse();
      await refreshJob();
    }
    if ($('#notice').textContent === networkMessage) $('#notice').hidden = true;
  } finally { classroomRefreshing = false; }
}
const refreshVisibleClassroom = () => safe(syncClassroom);
window.addEventListener('hashchange', refreshVisibleClassroom);
document.addEventListener('visibilitychange', refreshVisibleClassroom);
refreshVisibleClassroom();
setInterval(refreshVisibleClassroom, 2500);

const cancellingRequests=new Set();
async function cancelJob(id){if(cancellingRequests.has(id))return;cancellingRequests.add(id);document.querySelectorAll('[data-cancel-job]').forEach(b=>{if(b.dataset.cancelJob===id)b.disabled=true});try{const result=await api('/jobs/'+id+'/cancel',{});await refreshCourse(true);await refreshJob();notice(result.message||'취소 상태를 저장했습니다.')}finally{cancellingRequests.delete(id);document.querySelectorAll('[data-cancel-job]').forEach(b=>{if(b.dataset.cancelJob===id&&b.textContent.includes('취소'))b.disabled=false})}}
let deletion=null;
async function openDelete(id){deletion=await api('/files/'+id+'/deletion-impact');const d=deletion;$('#delete-filename').textContent=d.file.name;$('#delete-impact').innerHTML=`<p>${h(d.policy)}</p><p>${h(d.common_policy)}</p><h3>연결된 작업 ${d.jobs.length}개${d.pages?' · 원본 '+d.pages+'쪽':''}</h3>${d.jobs.length?'<ul>'+d.jobs.map(j=>`<li>${h(label(j.kind))} · ${new Date(j.created*1000).toLocaleString('ko-KR')} · ${h(label(j.status))}<br>관련 ${j.affected_pages}페이지 / 작업 전체 저장 결과 ${j.saved_pages}페이지</li>`).join('')+'</ul>':'<p>연결된 작업이 없습니다.</p>'}${d.active_jobs.length?'<p class="review-needed">관련 작업을 먼저 취소합니다. 이미 보낸 요청의 응답 확인가 끝나야 삭제가 완료됩니다.</p>':''}`;$('#confirm-delete').textContent=d.active_jobs.length?'관련 작업 취소 후 삭제':d.file.status==='delete_failed'?'삭제 재시도':'이 파일 삭제';$('#confirm-delete').disabled=false;$('#delete-dialog').showModal()}
$('#confirm-delete').onclick=()=>safe(async()=>{if(!deletion)return;const d=deletion;$('#confirm-delete').disabled=true;try{await api('/files/'+d.file.id+'/delete',{confirmed:true,token:d.token,cancel_related:d.active_jobs.length>0});$('#delete-dialog').close();deletion=null;await refreshCourse(true);await refreshJob();notice('삭제 요청을 저장했습니다. 파일 목록에서 완료 또는 재시도 상태를 확인할 수 있습니다.')}finally{$('#confirm-delete').disabled=false}});

let deletingJob=null;
async function openJobDelete(id){const d=await api('/jobs/'+id),index=S.detail.jobs.findIndex(j=>j.id===id);deletingJob=id;$('#delete-job-title').textContent=`${d.job.title||`${label(d.job.kind)} ${S.detail.jobs.length-index}`} · ${d.units.length}쪽`;$('#delete-job-files').textContent=[...new Set(d.units.map(u=>u.file_name).filter(Boolean))].join(' / ');$('#delete-job-dialog').showModal()}
$('#confirm-delete-job').onclick=()=>safe(async()=>{if(!deletingJob)return;const id=deletingJob;$('#confirm-delete-job').disabled=true;try{await api('/jobs/'+id+'/delete',{confirmed:true});if(S.job?.job.id===id){S.job=null;S.jobId=null;S.jobJSON='';$('#viewer').hidden=true;}deletingJob=null;$('#delete-job-dialog').close();await refreshCourse(true);notice('저장된 결과를 삭제했습니다. 원본 자료와 사용 기록은 보존했습니다.')}finally{$('#confirm-delete-job').disabled=false}});

function jobKind(j){if(j.revision)return '필기 수정본';if(j.question_settings?.request_priority&&!j.question_settings.request_resolved)return '예제 · 요청 분석';return j.question_settings?(j.question_settings.mode==='recall'?'암기 문제':'사고 문제')+' '+j.question_settings.count+'개':label(j.kind)}
function questionSourceMode(){
 const examRequest=/기출(?:문제|자료)?(?:들)?\s*만|기출.{0,12}만\s*(?:가지고|보고|분석|참고|사용)/.test($('#instruction').value);
 return examRequest||(!S.detail.pages.length&&S.detail.files.some(f=>f.kind==='exam'&&f.status==='ready'))?'exam':'material';
}
function openQuestions(){
 if(questionSourceMode()!=='exam'&&!S.detail.jobs.some(j=>j.kind==='notes'))throw Error('저장된 필기가 필요합니다. 필기하기를 먼저 진행해 주세요.');
 renderQuestionFormats();
 const selected=chosen();
 $('#question-ranges').innerHTML=S.detail.files.filter(f=>f.kind==='material'&&f.status==='ready').map(f=>{
  const ps=S.detail.pages.filter(p=>p.file_id===f.id),picked=selected.filter(p=>p.file_id===f.id);if(!ps.length)return '';
  const max=Math.max(...ps.map(p=>p.number+1)),start=picked.length?Math.min(...picked.map(p=>p.number+1)):1,end=picked.length?Math.max(...picked.map(p=>p.number+1)):max;
  return `<div class="question-range" data-range-file="${f.id}"><label class="range-file"><input type="checkbox" class="range-enabled" ${picked.length?'checked':''}><span>${h(f.name)}</span></label><label>시작 쪽<input class="range-start" aria-label="${h(f.name)} 시작 쪽" type="number" min="1" max="${max}" value="${start}" required></label><span>~</span><label>끝 쪽<input class="range-end" aria-label="${h(f.name)} 끝 쪽" type="number" min="1" max="${max}" value="${end}" required></label><small>총 ${max}쪽</small></div>`;
 }).join('');
 $('#question-instruction-preview').textContent=$('#instruction').value.trim()||'추가 요청 없음';
 updateQuestionScope();$('#questions-dialog').showModal();
}
function selectedQuestionPages(){return NoteUI.rangePages(S.detail.pages,[...document.querySelectorAll('.question-range')].filter(r=>r.querySelector('.range-enabled').checked).map(r=>({file_id:r.dataset.rangeFile,start:Number(r.querySelector('.range-start').value),end:Number(r.querySelector('.range-end').value)})))}
function updateQuestionScope(){
 document.querySelectorAll('.question-range').forEach(r=>r.querySelectorAll('input[type="number"]').forEach(i=>i.disabled=questionSourceMode()==='exam'||!r.querySelector('.range-enabled').checked));
 try{
  const examOnly=questionSourceMode()==='exam',ps=examOnly?[]:selectedQuestionPages(),exams=S.detail.files.filter(f=>f.kind==='exam'&&f.status==='ready');
  const scope=examOnly?`기출 ${exams.length}개 (요청에 따라 기출만 사용)`:`${new Set(ps.map(p=>p.file_id)).size}개 파일 · ${ps.length}쪽`;
  $('#question-scope-summary').textContent=scope+' · '+($('#instruction').value.trim()?'기본 '+$('#question-count').value+'문제 (요청에서 수·유형을 지정하거나 맡기면 요청 우선)':'총 '+$('#question-count').value+'문제');
  $('#confirm-questions').disabled=S.busy||(examOnly?!exams.length:!ps.length);
 }
 catch(e){$('#question-scope-summary').textContent=e.message;$('#confirm-questions').disabled=true}
}
$('#question-ranges').oninput=updateQuestionScope;$('#question-ranges').onchange=updateQuestionScope;$('#question-count').oninput=updateQuestionScope;
$('#question-mode').onchange=()=>{$('#question-mode-help').textContent=$('#question-mode').value==='recall'?'용어·정의·공식을 반복해서 익힙니다. 답변 형식은 아래에서 고르세요.':'개념을 비교하거나 새로운 상황에 적용하고, 이유와 풀이 과정을 설명하는 문제입니다.'};
$('#questions-form').onsubmit=e=>{e.preventDefault();safe(()=>start('examples',{pages:questionSourceMode()==='exam'?[]:selectedQuestionPages(),question_settings:{source_mode:questionSourceMode(),interactive:true,request_priority:true,mode:$('#question-mode').value,count:Number($('#question-count').value),formats:[...document.querySelectorAll('[data-question-format]:checked')].map(x=>x.value),custom_format:$('#question-custom-format').value,use_exam:$('#question-use-exam').checked}}))};
function renderJobExtras(){
 const {job,units}=S.job,isQuestions=job.kind==='examples',isSummary=job.kind==='summary';
 const requestPanel=$('#job-request');
 if(requestPanel.dataset.jobId!==String(job.id)){
  requestPanel.open=false;
  requestPanel.dataset.jobId=String(job.id);
 }
 requestPanel.querySelector('summary').textContent=job.revision?'수정에 적용한 요청':'적용한 요청';
 requestPanel.querySelector('.job-request-body').textContent=(job.instruction||'추가 요청 없음')+(job.question_request_plan?'\n확정된 출제 계획: '+job.question_request_plan.count+'문제 · '+job.question_request_plan.format_counts.map(x=>x.format+' '+x.count+'개').join(' / ')+'\n'+job.question_request_plan.reason:job.question_settings?.request_priority?'\n원문을 확인하고 문제 수·유형을 먼저 결정합니다.':'')+(job.exam_source_notices?.length?'\n출처 참고사항: '+job.exam_source_notices.map(n=>n.file_name+' '+n.page_number+'쪽 · 활용 '+n.accepted+'개 / 제외 '+n.skipped+'개 · '+n.notes.join(' / ')).join('\n'):'');
 $('#revise-notes').hidden=job.kind!=='notes';$('#revise-notes').disabled=S.busy||['queued','running','cancelling'].includes(job.status)||units.some(u=>u.origin_deleted||!['complete','needs_review','no_notes'].includes(u.status));
 $('#question-results').hidden=!isQuestions;$('#summary-results').hidden=!isSummary;$('.paper-layout').hidden=isQuestions||isSummary;$('.audit').hidden=isQuestions||isSummary;$('.paging').hidden=isQuestions||isSummary;
 if(isSummary){renderNotebook(job,units);return;}
 if(!isQuestions)return;
 const qs=units.flatMap(u=>u.result?.questions||[]),wanted=job.question_settings?.count||qs.length;
 $('#viewer-title').textContent=`${jobKind(job)} · 선택 범위 ${units.length}쪽`;
 QuizUI.render($('#question-results'),{job,units,questions:qs,wanted,range:questionRangeLabel(units),api,notice});
}

function questionRangeLabel(units){const groups=new Map();for(const u of units){const key=u.file_id||u.file_name;if(!groups.has(key))groups.set(key,{name:u.file_name||'삭제된 자료',numbers:[]});groups.get(key).numbers.push((u.number??0)+1)}return [...groups.values()].map(g=>{const ns=[...new Set(g.numbers)].sort((a,b)=>a-b),ranges=[];for(let i=0;i<ns.length;i++){let first=ns[i],last=first;while(ns[i+1]===last+1)last=ns[++i];ranges.push(first===last?String(first):first+'~'+last)}return g.name+' '+ranges.join(', ')+'쪽'}).join(' / ')}

function renderNotebook(job,units){
 const pages=units.filter(u=>u.result?.notebook),legacy=!job.summary_settings,study=job.summary_study;
 $('#viewer-title').textContent=`${study?'요청한 학습자료':'시험 전 요점정리'} · ${pages.length}${job.summary_settings?'/'+job.summary_settings.pages:''}쪽`;
 $('#pdf-link').hidden=!pages.length&&!legacy;
 const section=(title,items)=>items.length?`<section><h3>${h(title)}</h3><ul>${items.map(x=>`<li>${h(x)}</li>`).join('')}</ul></section>`:'';
 $('#summary-results').innerHTML=`<div class="notebook-intro"><strong>${study?'요청에 맞춰 만든 학습자료':'시험 전, 반복해서 읽는 요점정리'}</strong><p>${study?`강의 ${study.available_pages}쪽 중 ${study.selected_pages}쪽 선별${study.exam_pages?' · 기출 '+study.exam_pages+'쪽 참고':''}.`:'핵심 개념 → 비교와 주의점 → 가리고 떠올리기 순서로 복습하세요.'} 출처 번호는 원본 PDF 쪽수입니다.</p>${study?.notices?.length?`<details><summary>자료 확인 사항</summary>${study.notices.map(x=>`<p>${h(x)}</p>`).join('')}</details>`:''}${units.some(u=>u.status==='deleted'||u.error)?'<p class="failure">삭제되었거나 처리하지 못한 자료가 있습니다. 아래 노트는 남아 있는 결과입니다.</p>':''}</div>`+
 (pages.length?pages.map(u=>{const r=u.result,n=r.notebook;return `<article class="notebook-sheet"><div class="notebook-kicker">${study?'학습자료':'요점정리'} ${r.number} · 원본 ${r.sources.length}쪽을 묶어 정리</div><h2>${h(n.title)}</h2><p class="notebook-overview">${h(n.overview)}</p>${u.status==='needs_review'?'<p class="failure">검토 필요 · '+h((r.review?.issues||[]).join(' / '))+'</p>':''}${r.source_deleted?'<p class="failure">근거 스크립트 삭제됨 · 과거 결과</p>':''}${n.sections.map(x=>section(x.heading,x.points)).join('')}${(n.figures||[]).map(f=>{const url='/api/jobs/'+encodeURIComponent(job.id)+'/summary/figures/'+encodeURIComponent(f.figure_id);return `<figure class="notebook-figure"><a href="${url}" target="_blank" rel="noopener" title="그림 크게 보기"><img src="${url}" loading="lazy" alt="${h(f.caption)}"></a><figcaption>${h(f.caption)}<small>${h(f.file_name)} · ${h(f.page_number)}쪽 · 눌러서 크게 보기</small></figcaption></figure>`}).join('')}${n.comparisons.length?`<table class="notebook-compare"><tbody>${n.comparisons.map(x=>`<tr><th scope="row">${h(x.terms)}</th><td>${h(x.difference)}</td></tr>`).join('')}</tbody></table>`:''}${section('헷갈리지 않기',n.pitfalls)}${n.recall.length?`<section class="notebook-recall"><h3>가리고 떠올리기</h3>${n.recall.map((x,i)=>`<details><summary>${i+1}. ${h(x.question)}</summary><p>${h(x.answer)}</p></details>`).join('')}</section>`:''}<details class="notebook-sources"><summary>원본 출처 보기</summary><p>${h(questionRangeLabel(r.sources.map(x=>({file_id:x.file_id,file_name:x.file_name,number:x.page_number-1}))))}</p>${(r.exam_sources||[]).length?`<p>기출 참고 · ${h(questionRangeLabel(r.exam_sources.map(x=>({...x,number:x.page_number-1}))))}</p>`:''}${(r.script_sources||[]).length?`<p>스크립트 참고 · ${h([...new Set(r.script_sources.map(x=>x.name+' · '+x.location))].join(' / '))}</p>`:''}</details></article>`}).join(''):
 legacy?units.filter(u=>u.result?.text).map(u=>`<article class="notebook-sheet"><h2>${h(u.title||'저장된 요약')}</h2><p class="result-text">${h(u.result.text)}</p></article>`).join(''):'<p class="empty-note">'+h(job.error||'요점정리 노트를 만드는 중입니다. 완료된 쪽부터 표시됩니다.')+'</p>');
}

const examFormats=['빈칸형','서답형(단답)','서술형','객관식','계산·풀이형'];
function renderExams(){
 const profile=S.detail.exam_profile||{files:[],types:[]};
 $('#exam-count').textContent=profile.files.length?'· '+profile.files.length+'개 자료':'';
 $('#exam-files').innerHTML=profile.files.map(f=>{const j=f.analysis;return `<li class="file-row"><span class="filename">${h(f.name)}</span><small>${h(f.status==='ready'?(j?label(j.status):'유형 분석 대기'):label(f.status))}</small>${f.error||j?.error?`<span class="error">${h(f.error||j.error)}</span>`:''}<div class="file-actions">${fileOpenLinks(f)}${f.status==='failed'?`<button data-retry-file="${f.id}">추출 재시도</button>`:''}${j&&['blocked','failed','paused','cancelled'].includes(j.status)?`<button data-resume-exam="${j.id}">분석 재개</button>`:''}${j&&['queued','running','cancelling'].includes(j.status)?`<button data-cancel-job="${j.id}" ${j.status==='cancelling'?'disabled':''}>분석 취소</button>`:''}<button data-delete-file="${f.id}" ${['delete_requested','deleting','storing'].includes(f.status)?'disabled':''}>삭제</button></div>${f.uncertainties?.length?`<p class="subtle">확인 필요: ${h(f.uncertainties.join(' / '))}</p>`:''}</li>`}).join('');
 $('#exam-types').innerHTML=profile.types.length?'<p class="subtle">올린 기출에서 확인한 형식입니다. 다음 시험의 출제를 보장하는 분석은 아닙니다.</p>'+profile.types.map(t=>`<details class="exam-type"><summary><span class="format-chip">${h(t.format)}</span> ${h(t.evidence[0]?.description||'')}</summary>${t.evidence.slice(0,3).map(e=>`<p>${h(e.description)}<br><small>${h(e.file_name)} · 예: ${h(e.example)}</small></p>`).join('')}</details>`).join(''):'<p class="subtle">분석된 유형이 여기에 표시되고 문제 만들기에서 선택할 수 있습니다.</p>';
}
function renderQuestionFormats(){
 const found=new Set((S.detail.exam_profile?.types||[]).map(t=>t.format));
 $('#question-formats').innerHTML=examFormats.map(f=>`<label><input type="checkbox" data-question-format value="${h(f)}" ${found.size?found.has(f)?'checked':'':['빈칸형','서답형(단답)'].includes(f)?'checked':''}> ${h(f)} ${found.has(f)?'<small>기출에서 확인</small>':''}</label>`).join('');
 $('#question-custom-format').value='';$('#question-use-exam').disabled=!found.size;$('#question-use-exam').checked=!!found.size;
 $('#exam-format-help').textContent=found.size?'기출에서 확인된 형식을 미리 선택했습니다. 원하는 형식으로 바꿀 수 있습니다.':'분석된 기출 유형이 없어 기본 형식을 선택했습니다. 기출 없이도 원하는 형식으로 만들 수 있습니다.';
}

fetch('/api/auth/status').then(r=>r.json()).then(s=>{if(s.enabled){const b=document.createElement('button');b.textContent='로그아웃';b.onclick=()=>safe(async()=>{await api('/auth/logout',{});location.assign('/login')});document.querySelector('.side-bottom').append(b)}}).catch(()=>{});

let revisionTarget=null;
function revisionPages(){
 if(!revisionTarget||revisionTarget.course!==S.cid)return [];
 const mode=$('#revision-scope').value;
 return revisionTarget.units.filter(u=>mode==='all'||(mode==='current'?u.page_id===revisionTarget.current:chosen().some(p=>p.id===u.page_id)));
}
function revisionScope(){const pages=revisionPages();$('#revision-count').textContent=`${pages.length}쪽 수정 · 나머지 페이지는 그대로 유지`;$('#confirm-revision').disabled=S.busy||!pages.length}
$('#revise-notes').onclick=()=>{
 const {job,units}=S.job;revisionTarget={course:S.cid,id:job.id,units,current:unit().page_id};
 $('#revision-target').textContent=(S.courses.find(c=>c.id===S.cid)?.name||'')+' · '+jobKind(job)+' · '+new Date(job.created*1000).toLocaleString('ko-KR');
 $('#revision-instruction').value=$('#instruction').value;$('#revision-scope').value='current';revisionScope();$('#revision-dialog').showModal();
};
$('#revision-scope').onchange=revisionScope;
$('#revision-instruction').oninput=()=>{if(revisionTarget?.course===S.cid&&S.kind==='notes'){$('#instruction').value=$('#revision-instruction').value;courseRequest(S.cid).draft=$('#instruction').value}};
$('#revision-form').onsubmit=e=>{e.preventDefault();safe(async()=>{
 if(S.busy||!revisionTarget||revisionTarget.course!==S.cid)return;
 const target=revisionTarget,pages=revisionPages(),raw=$('#revision-instruction').value;
 if(!raw.trim()||!pages.length)throw Error('수정 요청과 페이지를 확인하세요.');
 courseRequest(target.course,'notes').draft=raw;$('#instruction').value=raw;S.busy=true;revisionScope();pageOptions();$('#instruction').readOnly=true;$('#revision-instruction').readOnly=true;
 try{
  const d=await api(`/courses/${target.course}/jobs/${target.id}/revise`,{page_ids:pages.map(u=>u.page_id),instruction:raw.trim()});
  const request=courseRequest(target.course,'notes');if(request.draft===raw)request.draft='';
  if(S.cid===target.course&&S.kind==='notes'){showCourseRequest();$('#revision-dialog').close();await refreshCourse(true);if(S.cid===target.course&&S.kind==='notes')await chooseJob(d.id);notice('기존 필기를 보존하고 수정본을 만들고 있습니다.')}
 }finally{S.busy=false;$('#instruction').readOnly=false;$('#revision-instruction').readOnly=false;revisionScope();if(S.detail)pageOptions()}
})};

// Keep file lists compact; opening a list never changes the selected study pages.
for(const kind of ['material','script']){
 const panel=document.getElementById(kind+'-panel'),key='lecture-upload-open:'+kind;
 try{panel.open=localStorage.getItem(key)==='true';}catch{}
 panel.addEventListener('toggle',()=>{try{localStorage.setItem(key,String(panel.open));}catch{}});
}

let renamingJob=null;
function openJobRename(id){const job=S.detail.jobs.find(j=>j.id===id);if(!job)return;renamingJob={id,course:S.cid};$('#rename-job-title').value=job.title||'';$('#rename-job-dialog').showModal();$('#rename-job-title').focus();$('#rename-job-title').select();}
$('#rename-job-form').onsubmit=e=>{e.preventDefault();if(!renamingJob)return;const target=renamingJob,title=$('#rename-job-title').value;safe(async()=>{$('#save-job-title').disabled=true;try{await api('/jobs/'+target.id+'/title',{title},'PUT');$('#rename-job-dialog').close();if(S.cid===target.course){await refreshCourse(true);await refreshJob();}notice('이름을 저장했습니다.');}finally{$('#save-job-title').disabled=false;}});};


