/* Pure view helpers, also exercised by the local Node tests. */
(function(root){
  function badgePositions(notes){
    const used=[];
    return notes.flatMap((n,i)=>{
      if(!n.boxes?.length)return [];
      const b=n.boxes.at(-1),x=Math.max(12,Math.min(988,b[2]*1000+12));
      let y=Math.max(12,Math.min(988,b[1]*1000-3));
      const initial=y;
      for(let k=0;k<6&&used.some(p=>Math.abs(p.x-x)<25&&Math.abs(p.y-y)<25);k++)
        y=Math.max(12,Math.min(988,initial+(k%2===0?1:-1)*26*(Math.floor(k/2)+1)));
      const point={i,x,y};used.push(point);return [point];
    });
  }
  function filterPages(pages,files,chapter){
    return pages.filter(p=>(files===null||files.has(p.file_id))&&(!chapter||(p.chapter_manual||p.chapter_auto)===chapter));
  }
  function rangePages(pages,ranges){
    const chosen=new Set();
    for(const r of ranges){
      if(!Number.isInteger(r.start)||!Number.isInteger(r.end)||r.start<1||r.end<r.start)throw Error('시작·끝 쪽을 올바르게 입력하세요.');
      const available=pages.filter(p=>p.file_id===r.file_id),max=Math.max(0,...available.map(p=>p.number+1));
      if(r.end>max)throw Error(`끝 쪽은 이 파일의 ${max}쪽을 넘을 수 없습니다.`);
      available.filter(p=>p.number+1>=r.start&&p.number+1<=r.end).forEach(p=>chosen.add(p.id));
    }
    return pages.filter(p=>chosen.has(p.id));
  }
  const api={badgePositions,filterPages,rangePages};
  if(typeof module!=='undefined')module.exports=api;else root.NoteUI=api;
})(typeof window==='undefined'?globalThis:window);
