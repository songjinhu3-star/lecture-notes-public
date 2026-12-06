(() => {
  'use strict';
  const sidebar = document.querySelector('.shell > .sidebar');
  const drawer = document.querySelector('#workspace-drawer');
  const drawerButton = document.querySelector('#drawer-open');
  const toggle = document.createElement('button');
  const wide = matchMedia('(min-width:800px)');
  let roomOpen = wide.matches;
  sidebar.id = 'room-navigation';
  toggle.id = 'mode-sidebar-toggle';
  toggle.type = 'button';
  toggle.innerHTML = drawerButton?.innerHTML ?? '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M10 4v16"/></svg>';
  document.querySelector('.app-topbar').prepend(toggle);

  const agentVisible = () => ['#agent', '#split'].includes(location.hash);
  function sync() {
    const agent = agentVisible();
    const open = agent ? drawer.open : roomOpen;
    toggle.hidden = ['#space','#harness'].includes(location.hash);
    toggle.setAttribute('aria-controls', agent ? drawer.id : sidebar.id);
    toggle.setAttribute('aria-expanded', String(open));
    toggle.title = (agent ? '에이전트' : '강의여백') + ' 사이드바 ' + (open ? '접기' : '열기');
    toggle.setAttribute('aria-label', toggle.title);
    document.body.classList.toggle('room-menu-closed', !roomOpen);
  }
  toggle.onclick = () => {
    if (agentVisible()) drawerButton.click();
    else roomOpen = !roomOpen;
    sync();
  };
  wide.addEventListener('change', () => { roomOpen = wide.matches; sync(); });
  window.addEventListener('hashchange', () => {
    if (!wide.matches) roomOpen = false;
    sync();
  });
  document.addEventListener('keydown', event => {
    if (location.hash === '#classroom' && !wide.matches && roomOpen &&
        event.key === 'Escape' && !document.querySelector('dialog:modal')) {
      roomOpen = false;
      sync();
      toggle.focus();
    }
  });
  document.addEventListener('click', event => {
    if (location.hash !== '#classroom' || wide.matches || !roomOpen ||
        sidebar.contains(event.target) || event.target.closest('dialog,.app-topbar')) return;
    event.preventDefault();
    event.stopPropagation();
    roomOpen = false;
    sync();
    toggle.focus({preventScroll:true});
  }, true);
  sidebar.addEventListener('click', event => {
    if (!wide.matches && event.target.closest('#courses button[data-course]')) {
      roomOpen = false;
      sync();
    }
  });
  if (drawer) new MutationObserver(sync).observe(drawer, {attributes:true, attributeFilter:['open']});
  sync();
})();
