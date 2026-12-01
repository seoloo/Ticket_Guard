(() => {
  'use strict';

  const requestTimeoutMs = 10000;
  const isConnectionError = error => ['NETWORK', 'TIMEOUT'].includes(error.code);

  function createActionClient({csrf, getPageId, pageViewId, attemptId, event, isOffline}) {
    // A request with no answer must not leave buttons disabled forever.
    let rejectionReported = false;
    // Recorded as browser_error so it reaches the dashboard (browser_errors) even
    // when the server never saw the request; telemetry.js retries delivery later.
    function requestFailure(timedOut, action, startedAt) {
      // While already offline, background retries are covered by connection_lost/restored.
      if (!(isOffline() && action === 'heartbeat')) event('browser_error', {kind: timedOut ? 'request_timeout' : 'request_failed', action, url: '/api/action/',
        timeoutMs: requestTimeoutMs, elapsedMs: Date.now() - startedAt});
      return timedOut
        ? {error: '서버 응답이 지연되고 있어요. 잠시 후 다시 시도해 주세요.', code: 'TIMEOUT'}
        : {error: '연결이 원활하지 않아요. 네트워크를 확인한 뒤 다시 시도해 주세요.', code: 'NETWORK'};
    }
    async function api(action, extra = {}) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), requestTimeoutMs);
      const startedAt = Date.now();
      try {
        let response;
        try {
          response = await fetch('/api/action/', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf()},
            body: JSON.stringify({action, pageId: getPageId(), pageViewId, attemptId, ...extra}), signal: controller.signal});
        } catch (_) { throw requestFailure(controller.signal.aborted, action, startedAt); }
        let result;
        try { result = await response.json(); }
        catch (_) {
          if (controller.signal.aborted) throw requestFailure(true, action, startedAt);
          // Non-JSON answer (e.g. Django's 403 page when the session/CSRF token expired).
          // Once per page: heartbeats would otherwise report the same rejection every few seconds.
          if (!rejectionReported) { rejectionReported = true; event('browser_error', {kind: 'request_rejected', action, url: '/api/action/', status: response.status}); }
          if (response.status === 403) throw {error: '페이지를 연 지 오래되어 요청이 거절됐어요. 새로고침한 뒤 다시 시도해 주세요.', code: 'FORBIDDEN'};
          throw {error: '요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요.', code: 'SERVER'};
        }
        if (!response.ok) throw result;
        return result;
      } finally { clearTimeout(timer); }
    }
    return api;
  }

  window.ticketGuardPages = {createActionClient, requestTimeoutMs, isConnectionError};
})();
