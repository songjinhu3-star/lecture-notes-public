(() => {
  const wide=matchMedia('(min-width:800px)');
  const room=document.querySelector('#room-navigation'), drawer=document.querySelector('#workspace-drawer');
  const pane=document.querySelector('#study-desk'), layout=drawer?.querySelector('.drawer-layout');
  for(const [id,box,grip] of [['room',room,room.appendChild(document.createElement('div'))],['agent',drawer,drawer?.querySelector('.drawer-grip')]]){
    if (!grip) continue;
    const botMode=()=>id==='agent'&&layout.classList.contains('bs-mode');
    const key=()=>'lecture.width.'+(botMode()?'bots':id)+(wide.matches?'.wide':'.narrow');
    grip.classList.add('side-width-grip');
    grip.tabIndex=0;
    grip.setAttribute('role','separator');
    grip.setAttribute('aria-orientation','vertical');
    let drag=null;
    function bounds(){
      const available=id==='agent'?(pane.clientWidth||innerWidth):innerWidth;
      const max=botMode()&&!wide.matches
        ?Math.min(320,Math.floor(available*.75))
        :Math.max(90,Math.min(520,Math.floor(available*(wide.matches?.55:.9))));
      return [Math.min(max,botMode()?88:170),max];
    }
    function describe(width,min,max){
      const compact=botMode()&&width<216;
      if(id==='agent')drawer.classList.toggle('bs-compact',compact);
      const label=botMode()?'봇':id==='room'?'강의실':'에이전트';
      grip.setAttribute('aria-label',label+' 사이드바 너비');
      grip.setAttribute('aria-valuemin',min);
      grip.setAttribute('aria-valuemax',max);
      grip.setAttribute('aria-valuenow',width);
      grip.setAttribute('aria-valuetext',width+'픽셀'+(compact?' · 아이콘 보기':''));
    }
    function apply(n){
      const [min,max]=bounds(), width=Math.round(Math.max(min,Math.min(max,n)));
      if(id==='room')document.body.style.setProperty('--room-width',width+'px');
      else{box.style.width=width+'px';pane.style.setProperty('--panel',width+'px')}
      describe(width,min,max);
      return width;
    }
    function expandedWidth(){
      const saved=Number(localStorage.getItem(key()+'.expanded'))||Number(localStorage.getItem(key()));
      const fallback=wide.matches?268:bounds()[1];
      return Math.min(bounds()[1], saved>=216?saved:fallback);
    }
    function draggedWidth(x){
      const delta=x-drag.x;
      if(!botMode())return drag.width+delta;
      if(delta<=-32)return bounds()[0];
      if(delta>=32)return expandedWidth();
      return drag.width;
    }
    function save(width){
      const value=apply(width);
      localStorage.setItem(key(),value);
      if(botMode()&&value>=216)localStorage.setItem(key()+'.expanded',value);
    }
    function restore(){
      if(drag||!box.clientWidth)return;
      const value=Number(localStorage.getItem(key()));
      if(botMode()){apply(value>0&&value<216?bounds()[0]:expandedWidth());return}
      if(value>0){apply(value);return}
      if(id==='room')document.body.style.removeProperty('--room-width');
      else{pane.style.removeProperty('--panel');box.style.removeProperty('width')}
      describe(box.offsetWidth,...bounds());
    }
    grip.onpointerdown=e=>{
      if(!e.isPrimary||e.button!==0)return;
      e.preventDefault();drag={x:e.clientX,id:e.pointerId,width:box.offsetWidth};
      grip.setPointerCapture(e.pointerId);
    };
    grip.onpointermove=e=>{if(drag?.id===e.pointerId)apply(draggedWidth(e.clientX))};
    grip.onpointerup=e=>{
      if(drag?.id!==e.pointerId)return;
      save(draggedWidth(e.clientX));drag=null;
    };
    grip.onpointercancel=grip.onlostpointercapture=()=>{if(drag){drag=null;restore()}};
    grip.onkeydown=e=>{
      const [min,max]=bounds();
      const widths=botMode()?{ArrowLeft:min,ArrowRight:expandedWidth(),Home:min,End:expandedWidth()}
        :{ArrowLeft:box.offsetWidth-12,ArrowRight:box.offsetWidth+12,Home:min,End:max};
      if(Object.hasOwn(widths,e.key)){e.preventDefault();save(widths[e.key])}
    };
    if(id==='agent'){
      layout.addEventListener('bot-toggle-width',()=>save(drawer.classList.contains('bs-compact')?expandedWidth():bounds()[0]));
      new MutationObserver(restore).observe(layout,{attributes:true,attributeFilter:['class']});
    }
    window.addEventListener('resize',restore);window.addEventListener('hashchange',restore);
    new MutationObserver(restore).observe(id==='room'?document.body:drawer,{attributes:true,attributeFilter:[id==='room'?'class':'open']});
    restore();
  }
})();
