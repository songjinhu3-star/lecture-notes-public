const {chromium} = require('playwright');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const id = 'pi-local-chatgpt';
    let selected = '';
    let connected = true;
    await page.route('**/api/chatgpt/**', async route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith('/status')) {
        return route.fulfill({json: {accounts: connected ? [{id, connected}] : [],
          active_account: id, using_subscription: !!selected && connected}});
      }
      if (path.includes('/models/')) {
        return route.fulfill({json: {models: [{id: 'test-model', name: '테스트 모델', isDefault: true}]}});
      }
      if (path.endsWith('/activate')) {
        const body = route.request().postDataJSON();
        assert.deepEqual(body, {account_id: id, model: 'test-model',
          task_models: {notes: 'test-model', examples: 'test-model', summary: 'test-model'}});
        selected = body.model;
        return route.fulfill({json: {ok: true}});
      }
      throw new Error('Unexpected classroom route: ' + path);
    });
    await page.route('**/api/settings', route => route.fulfill({
      json: {settings: {provider: 'chatgpt', detail_model: selected, subscription_task_models: {}}}
    }));
    await page.route('**/api/study-workspace/providers', route => route.fulfill({json: []}));
    await page.goto(process.env.ROOST_TEST_URL || 'http://127.0.0.1:8765/');
    await page.evaluate(() => window.SubscriptionUI.open());
    await page.waitForFunction(() => !document.getElementById('chatgpt-use').disabled);
    assert.equal(await page.locator('#chatgpt-model').inputValue(), 'test-model');
    await page.locator('#chatgpt-use').click();
    await page.waitForFunction(() => document.getElementById('chatgpt-message').textContent.includes('저장했습니다'));
    assert.equal(selected, 'test-model');
    connected = false;
    await page.locator('#chatgpt-refresh').click();
    await page.waitForFunction(() => document.getElementById('provider-state').textContent === '로그인 필요');
    assert.equal(await page.locator('#chatgpt-use').isDisabled(), true);
    console.log('PASS classroom Pi model selection, activation, and disconnected state');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
