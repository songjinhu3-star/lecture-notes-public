(() => {
  const topbar=document.querySelector('.app-topbar');
  const threshold=72;
  let start=null, indicator=null, distance=0;

  function reset(){
    start=null;distance=0;indicator?.remove();indicator=null;
    document.removeEventListener('touchmove',move,true);
  }
  function move(event){
    if(event.touches.length!==1 || !start){reset();return;}
    const touch=event.touches[0],dy=touch.clientY-start.y,dx=Math.abs(touch.clientX-start.x);
    if(touch.identifier!==start.id || dy<0 || dx>Math.max(10,dy) || document.querySelector('.split-preview')){reset();return;}
    if(dy<6 && !indicator)return;
    if(!event.cancelable){reset();return;}
    event.preventDefault();
    distance=dy;
    if(!indicator){
      indicator=document.createElement('div');
      indicator.className='pull-refresh-indicator';
      indicator.setAttribute('role','progressbar');
      indicator.setAttribute('aria-label','새로고침');
      indicator.setAttribute('aria-valuemin','0');
      indicator.setAttribute('aria-valuemax','100');
      indicator.innerHTML='<svg viewBox="0 0 28 28" aria-hidden="true"><circle class="track" cx="14" cy="14" r="10"/><circle class="arc" cx="14" cy="14" r="10" pathLength="100"/></svg>';
      document.body.append(indicator);
    }
    const progress=Math.min(100,100*dy/threshold);
    indicator.style.setProperty('--pull-offset',String(100-progress));
    indicator.setAttribute('aria-valuenow',String(Math.floor(progress)));
    indicator.style.top=Math.min(72,Math.max(8,dy*.55))+'px';
  }
  document.addEventListener('touchstart',event=>{
    reset();
    if(event.touches.length!==1 || !topbar || window.visualViewport?.scale>1)return;
    const touch=event.touches[0],target=event.target;
    if(touch.clientY>Math.max(84,topbar.getBoundingClientRect().bottom+32) ||
       document.querySelector('dialog:modal,:popover-open') ||
       target.closest('input,textarea,select,[contenteditable=true],.workspace-pty,#workspace-drawer,#work-panel'))return;
    if(!topbar.contains(target)){
      for(let el=target;el instanceof Element;el=el.parentElement)if(el.scrollTop>1)return;
    }
    start={x:touch.clientX,y:touch.clientY,id:touch.identifier};
    document.addEventListener('touchmove',move,{capture:true,passive:false});
  },{capture:true,passive:true});
  document.addEventListener('touchend',event=>{
    if(!start)return;
    const reload=!event.touches.length && distance>=threshold;
    if(reload && event.cancelable)event.preventDefault();
    if(reload){
      start=null;
      document.removeEventListener('touchmove',move,true);
      indicator.classList.add('loading');
      location.reload();
    }else reset();
  },{capture:true,passive:false});
  document.addEventListener('touchcancel',reset,true);
  window.addEventListener('pagehide',reset);
})();
