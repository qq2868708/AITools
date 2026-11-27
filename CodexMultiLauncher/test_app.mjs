import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
import { test } from 'node:test';

async function loadApp() {
  const elements = new Map();
  const document = {
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, { addEventListener() {}, classList: { toggle() {} } });
      return elements.get(selector);
    },
    querySelectorAll() { return []; },
  };
  const context = vm.createContext({ document, console, encodeURIComponent,
    window: { clearTimeout() {}, setTimeout() {}, setInterval() {} },
    fetch: async () => ({ ok: true, json: async () => ({ profiles: [], dataRoot: '' }) }),
  });
  vm.runInContext(await readFile(new URL('./app.js', import.meta.url), 'utf8'), context);
  await vm.runInContext('refreshPromise', context);
  vm.runInContext('render = () => {};', context);
  return context;
}

test('turning off calls stop without validating or saving edited configuration', async () => {
  const app = await loadApp();
  const requests = [];
  app.fetch = async (url, options) => {
    requests.push([url, options?.method]);
    return { ok: true, json: async () => ({ profiles: [], dataRoot: '' }) };
  };
  app.card = { dataset: { id: 'import-tokenapi' }, querySelector(selector) {
    assert.equal(selector, '.enabled', 'stopping must not read configuration fields');
    return { checked: false };
  } };
  await vm.runInContext('toggleRuntime(card)', app);
  assert.deepEqual(requests.map(([url]) => url), ['/api/profiles/import-tokenapi/stop', '/api/state']);
});

test('polling cannot redraw a card while its runtime request is pending', async () => {
  const app = await loadApp();
  let release;
  let redraws = 0;
  app.render = () => { redraws += 1; };
  app.fetch = async (url) => {
    if (url.endsWith('/stop')) await new Promise(resolve => { release = resolve; });
    return { ok: true, json: async () => ({ profiles: [], dataRoot: '' }) };
  };
  app.card = { dataset: { id: 'imported' }, querySelector() { return { checked: false }; } };
  const operation = vm.runInContext('toggleRuntime(card)', app);
  await vm.runInContext('refresh()', app);
  assert.equal(redraws, 0);
  release();
  await operation;
  assert.equal(redraws, 1);
});

test('a state response started before an operation cannot overwrite that operation', async () => {
  const app = await loadApp();
  let release;
  let redraws = 0;
  app.render = () => { redraws += 1; };
  app.fetch = async () => {
    await new Promise(resolve => { release = resolve; });
    return { ok: true, json: async () => ({ profiles: [], dataRoot: '' }) };
  };
  const refresh = vm.runInContext('refresh()', app);
  vm.runInContext('runtimeOperationCount += 1', app);
  release();
  await refresh;
  assert.equal(redraws, 0);
});

test('a disconnected service disables stale switches and reports recovery instructions', async () => {
  const app = await loadApp();
  const toggle = { disabled: false };
  const status = { textContent: '运行中' };
  app.document.querySelectorAll = selector => selector.endsWith('.enabled') ? [toggle] : [status];
  app.fetch = async () => { throw new TypeError('Failed to fetch'); };
  await vm.runInContext('refresh()', app);
  assert.equal(toggle.disabled, true);
  assert.equal(status.textContent, '连接已断开');
  assert.match(app.document.querySelector('#toast').textContent, /start.bat/);
  app.fetch = async () => ({ ok: true, json: async () => ({ profiles: [], dataRoot: '' }) });
  await vm.runInContext('refresh()', app);
  assert.equal(app.document.querySelector('#toast').textContent, '');
});

test('imported cards show actual provider and source file with read-only API fields', async () => {
  const app = await loadApp();
  app.profile = { id: 'import-sub2api', name: '默认实例（.codex）', usesSourceConfig: true,
    provider: 'HE_Gateway', baseUrl: 'https://current.invalid/v1', model: 'current-model',
    reasoningEffort: 'ultra', wireApi: 'responses', configPath: 'C:\\original\\config.toml',
    authSource: '配置文件 Bearer Token', authStatus: '已配置', contextWindow: 280000,
    autoCompactTokenLimit: 240000 };
  const html = vm.runInContext('profileTemplate(profile)', app);
  assert.match(html, /HE_Gateway · https:\/\/current.invalid\/v1 · current-model/);
  assert.match(html, /C:\\original\\config.toml/);
  assert.match(html, /class="baseUrl"[^>]+ readonly/);
  assert.match(html, /class="reasoningEffort" disabled/);
  assert.match(html, /配置文件 Bearer Token/);
  assert.match(html, /280000/);
  assert.match(html, /240000/);
  assert.doesNotMatch(html, /class="token"/);
});

test('imported card saves only launcher metadata', async () => {
  const app = await loadApp();
  vm.runInContext('state.profiles = [{ id: "imported", usesSourceConfig: true }]', app);
  app.card = { dataset: { id: 'imported' }, querySelector(selector) {
    const fields = { '.name': { value: 'Name' }, '.workspace': { value: 'C:\\work' },
      '.executablePath': { value: '' }, '.enabled': { checked: false } };
    if (selector === '.iconKey') return { value: 'codex-green' };
    assert.ok(selector in fields, 'saving an imported card must not read API or token fields');
    return fields[selector];
  } };
  const payload = JSON.parse(vm.runInContext('JSON.stringify(collect(card))', app));
  assert.deepEqual(payload, { id: 'imported', name: 'Name', workspace: 'C:\\work', executablePath: '', enabled: false, iconKey: 'codex-green' });
});

test('config errors replace the API summary and are escaped', async () => {
  const app = await loadApp();
  app.profile = { id: 'bad', usesSourceConfig: true, configError: '<unreadable>',
    baseUrl: 'https://stale.invalid', model: 'stale-model' };
  const html = vm.runInContext('profileTemplate(profile)', app);
  assert.match(html, /class="meta config-error"/);
  assert.match(html, /&lt;unreadable&gt;/);
  assert.doesNotMatch(html, /<unreadable>/);
});

test('new cards retain editable API fields and token input', async () => {
  const app = await loadApp();
  app.profile = { id: 'new', baseUrl: 'https://new.invalid', model: 'model', reasoningEffort: 'xhigh' };
  const html = vm.runInContext('profileTemplate(profile)', app);
  assert.match(html, /class="token"/);
  assert.doesNotMatch(html, /class="baseUrl"[^>]+ readonly/);
});

test('preset picker previews all server presets and identifies the applied selection', async () => {
  const app = await loadApp();
  app.profile = { id: 'icons', iconKey: 'codex-green', taskbarMessage: '任务栏图标已应用',
    iconPresets: [{ key: 'codex-original', label: '原版', color: '#000000' }, { key: 'codex-green', label: '绿色', color: '#27ae60' }] };
  const html = vm.runInContext('profileTemplate(profile)', app);
  assert.match(html, /class="iconKey" type="hidden" value="codex-green"/);
  assert.match(html, /data-icon-key="codex-original"[^>]*aria-pressed="false"/);
  assert.match(html, /data-icon-key="codex-green"[^>]*aria-pressed="true"/);
  assert.match(html, /src="\/icons\/codex-green.png"/);
  assert.match(html, /任务栏图标已应用/);
});
