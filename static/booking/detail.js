(() => {
  'use strict';

  window.ticketGuardPages.mountDetail = ({$, api, event, storage, showId, getPageId, isMoving, go, failure, requestTimeoutMs}) => {
    let serverOffset = Number($('#countdown')?.dataset.serverTime || Date.now()) - Date.now();
    function countdown() {
      const el = $('#countdown');
      if (!el) return;
      const now = Date.now() + serverOffset;
      const seconds = Math.max(0, Math.ceil((Number(el.dataset.opensAt) - now) / 1000));
      el.hidden = seconds === 0;
      el.textContent = '예매 시작까지 ' + String(Math.floor(seconds / 60)).padStart(2, '0') + ':' + String(seconds % 60).padStart(2, '0');
      $('#start-booking').disabled = seconds > 0;
      $('#start-booking').textContent = seconds > 0 ? '예매 오픈 예정' : '예매하기 →';
      const resetsAt = Number(el.dataset.resetsAt);
      if (resetsAt) {
        const left = Math.max(0, Math.ceil((resetsAt - now) / 1000));
        $('#sale-reset').textContent = seconds > 0 ? '오픈 후 1시간마다 좌석이 초기화되고 새 예매가 시작돼요.'
          : '좌석 초기화까지 ' + String(Math.floor(left / 60)).padStart(2, '0') + ':' + String(left % 60).padStart(2, '0');
      }
    }
    countdown();
    if ($('#countdown')) setInterval(countdown, 1000);
    let availabilityInFlight = false;
    async function refreshAvailability() {
      if (availabilityInFlight || isMoving()) return;
      availabilityInFlight = true;
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), requestTimeoutMs);
      try {
        const response = await fetch('/api/shows/' + encodeURIComponent(showId) + '/availability/', {signal: controller.signal});
        if (!response.ok) return;
        const result = await response.json();
        serverOffset = result.server_time - Date.now();
        $('#countdown').dataset.opensAt = result.opens_at;
        $('#countdown').dataset.resetsAt = result.resets_at || '';
        countdown();
      } catch (_) { /* Keep the last schedule; the booking endpoint remains authoritative. */ }
      finally { clearTimeout(timer); availabilityInFlight = false; }
    }
    refreshAvailability();
    setInterval(refreshAvailability, 2000);
    $('#start-booking')?.addEventListener('click', async e => {
      const button = e.currentTarget;
      button.disabled = true;
      try {
        const result = await api('start', {showId});
        storage.setItem('tg-active', JSON.stringify({id: result.id, pageId: getPageId()}));
        event('schedule_select',{trigger:'booking_start',selectedDate:$('#date-select').value},{},true);
        go(result.redirect);
      } catch (error) { failure(error); button.disabled = false; }
    });
  };
})();
