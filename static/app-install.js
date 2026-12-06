/* Installation UI. Study data stays on the authenticated server. */
(() => {
  const button=document.querySelector('#install-app'),dialog=document.querySelector('#install-dialog');
  if (location.pathname === '/classroom') return;
  const standalone=()=>window.matchMedia('(display-mode: standalone)').matches||navigator.standalone===true;
  let pendingPrompt=null;
  button.hidden=standalone();
  window.addEventListener('beforeinstallprompt',event=>{event.preventDefault();pendingPrompt=event;button.hidden=standalone();});
  window.addEventListener('appinstalled',()=>{pendingPrompt=null;button.hidden=true;dialog.close();});
  button.addEventListener('click',async()=>{
    if(pendingPrompt){
      const prompt=pendingPrompt;pendingPrompt=null;
      try{await prompt.prompt();await prompt.userChoice;return;}catch{/* Manual installation remains available. */}
    }
    dialog.showModal();
  });
  document.querySelector('#close-install').addEventListener('click',()=>dialog.close());
  if('serviceWorker' in navigator&&window.isSecureContext){
    navigator.serviceWorker.register('/service-worker.js',{scope:'/'}).catch(()=>{});
  }
})();
