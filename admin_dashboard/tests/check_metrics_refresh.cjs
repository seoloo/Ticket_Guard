const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const source = fs.readFileSync(process.argv[2], 'utf8');

function panel(text, pressed) {
  const attributes = new Map([['aria-pressed', pressed], ['data-value', text]]);
  const child = {nodeType: 3, nodeName: '#text', nodeValue: text, nextSibling: null};
  return {
    nodeType: 1, nodeName: 'SECTION', tagName: 'SECTION',
    childNodes: [child], firstChild: child,
    outerHTML: `<section data-value="${text}">${text}</section>`,
    get attributes() {
      return [...attributes].map(([name, value]) => ({name, value}));
    },
    hasAttribute: name => attributes.has(name),
    getAttribute: name => attributes.get(name),
    setAttribute: (name, value) => attributes.set(name, value),
    removeAttribute: name => attributes.delete(name),
    matches: () => false,
  };
}

(async () => {
  let tick, interval, resolve;
  let now = 0;
  let requests = 0;
  let updates = 0;
  let fail = false;
  const status = {dataset: {url: '/admin/metrics'}, textContent: ''};
  const stored = {textContent: JSON.stringify({flow: {}, network: {retained: true}})};
  const location = {origin: 'https://example.test', search: '?scope=all&anomaly_mode=post', hash: '#flow'};
  const current = {
    flow: panel('old flow', 'true'),
    anomaly: panel('old anomaly', 'true'),
    network: panel('old network', 'true'),
  };
  const next = {
    flow: panel('fresh flow', 'false'),
    anomaly: panel('fresh anomaly', 'false'),
    network: panel('fresh network', 'false'),
  };
  const windowEvents = {};
  const documentEvents = {};
  const findPanel = (panels, selector) => {
    const match = selector.match(/^\[data-preview-view="(\w+)"\]$/);
    return match ? panels[match[1]] : null;
  };
  const host = {querySelector: selector => findPanel(current, selector)};
  const document = {
    body: {dataset: {monitorMode: 'live'}}, hidden: false,
    getElementById: id => id === 'monitor-refresh-status' ? status : host,
    querySelector(selector) {
      assert.equal(selector, '[data-monitor-data]');
      return stored;
    },
    addEventListener(name, fn) { documentEvents[name] = fn; },
  };
  const data = {textContent: JSON.stringify({flow: {nodes: []}, anomaly: {detections: []}, network: {}})};
  const context = {
    document, location, URL, URLSearchParams, AbortController, Event,
    Date: class extends Date { static now() { return now; } },
    window: {
      addEventListener(name, fn) { windowEvents[name] = fn; },
      dispatchEvent(event) { assert.equal(event.type, 'monitor:updated'); updates++; },
    },
    DOMParser: class {
      parseFromString() {
        return {
          querySelector: selector => selector === '[data-metrics-data]' ? data : findPanel(next, selector),
          querySelectorAll: () => Object.values(next),
        };
      }
    },
    setInterval(fn, ms) { tick = fn; interval = ms; },
    setTimeout: () => 1,
    clearTimeout() {},
    fetch(url, options) {
      requests++;
      assert.equal(url.pathname, '/admin/metrics');
      assert.equal(url.search, '?scope=all&anomaly_mode=post');
      assert.equal(options.credentials, 'same-origin');
      return fail ? Promise.reject(new Error('offline')) : new Promise(done => { resolve = done; });
    },
  };
  const respond = () => resolve({ok: true, text: async () => '<panels>'});

  vm.runInNewContext(source, context);
  assert.equal(interval, 1000);
  assert.equal(requests, 0);
  const originalText = current.flow.firstChild;
  const first = tick();
  await tick();
  assert.equal(requests, 1, 'overlapping request is suppressed');
  respond();
  await first;
  assert.equal(updates, 1);
  assert.equal(current.flow.firstChild, originalText, 'text updated in place');
  assert.equal(originalText.nodeValue, 'fresh flow');
  assert.equal(current.flow.getAttribute('aria-pressed'), 'true', 'selection survives');
  assert.equal(current.flow.getAttribute('data-value'), 'fresh flow');
  assert.equal(current.anomaly.firstChild.nodeValue, 'old anomaly', 'only the active panel is patched');
  assert.deepEqual(JSON.parse(stored.textContent), {flow: {nodes: []}, network: {retained: true}});

  now = 1000;
  const unchanged = tick();
  respond();
  await unchanged;
  assert.equal(updates, 1, 'identical response is ignored');
  fail = true;
  now = 2000;
  await tick();
  assert.match(status.textContent, /자동 갱신 실패/);
  assert.equal(originalText.nodeValue, 'fresh flow');
  assert.equal(updates, 1);

  fail = false;
  next.flow = panel('recovered flow', 'false');
  now = 3000;
  const retry = tick();
  respond();
  await retry;
  assert.equal(originalText.nodeValue, 'recovered flow');
  assert.equal(updates, 2, 'next tick recovers');

  location.hash = '#anomaly';
  windowEvents.hashchange();
  respond();
  await new Promise(setImmediate);
  assert.equal(current.anomaly.firstChild.nodeValue, 'fresh anomaly');
  assert.equal(updates, 3, 'tab switch refreshes immediately');
  assert.match(status.textContent, /^15초 조회/);
  now = 4000;
  await tick();
  assert.equal(requests, 5, 'post-detection cadence is longer than the timer');

  document.hidden = true;
  now = 18000;
  await tick();
  assert.equal(requests, 5, 'hidden tab does not fetch');
  document.hidden = false;
  documentEvents.visibilitychange();
  respond();
  await new Promise(setImmediate);
  assert.equal(requests, 6, 'returning to the tab refreshes immediately');

  document.body.dataset.monitorMode = 'preview';
  vm.runInNewContext(source, {...context, setInterval() { assert.fail('preview started a timer'); }});
  console.log('Polling cadence, overlap, in-place patching, recovery, visibility and preview isolation passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
