(function(root){
 'use strict';
 const h=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 // Fences are presentation markers, not part of a programming question.
 // Escape the remaining text normally; retain code indentation and literal backticks.
 const questionText=x=>String(x??'').split(/\r?\n/).filter(line=>!(/^[ \t]*(?:`{3,}|~{3,})[ \t]*(?:[a-zA-Z][\w.+#-]*)?[ \t]*$/.test(line))).join('\n');
 const content=x=>h(questionText(x));
 const sessions=new Map();
 let expanded=null,bodyPosition=null,activePlayer=null;
 function navigateByArrow(e){
  if(!['ArrowLeft','ArrowRight'].includes(e.key)||e.defaultPrevented||e.isComposing||e.repeat||e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;
  const target=e.target;
  if(target?.closest?.('input,textarea,select,[role="textbox"],#ai-chat-panel')||target?.isContentEditable)return;
  const el=activePlayer;
  if(!el?.isConnected||!el.getClientRects().length||document.querySelector('dialog[open]'))return;
  const button=el.querySelector(e.key==='ArrowLeft'?'[data-prev]':'[data-next]');
  if(!button)return;
  e.preventDefault();
  if(!button.disabled)button.click();
 }
 function syncViewport(){if(expanded){expanded.style.setProperty('--quiz-viewport-height',(root.visualViewport?.height||root.innerHeight)+'px');}}
 function closeExpanded(){
  if(!expanded)return;
  const el=expanded;expanded=null;el.classList.remove('quiz-expanded','quiz-options-open');el.style.removeProperty('--quiz-viewport-height');
  const button=el.querySelector('[data-expand]');if(button)button.textContent='전체화면으로 풀기';
  if(bodyPosition){document.body.style.position=bodyPosition.position;document.body.style.top=bodyPosition.top;document.body.style.width=bodyPosition.width;document.documentElement.style.overflow=bodyPosition.overflow;document.scrollingElement.scrollTop=bodyPosition.y;bodyPosition=null;}
 }
 function toggleExpanded(el){
  if(expanded===el){closeExpanded();return;}closeExpanded();
  bodyPosition={y:root.scrollY,position:document.body.style.position,top:document.body.style.top,width:document.body.style.width,overflow:document.documentElement.style.overflow};
  document.body.style.position='fixed';document.body.style.top=-bodyPosition.y+'px';document.body.style.width='100%';document.documentElement.style.overflow='hidden';
  expanded=el;el.classList.add('quiz-expanded');el.querySelector('[data-expand]').textContent='전체화면 닫기';syncViewport();
 }
 if(root.addEventListener){root.addEventListener('resize',syncViewport);root.visualViewport?.addEventListener('resize',syncViewport);root.addEventListener('keydown',e=>{if(e.key==='Escape')closeExpanded();else navigateByArrow(e);});}

 const unknown=a=>a?.unknown===true;
 const answered=a=>unknown(a)||(typeof a==='string'?!!a.trim():Array.isArray(a)&&a.length>0);
 const lastGrade=q=>[...(q.quiz?.attempts||[])].reverse().find(a=>a.status==='graded'&&['correct','incorrect'].includes(a.verdict));
 const wasWrong=q=>(q.quiz?.attempts||[]).some(a=>a.verdict==='incorrect');
 function stats(qs){return {correct:qs.filter(q=>lastGrade(q)?.verdict==='correct').length,incorrect:qs.filter(q=>lastGrade(q)?.verdict==='incorrect').length,unanswered:qs.filter(q=>!lastGrade(q)).length,wrong:qs.filter(wasWrong).length};}
 const verdict=a=>a?.status==='pending'?'채점 중':a?.status==='error'?'채점 미완료':a?.verdict==='review'?'채점 보류':unknown(a?.answer)?'모르겠어요 · 복습 필요':({correct:'정답',incorrect:'오답',review:'채점 보류'}[a?.verdict]||'미응답');
 const blank=q=>q.quiz.response_type==='text'?'':[];
 const answerText=(a,spec)=>unknown(a)?'모르겠어요':Array.isArray(a)?a.map(v=>spec.choices.find(c=>c.id===v)?.text||v).join(', '):a;
 function newState(){return {studyPhase:'diagnostic',mode:'immediate',filter:'all',index:0,drafts:new Map(),retry:new Set(),pending:new Set(),tokens:new Map(),local:new Map(),batchDone:new Set(),batchHidden:new Set(),batchFinished:false,batchBusy:false,starring:new Set(),error:''};}
 function stateFor(id){
  if(!sessions.has(id)){
   const s=newState();
   try {const saved=root.localStorage?.getItem('notes-quiz-v3:'+id),v=JSON.parse(saved||root.localStorage?.getItem('notes-quiz-v2:'+id)||'null');s.legacy=!!v&&!saved;if(v){for(const k of ['studyPhase','mode','filter','index','batchFinished'])if(v[k]!==undefined)s[k]=v[k];for(const k of ['drafts','tokens','local'])s[k]=new Map(v[k]||[]);for(const k of ['retry','batchDone','batchHidden'])s[k]=new Set(v[k]||[]);}}catch{}
   sessions.set(id,s);
  }
  return sessions.get(id);
 }
 function persist(id,s){try{root.localStorage?.setItem('notes-quiz-v3:'+id,JSON.stringify({...s,drafts:[...s.drafts],tokens:[...s.tokens],local:[...s.local],retry:[...s.retry],batchDone:[...s.batchDone],batchHidden:[...s.batchHidden],pending:undefined,batchBusy:undefined,starring:undefined}));}catch{}}
 function resetAnswers(s,qs){s.filter='all';s.index=0;s.batchFinished=false;s.error='';s.legacy=false;s.batchDone.clear();s.batchHidden.clear();for(const q of qs){s.retry.add(q.quiz.id);s.tokens.delete(q.quiz.id);s.drafts.set(q.quiz.id,blank(q));}}
 function startBatch(s,qs){s.mode='batch';resetAnswers(s,qs);}
 function switchMode(s,qs,mode){
  s.mode=mode;s.error='';
  if(mode==='batch'){
   for(const q of qs){const id=q.quiz.id,last=q.quiz.attempts.at(-1);if(!s.retry.has(id)&&last?.status==='graded')s.batchDone.add(id);}
   s.batchFinished=qs.length>0&&qs.every(q=>s.batchDone.has(q.quiz.id));
  }
 }
 function recoverLegacy(s,qs){
  if(!s.legacy||!qs.length)return;
  for(const q of qs){const id=q.quiz.id,last=q.quiz.attempts.at(-1);if(last&&!answered(s.drafts.get(id))){s.retry.delete(id);s.drafts.set(id,last.answer);}}
  s.legacy=false;switchMode(s,qs,s.mode);
 }
 function tokenFor(s,id,answer){const fingerprint=JSON.stringify(answer);let t=s.tokens.get(id);if(!t||t.fingerprint!==fingerprint){t={fingerprint,id:crypto.randomUUID()};s.tokens.set(id,t);}return t;}
 function merge(qs,s){for(const q of qs){const as=q.quiz.attempts||(q.quiz.attempts=[]);for(const a of s.local.get(q.quiz.id)||[]){const i=as.findIndex(x=>x.id===a.id);if(i<0)as.push(a);else if(as[i].status==='pending')as[i]=a;}as.sort((a,b)=>a.created-b.created||a.id.localeCompare(b.id));}}
 async function submitOne(ctx,s,q){
  const id=q.quiz.id,answer=s.drafts.get(id),token=tokenFor(s,id,answer);persist(ctx.job.id,s);s.pending.add(id);
  try{const a=await ctx.api(`/jobs/${ctx.job.id}/quiz/${id}/answer`,{answer,request_id:token.id});const local=s.local.get(id)||[],at=local.findIndex(x=>x.id===a.id);if(at<0)local.push(a);else local[at]=a;s.local.set(id,local);s.retry.delete(id);if(a.status==='graded')s.batchDone.add(id);if(s.mode==='batch')s.batchHidden.add(a.id);return a;}
  finally{s.pending.delete(id);persist(ctx.job.id,s);}
 }
 function render(el,ctx){
  activePlayer=el;
  el._quizCtx=ctx;const s=stateFor(ctx.job.id),qs=ctx.questions.filter(q=>q.quiz);merge(qs,s);recoverLegacy(s,qs);
  for(const q of qs){const id=q.quiz.id,last=q.quiz.attempts.at(-1);if(last&&!s.retry.has(id)&&!s.pending.has(id))s.drafts.set(id,last.answer);else if(!s.drafts.has(id))s.drafts.set(id,blank(q));}
  const hidden=s.mode==='batch'&&!s.batchFinished, counts=stats(qs);
  const visible=qs.filter(q=>s.filter==='all'||s.filter==='wrong'&&wasWrong(q)||['first','repeat','unknown','recovered'].includes(s.filter)&&category(q)===s.filter||s.filter==='correct'&&lastGrade(q)?.verdict==='correct'||s.filter==='unanswered'&&!lastGrade(q)||s.filter==='starred'&&q.quiz.starred);
  s.index=Math.max(0,Math.min(s.index,visible.length-1));
  const sig=JSON.stringify([qs,ctx.job.status,s.mode,s.studyPhase,s.filter,s.index,s.batchFinished,s.batchBusy,s.error,[...s.retry],[...s.pending],[...s.batchDone],[...s.batchHidden],[...s.starring]]);
  if(el._quizJob===ctx.job.id&&el._quizSignature===sig)return;
  const pageScroll=document.scrollingElement.scrollTop,stageScroll=el.querySelector('.quiz-stage')?.scrollTop||0,previousQuestion=el.querySelector('.quiz-card')?.dataset.question;
  const focus=el.contains(document.activeElement)?document.activeElement:null,focused=focus?.id,selection=focus?.tagName==='TEXTAREA'?[focus.selectionStart,focus.selectionEnd]:null;
  el._quizJob=ctx.job.id;el._quizSignature=sig;
   const redraw=()=>{persist(ctx.job.id,s);if(el._quizJob===ctx.job.id)render(el,el._quizCtx);};
  const move=i=>{s.index=i;s.error='';redraw();};
  const busy=s.batchBusy||s.pending.size>0||qs.some(q=>q.quiz.attempts.at(-1)?.status==='pending');
  el.innerHTML=`<div class="question-set-head"><strong>${qs.length} / ${ctx.wanted}문제</strong></div>
   <details class="quiz-set-info"><summary>출제 범위 · 채점 안내</summary><p>${h(ctx.range)}</p><p>선택형과 정답 일치는 즉시 채점합니다. 서술형과 다른 표현은 연결된 AI가 채점하며 해당 사용량에 포함됩니다. ‘모르겠어요’는 AI 호출 없이 복습할 문제로 저장합니다.</p></details>
   <div class="quiz-toolbar"><label>채점 방식 <select data-mode ${busy?'disabled':''}><option value="immediate">한 문제씩 바로 확인</option><option value="batch">전체 풀이 후 한 번에 채점</option></select></label><strong class="quiz-totals">풀이 기록 · 정답 ${counts.correct} · 오답 ${counts.incorrect} · 미채점 ${counts.unanswered}</strong>${hidden?'<strong data-draft-count></strong>':''}<div class="quiz-view-controls"><button data-new-batch ${busy||!qs.length?'disabled':''} title="현재 답안과 정답 표시를 비우고 처음부터 풉니다. 풀이 기록과 별표는 유지됩니다.">답안 초기화 · 전체 다시 풀기</button><button data-options aria-expanded="false">풀이 설정</button><button data-expand>전체화면으로 풀기</button></div>
   ${`<label>문제 보기 <select data-filter ${busy?'disabled':''}><option value="all">전체 문제</option><option value="unanswered">미채점</option><option value="wrong">오답 이력 전체</option><option value="first">첫 오답</option><option value="repeat">반복 오답</option><option value="unknown">모르겠어요</option><option value="recovered">다시 맞힌 문제</option><option value="correct">맞힌 문제</option><option value="starred">★ 별표한 문제</option></select></label>`}</div>
   ${s.batchFinished&&s.mode==='batch'?'<div class="quiz-batch-summary" role="status">전체 채점이 끝났습니다. 아래에서 각 문제의 정답과 해설을 확인하세요. 채점 미완료·보류는 오답으로 처리하지 않습니다.</div>':''}
   <section class="quiz-player" aria-label="문제 풀이"><header class="quiz-player-head"><strong>${visible.length?s.index+1:0} / ${visible.length}문제</strong></header><div class="quiz-stage"></div>
   <footer class="quiz-navigation"><button data-prev ${s.index===0||!visible.length?'disabled':''}>← 이전 문제</button><button data-next ${s.index>=visible.length-1?'disabled':''}>다음 문제 →</button></footer><details class="quiz-jump-panel"><summary>문항 이동 · 별표</summary><div class="quiz-jump" aria-label="문항 이동">${visible.map((q,i)=>`<button data-jump="${i}" class="${i===s.index?'active':''}" aria-label="${i+1}번 문제" ${i===s.index?'aria-current="step"':''}>${i+1}${q.quiz.starred?' ★':''}<span data-mark="${q.quiz.id}"></span></button>`).join('')}</div></details>
   ${hidden?`<button class="primary quiz-finish" data-finish ${busy||!qs.length||['queued','running','cancelling'].includes(ctx.job.status)?'disabled':''}>${s.batchBusy?`채점 중… ${s.batchDone.size}/${qs.length}`:'전체 답안 제출 · 한 번에 채점'}</button>`:''}
   <p class="quiz-inline-error" role="alert">${h(s.error)}</p></section>`;
  const countDrafts=()=>{const n=qs.filter(q=>answered(s.drafts.get(q.quiz.id))).length;const counter=el.querySelector('[data-draft-count]');if(counter)counter.textContent=`답안 작성 ${n} / ${qs.length}`;for(const q of visible){const mark=el.querySelector(`[data-mark="${q.quiz.id}"]`);if(mark)mark.textContent=unknown(s.drafts.get(q.quiz.id))?'?':answered(s.drafts.get(q.quiz.id))?'✓':'';}};
  countDrafts();
  el.querySelector('[data-mode]').value=s.mode;
  el.querySelector('[data-mode]').onchange=e=>{switchMode(s,qs,e.target.value);redraw();};
  const filter=el.querySelector('[data-filter]');if(filter){filter.value=s.filter;filter.onchange=()=>{s.filter=filter.value;s.index=0;redraw();};}
  el.querySelector('[data-new-batch]')?.addEventListener('click',()=>{if(busy)return;resetAnswers(s,qs);redraw();ctx.notice('답안과 정답 표시를 초기화했습니다. 기존 풀이 기록과 별표는 유지됩니다.');});
  el.querySelector('[data-expand]').onclick=()=>toggleExpanded(el);
  el.querySelector('[data-options]').onclick=e=>{const open=el.classList.toggle('quiz-options-open');e.target.setAttribute('aria-expanded',String(open));};
  el.querySelector('[data-options]').setAttribute('aria-expanded',String(el.classList.contains('quiz-options-open')));
  if(el.classList.contains('quiz-expanded'))el.querySelector('[data-expand]').textContent='전체화면 닫기';
  el.querySelector('[data-prev]').onclick=()=>move(s.index-1);el.querySelector('[data-next]').onclick=()=>move(s.index+1);
  el.querySelector('[data-prev]').setAttribute('aria-keyshortcuts','ArrowLeft');el.querySelector('[data-next]').setAttribute('aria-keyshortcuts','ArrowRight');
  el.querySelectorAll('[data-jump]').forEach(b=>b.onclick=()=>move(Number(b.dataset.jump)));
  const q=visible[s.index],stage=el.querySelector('.quiz-stage');
  if(!q)stage.innerHTML='<p class="empty-note">이 조건에 해당하는 문제가 없습니다. 완료된 문제부터 표시됩니다.</p>';
  else{
   const spec=q.quiz,id=spec.id,attempts=spec.attempts,last=attempts.at(-1),pending=s.pending.has(id)||last?.status==='pending';
   const history=hidden?attempts.filter(a=>!s.batchHidden.has(a.id)):attempts;
   const showResult=!hidden&&last&&last.status!=='pending'&&!s.retry.has(id),locked=s.batchBusy||pending||showResult||hidden&&s.batchDone.has(id),draft=s.drafts.get(id);
   stage.innerHTML=`<article class="practice-question quiz-card" data-question="${id}"><div class="quiz-card-tools">${q.format?`<span class="format-chip">${h(q.format)}</span>`:''}<button type="button" class="quiz-star" data-star aria-pressed="${!!spec.starred}" aria-label="${spec.starred?'별표 해제':'별표 저장'}" ${s.starring.has(id)?'disabled':''}>${spec.starred?'★ 별표됨':'☆ 별표'}</button></div><h3 tabindex="-1">${qs.indexOf(q)+1}. ${content(q.question)}</h3>
    ${q.exam_part?`<p class="subtle">${h(q.exam_part)}</p>`:''}<details class="question-sources"><summary>문제 출처</summary>${(q.source_page_ids||[]).map(pid=>{const u=ctx.units.find(u=>u.page_id===pid);return h(u?`${u.file_name} · ${(u.number??0)+1}쪽`:'삭제된 자료');}).join(' / ')}</details>
    <form>${spec.answer_status==='review'?'<p class="quiz-feedback review"><strong>정답 검토 필요</strong> · 답안은 저장되며 자동 채점에서 제외됩니다.</p>':''}<fieldset ${locked?'disabled':''}><legend>${spec.response_type==='multiple_choice'?'답을 모두 고르세요':'내 답안'}</legend>${spec.response_type==='text'?`<textarea id="answer-${id}" aria-label="${qs.indexOf(q)+1}번 답안" rows="4" maxlength="8000" placeholder="답을 입력하세요">${h(unknown(draft)?'':draft)}</textarea>`:spec.choices.map((c,i)=>`<label class="quiz-choice"><input id="answer-${id}-${i}" type="${spec.response_type==='multiple_choice'?'checkbox':'radio'}" name="answer-${id}" value="${h(c.id)}" ${Array.isArray(draft)&&draft.includes(c.id)?'checked':''}><span>${content(c.text)}</span></label>`).join('')}
    <label class="quiz-choice quiz-unknown"><input type="checkbox" data-unknown ${unknown(draft)?'checked':''}> <span>모르겠어요 <small>정답·해설을 보고 복습할게요</small></span></label></fieldset>
    ${!hidden?`<button type="submit" class="primary" ${locked?'disabled':''}>${pending?'채점 중…':spec.answer_status==='review'?'답안 저장·해설 보기':'정답 확인'}</button>`:'<p class="subtle">답을 고르거나 입력한 뒤 다음 문제로 이동하세요.</p>'}</form>
    ${showResult?`<div class="quiz-feedback ${last.verdict||last.status}" role="status"><strong>${h(verdict(last))}</strong><p>${content(last.feedback)}</p>${last.status==='graded'?`<p class="answer"><strong>${spec.answer_status==='review'?'검토할 답안':'모범 답안'}</strong> ${content(q.answer)}</p><p class="explanation">${content(q.explanation)}</p>${q.answer_reviewed_at?`<details><summary>강의자료·스크립트 재검토 근거</summary>${(q.answer_sources||[]).map(r=>`<p><strong>${h(r.name)} · ${h(r.location)}</strong><br>${content(r.quote)}</p>`).join('')||'<p>답을 확정할 근거가 충분하지 않습니다.</p>'}</details>`:''}`:''}<button data-retry>${last.status==='error'?'채점 다시 시도':'다시 풀기'}</button></div>`:''}
    ${hidden&&s.batchDone.has(id)?'<p class="subtle">이미 채점한 답안입니다. 기존 기록을 유지하며 전체 제출 시 중복 채점하지 않습니다.</p>':''}
    ${history.length?`<details class="quiz-history"><summary>풀이 기록 ${history.length}회</summary><ol>${[...history].reverse().map(a=>`<li><strong>${h(verdict(a))}</strong> · ${h(new Date(a.created*1000).toLocaleString('ko-KR'))}<p>내 답: ${h(answerText(a.answer,spec))}</p>${a.feedback?`<p>${content(a.feedback)}</p>`:''}</li>`).join('')}</ol></details>`:''}</article>`;
   stage.querySelector('[data-star]').onclick=async()=>{
    if(s.starring.has(id))return;s.starring.add(id);s.error='';redraw();
    try{const value=await ctx.api(`/jobs/${ctx.job.id}/quiz/${id}/star`,{starred:!spec.starred});spec.starred=value.starred;
     if(el._quizJob===ctx.job.id){const current=el._quizCtx.questions.find(x=>x.quiz?.id===id);if(current)current.quiz.starred=value.starred;}
    }catch(err){s.error='별표를 저장하지 못했습니다. '+err.message;ctx.notice(s.error);}finally{s.starring.delete(id);redraw();}
   };
   const form=stage.querySelector('form');
   form.oninput=e=>{
    if(e.target.matches('[data-unknown]')){if(e.target.checked){s.drafts.set(id,{unknown:true});form.querySelectorAll('input:not([data-unknown])').forEach(x=>x.checked=false);if(form.querySelector('textarea'))form.querySelector('textarea').value='';}else s.drafts.set(id,blank(q));}
    else {form.querySelector('[data-unknown]').checked=false;s.drafts.set(id,spec.response_type==='text'?form.querySelector('textarea').value:[...form.querySelectorAll('input:not([data-unknown]):checked')].map(x=>x.value));}
    s.error='';persist(ctx.job.id,s);countDrafts();el.querySelector('[role=alert]').textContent='';
   };
   stage.querySelector('[data-retry]')?.addEventListener('click',()=>{s.retry.add(id);s.batchDone.delete(id);s.tokens.delete(id);s.mode='immediate';s.batchFinished=false;if(last.status!=='error')s.drafts.set(id,blank(q));redraw();});
   form.onsubmit=async e=>{e.preventDefault();if(hidden||locked||s.pending.has(id))return;if(!answered(s.drafts.get(id))){s.error='답을 입력·선택하거나 모르겠어요를 골라 주세요.';redraw();return;}s.error='';const work=submitOne(ctx,s,q);redraw();try{await work;}catch(err){s.error=err.message;ctx.notice(err.message);}finally{redraw();}};
  }
  el.querySelector('[data-finish]')?.addEventListener('click',async()=>{
   if(s.batchBusy||s.pending.size)return;
   const missing=qs.findIndex(q=>!answered(s.drafts.get(q.quiz.id)));
   if(missing>=0){s.error=`${missing+1}번에 답을 입력하거나 모르겠어요를 선택해 주세요.`;s.filter='all';s.index=missing;redraw();return;}
   s.batchBusy=true;s.error='';redraw();
   try {for(const question of qs){if(s.batchDone.has(question.quiz.id))continue;await submitOne(ctx,s,question);redraw();}s.batchFinished=true;s.index=0;s.filter='all';}
   catch(err){s.error='채점이 중단됐습니다. 다시 제출하면 완료한 문제는 건너뜁니다. '+err.message;ctx.notice(s.error);}
   finally{s.batchBusy=false;redraw();}
  });
  const currentQuestion=el.querySelector('.quiz-card')?.dataset.question;if(previousQuestion===currentQuestion)stage.scrollTop=stageScroll;
  if(!expanded&&document.scrollingElement.scrollTop!==pageScroll)document.scrollingElement.scrollTop=pageScroll;
  if(focused&&previousQuestion===currentQuestion){const next=document.getElementById(focused);if(next&&!next.disabled){next.focus({preventScroll:true});if(selection)next.setSelectionRange(...selection);}}
 }
 const api={questionText,render,stats,lastGrade,wasWrong,unknown,answered,newState,resetAnswers,startBatch,switchMode,recoverLegacy,tokenFor,closeExpanded};if(typeof module!=='undefined')module.exports=api;else root.QuizUI=api;
})(typeof window==='undefined'?globalThis:window);
