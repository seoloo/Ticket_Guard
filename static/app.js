/*
[홍석환] 예매 화면의 사용자 동작 처리
화면 이동·예매 요청·접속 유지·시나리오 제어 및 사용자 이벤트 수집을 연결한다.
예매 상태와 검증의 최종 판단은 서버에서 수행한다.
*/
/* Plain browser JS. Authoritative state, prices and checks live on Django. */
(() => {
  'use strict';
  // Safe stand-ins from browser-support.js: never call sessionStorage / crypto.randomUUID directly.
  const {storage, uuid} = window.tgBrowser;
  const $ = (selector) => document.querySelector(selector);
  const body = document.body;
  const screen = body.dataset.screen;
  const attemptId = body.dataset.attempt;
  const showId = body.dataset.show || null;
  const pageViewId = window.ticketGuardCapture?.pageViewId || uuid();
  const previousPage = storage.getItem('tg-last-page');
  const pageNames = ['login','signup','shows','detail','queue','captcha','select','complete','history'];
  const previousPageName = pageNames.includes(previousPage) ? previousPage : null;
  storage.setItem('tg-last-page',screen);
  const price = Number(body.dataset.price);
  const reserved = body.dataset.kind === 'reserved';
  let pageId = storage.getItem('tg-page') || uuid();
  storage.setItem('tg-page', pageId);
  const initialSequence = Math.max(Number(body.dataset.sequence), Number(storage.getItem('tg-seq-' + attemptId) || 0));
  let paused = false;
  let moving = false;
  let blocked = false;
  let offline = false;  // captcha/select: heartbeat cannot reach the server
  const startedAt = Date.now();
  const csrf = () => document.querySelector('[name=csrfmiddlewaretoken]').value;

  // Duplicating a tab may copy storage. Keep the older tab's identifier.
  const channel = typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel('ticket-guard-tabs') : null;
  if (channel) {
    channel.onmessage = ({data}) => {
      if (data.id !== pageId || data.startedAt === startedAt) return;
      if (data.type === 'probe' && data.startedAt > startedAt) channel.postMessage({type: 'occupied', id: pageId, startedAt});
      if (data.type === 'occupied' && data.startedAt < startedAt) {
        pageId = uuid();
        storage.setItem('tg-page', pageId);
      }
    };
    channel.postMessage({type: 'probe', id: pageId, startedAt});
  }

  function notify(message, redirect) {
    $('#notification-text').textContent = message;
    $('#notification-link').hidden = !redirect;
    if (redirect) $('#notification-link').href = redirect;
    $('#notification').hidden = false;
  }
  $('.dismiss').addEventListener('click', () => { $('#notification').hidden = true; });
  const fieldError = (selector, message) => {
    const element = $(selector);
    if (!element) return notify(message);
    element.textContent = message;
    element.hidden = false;
  };

  const pages = window.ticketGuardPages;
  const {isConnectionError} = pages;
  const getPageId = () => pageId;
  const isOffline = () => offline;
  const isBlocked = () => blocked;
  const api = pages.createActionClient({csrf, getPageId, pageViewId, attemptId, event, isOffline});

  function go(url) { moving = true; window.location.assign(url); }
  function failure(error) {
    notify(error.error || '처리 중 오류가 발생했어요. 다시 시도해 주세요.', error.redirect);
    if (['DUPLICATE_PAGE', 'EXPIRED', 'STALE_ATTEMPT', 'CAPTCHA_LIMIT'].includes(error.code)) {
      blocked = true;
      if ($('#confirm-booking')) $('#confirm-booking').disabled = true;
      if (error.code !== 'DUPLICATE_PAGE') storage.removeItem('tg-active');
    }
  }

  function event(type, details = {}, overrides = {}, keepalive = false) {
    window.ticketGuardCapture?.record(type, details, {
      pageInstanceId:pageId,pageViewId,bookingAttemptId:attemptId || null,showId,
      scheduleId:showId ? showId+'-evening' : null,...overrides
    });
  }
  window.addEventListener('pagehide', () => { if (pageNames.includes(screen)) event('page_exit',{pageName:screen,previousPageName}); });
  window.addEventListener('pageshow', (e) => { if (e.persisted) window.location.reload(); });
  document.querySelectorAll('.money').forEach(el => {
    const value = Number(el.textContent.replace(/[^0-9]/g, ''));
    el.textContent = value.toLocaleString('ko-KR') + '원';
  });
  document.querySelectorAll('.card-bottom strong, .selection-meta strong, .queue-show strong').forEach(el => {
    el.innerHTML = el.innerHTML.replace(/\b(\d{4,})\b/g, value => Number(value).toLocaleString('ko-KR'));
  });

  pages.mountAccount({$, api, storage, go, failure, fieldError, isConnectionError});
  document.querySelectorAll('[data-history-back]').forEach(el => el.addEventListener('click', () => {
    if (history.length > 1) history.back(); else go('/');
  }));
  pages.mountCatalog?.({$, storage, event});

  pages.mountDetail?.({
    $, api, event, storage, showId, getPageId, isMoving: () => moving, go, failure,
    requestTimeoutMs: pages.requestTimeoutMs,
  });

  async function cancel() {
    const result = await api('cancel',{reason:'user_cancel'});
    storage.removeItem('tg-active');
    storage.removeItem('tg-selection-' + attemptId);
    go(result.redirect);
  }
  $('#cancel-booking')?.addEventListener('click', () => {
    if (window.confirm('진행 중인 예매를 취소할까요? 다시 입장하면 마지막 순번으로 등록돼요.')) cancel().catch(failure);
  });
  if (attemptId) {
    document.querySelectorAll('.site-header a').forEach(link => link.addEventListener('click', async e => {
      e.preventDefault();
      if (!window.confirm('페이지를 나가면 현재 입장 권한이 해제돼요. 이동할까요?')) return;
      try { await api('cancel',{reason:'menu_navigation'}); storage.removeItem('tg-active'); go(link.href); }
      catch (error) { failure(error); }
    }));
  }

  let heartbeatInFlight = false;
  async function heartbeat() {
    // Queue polls every second; while one request hangs, don't stack more.
    if (paused || blocked || moving || heartbeatInFlight) return;
    heartbeatInFlight = true;
    try {
      const result = await api('heartbeat');
      if ($('#connection-state')) $('#connection-state').innerHTML = '● 정상 연결 중 <span>순서가 되면 자동으로 이동해요.</span>';
      if ($('#reconnect')) $('#reconnect').hidden = true;
      if (screen === 'queue') {
        $('#queue-rank').textContent = result.rank;
        $('#queue-wait').textContent = result.wait > 0 ? '약 ' + result.wait + '초' : '곧 입장해요';
        $('#queue-bar').style.width = Math.max(5, 100 / Math.max(1, result.rank)) + '%';
      }
      setOnline();
      selection?.updateInventory(result);
      if (result.stage !== screen) go(result.redirect);
    } catch (error) {
      if (isConnectionError(error) && screen === 'queue') {
        $('#connection-state').textContent = error.code === 'TIMEOUT' ? '서버 응답이 지연되고 있어요. 다시 연결해 주세요.' : '연결이 끊겼어요. 다시 연결해 주세요.';
        $('#reconnect').hidden = false;
      } else if (isConnectionError(error) && $('#connection-alert')) setOffline(error.code);
      else { setOnline(); failure(error); }  // the server answered (e.g. EXPIRED): connection is back
    } finally { heartbeatInFlight = false; }
  }

  // Captcha/select: one steady notice instead of a toast every 10s; retry in the background.
  let offlineSince = 0;
  let offlineRetry = null;
  function setOffline(code) {
    $('#connection-alert-title').textContent = code === 'TIMEOUT' ? '서버 응답이 지연되고 있어요' : '연결이 끊겼어요';
    if (offline) return;
    offline = true;
    offlineSince = Date.now();
    $('#connection-alert').hidden = false;
    event('browser_error', {kind: 'connection_lost', pageName: screen, cause: code === 'TIMEOUT' ? 'timeout' : 'network'});
    offlineRetry = setInterval(heartbeat, 3000);
    updateOfflineControls();
  }
  function setOnline() {
    if (!offline) return;
    offline = false;
    clearInterval(offlineRetry);
    $('#connection-alert').hidden = true;
    event('browser_error', {kind: 'connection_restored', pageName: screen, downMs: Date.now() - offlineSince});
    updateOfflineControls();
  }
  function updateOfflineControls() {
    const submit = $('#captcha-form [type=submit]');
    if (submit) submit.disabled = blocked || offline;
    selection?.renderSelection();
  }
  $('#connection-retry')?.addEventListener('click', async e => {
    const button = e.currentTarget;
    button.disabled = true;
    button.textContent = '연결 중…';
    await heartbeat();
    button.disabled = false;
    button.textContent = '다시 연결';
  });
  $('#reconnect')?.addEventListener('click', async e => {
    paused = false;
    $('#connection-state').textContent = '다시 연결하고 있어요…';
    e.currentTarget.disabled = true;
    await heartbeat();
    e.currentTarget.disabled = false;
  });
  $('#disconnect')?.addEventListener('click', async () => {
    try { await api('scenario',{name:'disconnect',showId}); } catch(error) { return failure(error); }
    paused = true;
    $('#connection-state').textContent = '연결이 끊겼어요. 다시 연결해 주세요.';
    $('#reconnect').hidden = false;
  });
  const captcha = pages.mountCaptcha?.({
    $, api, showId, getPageId, pageViewId, attemptId, notify, go, failure,
    fieldError, isConnectionError, setOffline, isBlocked, isOffline,
  });

  const selection = pages.mountSelection?.({
    $, api, event, storage, showId, attemptId, price, reserved, initialSequence, go,
    failure, fieldError, isConnectionError, setOffline, isBlocked, isOffline,
  });
  document.querySelectorAll('[data-scenario]').forEach(el => el.addEventListener('click', async () => {
    try {
      await api('scenario', {name: el.dataset.scenario, showId, seats: selection?.selectedSeats() ?? []});
      if (['open_later', 'open_now', 'four_wrong'].includes(el.dataset.scenario)) window.location.reload();
      else if (['admit', 'expire'].includes(el.dataset.scenario)) await heartbeat();
      else notify('상태가 변경되었어요. 예매 확정을 눌러 복구 안내를 확인해 주세요.');
    } catch (error) { failure(error); }
  }));
  $('#show-events')?.addEventListener('click', async () => {
    try {
      const response = await fetch('/api/events/');
      if (!response.ok) throw new Error();
      const result = await response.json();
      $('#event-log').textContent = JSON.stringify({metrics:result.deliveryMetrics,events:result.events.slice(-15)}, null, 2);
      $('#event-log').hidden = false;
    } catch (_) { notify('이벤트를 불러오지 못했어요. 다시 시도해 주세요.'); }
  });

  setTimeout(async () => {
    if (pageNames.includes(screen)) event('page_enter',{pageName:screen,previousPageName});
    if (screen==='shows' && storage.getItem('tg-search-length')!==null) {
      event('search_change',{queryLength:Number(storage.getItem('tg-search-length')),resultCount:Number(body.dataset.resultCount || 0)});
      storage.removeItem('tg-search-length');
    }
    if (attemptId) {
      await heartbeat();
      if (!blocked && !moving) {
        storage.setItem('tg-active', JSON.stringify({id: attemptId, pageId}));
        captcha?.refreshCaptcha();
        setInterval(heartbeat, screen === 'queue' ? 1000 : screen === 'select' ? 2000 : 10000);
      }
    } else {
      const active = JSON.parse(storage.getItem('tg-active') || 'null');
      // An error page must not cancel the booking the user may return to.
      if (active && active.pageId === pageId && screen !== 'complete' && screen !== 'error') {
        try { await api('cancel', {attemptId: active.id,reason:'page_navigation'}); } catch (_) { /* Expired attempts are already invalid. */ }
      }
      storage.removeItem('tg-active');
    }
  }, 200);
})();
