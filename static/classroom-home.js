(() => {
  const embedded = location.pathname === '/classroom';
  if (location.hash !== '#classroom') history.replaceState(null, '', location.pathname + location.search + '#classroom');
  document.addEventListener('DOMContentLoaded', () => {
    if (window.parent !== window && new URLSearchParams(location.search).get('split') === '1') {
      document.querySelector('.workspace-switch').hidden = true;
    }
    document.title = '강의여백';
    document.querySelector('.shell').hidden = false;
    document.querySelector('.space-app-name').hidden = false;
    document.querySelector('.brand').href = embedded ? '/#space' : '#classroom';
    for (const link of document.querySelectorAll('.workspace-switch a')) {
      if (embedded) link.href = '/' + link.hash;
      else link.hidden = true;
    }
  });
})();
