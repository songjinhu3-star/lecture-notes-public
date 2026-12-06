(() => {
  'use strict';

  const get = id => document.getElementById(id);
  const dialog = get('chatgpt-dialog');
  const message = get('chatgpt-message');
  const state = get('provider-state');
  const auth = get('provider-auth');
  const modelCount = get('provider-model-count');
  const active = get('provider-active');
  const refreshButton = get('chatgpt-refresh');
  const fields = get('provider-model-fields');
  const save = get('chatgpt-use');
  const tasks = ['notes', 'summary', 'examples'];
  const selects = Object.fromEntries(['model', ...tasks].map(key => [key, get('chatgpt-' + key)]));
  let accountId = '';
  let saved = {};
  let busy = false;
  let openChatSettings;
  const addProvider = get('provider-add');
  const providerList = get('provider-list');
  let providerRows = [];
  let showCatalog = false;
  let providerLoad = null;

  function providerButton(label, action) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = label;
    button.onclick = action;
    return button;
  }

  function renderProviders() {
    const rows = providerRows.filter(provider => provider.enabled || showCatalog);
    addProvider.setAttribute('aria-expanded', String(showCatalog));
    addProvider.textContent = showCatalog ? '목록 접기' : '＋ 추가';
    providerList.replaceChildren();
    for (const provider of rows) {
      const entry = document.createElement('div');
      entry.className = 'provider-entry';
      const header = document.createElement('div');
      header.className = 'provider-entry-main';
      const label = document.createElement('span');
      const title = document.createElement('strong');
      title.textContent = provider.name;
      const detail = document.createElement('small');
      detail.textContent = provider.status === 'ready'
        ? '로그인 확인 · 모델 ' + provider.models + '개'
        : provider.status === 'login' ? '로그인 필요' : 'Pi 상태 확인 필요';
      label.append(title, detail);
      const change = providerButton(provider.enabled ? '목록에서 제거' : '추가', async () => {
        change.disabled = true;
        try {
          await api('/study-workspace/providers', {id: provider.id, enabled: !provider.enabled});
          setMessage(provider.enabled ? '에이전트 선택 목록에서 제거했습니다.' : '프로바이더를 추가했습니다.');
          await refreshProviders(true);
        } catch {
          change.disabled = false;
          setMessage('프로바이더 목록을 변경하지 못했습니다.', true);
        }
      });
      change.setAttribute('aria-label', provider.name + (provider.enabled ? ' 목록에서 제거' : ' 추가'));
      header.append(label, change);
      entry.append(header);
      if (provider.enabled && provider.status !== 'ready') {
        const help = document.createElement('p');
        help.textContent = '서버 PC의 PowerShell에서 아래 로그인 명령을 실행한 뒤 연결을 확인하세요.';
        const command = document.createElement('code');
        command.textContent = provider.command;
        const copy = providerButton('PowerShell 명령 복사', async () => {
          try {
            await navigator.clipboard.writeText(provider.powershell);
            setMessage('PowerShell 명령을 복사했습니다.');
          } catch {
            command.textContent = provider.powershell;
          }
        });
        entry.append(help, command, copy);
      }
      providerList.append(entry);
    }
  }

  function refreshProviders(notify = false) {
    if (document.documentElement.hasAttribute('data-classroom-app')) return Promise.resolve();
    if (!providerLoad) {
      providerLoad = api('/study-workspace/providers').then(rows => {
        providerRows = rows;
        renderProviders();
      }).catch(() => {
        providerList.textContent = '프로바이더 목록을 확인하지 못했습니다. 연결 확인을 눌러 다시 시도하세요.';
      }).finally(() => { providerLoad = null; });
    }
    return providerLoad.then(() => {
      if (notify) window.dispatchEvent(new Event('desk-providers-changed'));
    });
  }

  function badge(kind, text) {
    state.dataset.state = kind;
    state.textContent = text;
  }

  function setMessage(text, error = false) {
    message.textContent = text;
    message.classList.toggle('provider-error', error);
  }

  function selection() {
    return Object.fromEntries(Object.entries(selects).map(([key, select]) => [key, select.value]));
  }

  function updateControls() {
    refreshButton.disabled = busy;
    fields.disabled = busy || !accountId || !selects.model.options.length;
    save.disabled = fields.disabled || !Object.entries(selection()).some(([key, value]) => value !== saved[key]);
  }

  async function refresh(preserveEdits = false) {
    if (busy) return;
    const priorAccount = accountId;
    const draft = preserveEdits ? selection() : {};
    const previous = saved;
    busy = true;
    updateControls();
    badge('waiting', '확인 중');
    auth.textContent = modelCount.textContent = active.textContent = '확인 중';
    setMessage('');
    try {
      const status = await api('/chatgpt/status');
      const connected = status.accounts.filter(account => account.connected);
      const account = connected.find(item => item.id === status.active_account) ?? connected[0];
      accountId = account?.id ?? '';
      auth.textContent = account ? '로그인 확인됨' : '로그인 필요';
      active.textContent = status.using_subscription ? 'ChatGPT 구독 사용 중' : '구독 미선택';
      if (!account) {
        badge('attention', '로그인 필요');
        modelCount.textContent = '조회할 수 없음';
        setMessage('서버 PC의 Pi에서 ChatGPT에 로그인한 뒤 연결을 확인하세요.');
        return;
      }

      badge('ready', '연결됨');
      const [{models}, {settings}] = await Promise.all([
        api('/chatgpt/models/' + encodeURIComponent(account.id)), api('/settings')
      ]);
      modelCount.textContent = models.length ? models.length + '개' : '없음';
      if (!models.length) {
        badge('attention', '모델 확인 필요');
        accountId = '';
        setMessage('사용 가능한 구독 모델을 찾지 못했습니다.', true);
        return;
      }
      const available = new Set(models.map(model => model.id));
      const fallback = models.find(model => model.isDefault)?.id ?? models[0].id;
      saved = {model: settings.detail_model ?? fallback};
      for (const task of tasks) {
        saved[task] = settings.subscription_task_models?.[task] ?? saved.model;
      }
      const defaultModel = available.has(saved.model) ? saved.model : fallback;
      for (const [key, select] of Object.entries(selects)) {
        select.replaceChildren(...models.map(model => new Option(model.name ?? model.id, model.id)));
        select.value = priorAccount === accountId && draft[key] !== previous[key] && available.has(draft[key])
          ? draft[key] : available.has(saved[key]) ? saved[key] : defaultModel;
      }
      setMessage('변경 사항은 새 작업부터 적용됩니다.');
    } catch {
      badge('attention', accountId ? '모델 확인 필요' : '확인 실패');
      if (!accountId) auth.textContent = active.textContent = '확인할 수 없음';
      accountId = '';
      modelCount.textContent = '조회 실패';
      setMessage('연결 상태 또는 모델 목록을 불러오지 못했습니다. 다시 연결을 확인해 주세요.', true);
    } finally {
      if (!accountId) for (const select of Object.values(selects)) select.replaceChildren();
      busy = false;
      updateControls();
    }
  }

  function open(chatSettings) {
    if (typeof chatSettings === 'function') openChatSettings = chatSettings;
    get('provider-chat-model').parentElement.hidden = !openChatSettings;
    if (dialog.open) return;
    dialog.showModal();
    refresh();
    refreshProviders();
  }

  get('open-chatgpt').onclick = () => open();
  get('chatgpt-close').onclick = () => dialog.close();
  refreshButton.onclick = () => Promise.all([refresh(true), refreshProviders(true)]);
  addProvider.onclick = () => {
    showCatalog = !showCatalog;
    renderProviders();
    if (showCatalog && !providerRows.length) {
      providerList.textContent = '프로바이더를 확인하는 중…';
      refreshProviders();
    }
  };
  get('provider-chat-model').onclick = () => {
    dialog.close();
    openChatSettings?.();
  };
  for (const select of Object.values(selects)) select.onchange = updateControls;
  get('provider-model-form').onsubmit = async event => {
    event.preventDefault();
    if (save.disabled) return;
    const values = selection();
    const taskModels = Object.fromEntries(tasks.map(key => [key, values[key]]));
    busy = true;
    updateControls();
    setMessage('저장 중…');
    try {
      await api('/chatgpt/activate', {account_id: accountId, model: values.model, task_models: taskModels});
      saved = values;
      setMessage('저장했습니다. 새 작업부터 적용됩니다.');
    } catch {
      setMessage('모델 설정을 저장하지 못했습니다. 연결 상태를 확인해 주세요.', true);
    } finally {
      busy = false;
      updateControls();
    }
  };

  window.SubscriptionUI = {open};
})();
