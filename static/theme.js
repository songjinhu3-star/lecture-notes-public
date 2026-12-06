(() => {
  'use strict';
  const key = 'classroom.theme';
  const choices = {green: '#294e3d', light: '#ffffff', dark: '#191b20'};
  const root = document.documentElement;
  const themeColor = document.querySelector('meta[name="theme-color"]');

  function apply(value) {
    const theme = Object.hasOwn(choices, value) ? value : 'green';
    root.dataset.theme = theme;
    const picker = document.getElementById('classroom-theme');
    if (picker) picker.value = theme;
    if (themeColor) themeColor.content = choices[theme];
  }

  try { apply(localStorage.getItem(key) ?? localStorage.getItem('lecture-margin.theme')); } catch { apply('green'); }
  if (root.hasAttribute('data-roost-app')) {
    root.classList.add('roost-starting');
    document.addEventListener('DOMContentLoaded', () => root.classList.remove('roost-starting'), {once:true});
  }
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) apply(event.newValue);
  });

  document.addEventListener('DOMContentLoaded', () => {
    const picker = document.getElementById('classroom-theme');
    if (!picker) return;
    picker.value = root.dataset.theme;
    picker.addEventListener('change', () => window.lectureTheme.set(picker.value));
  });

  window.lectureTheme = {
    get: () => root.dataset.theme,
    set(value) {
      apply(value);
      try { localStorage.setItem(key, root.dataset.theme); } catch { /* Keep the current appearance. */ }
    },
  };
})();
