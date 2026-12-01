(() => {
  'use strict';

  window.ticketGuardPages.mountSelection = ({
    $, api, event, storage, showId, attemptId, price, reserved, initialSequence, go,
    failure, fieldError, isConnectionError, setOffline, isBlocked, isOffline,
  }) => {
    let sequence = initialSequence;
    let latestSequence = sequence;
    let quantity = 1;
    let remaining = Number($('#remaining')?.textContent || 28);
    let chosen = new Set();
    let busy = false;

    function updateInventory(result) {
      let lostSelection = false;
      if (Array.isArray(result.sold)) document.querySelectorAll('[data-seat]').forEach(el => {
        const sold = result.sold.includes(el.dataset.seat);
        el.disabled = sold;
        el.classList.toggle('sold', sold);
        if (sold && chosen.delete(el.dataset.seat)) lostSelection = true;
      });
      if (result.remaining !== undefined) {
        remaining = result.remaining;
        if ($('#remaining')) $('#remaining').textContent = remaining;
      }
      if (lostSelection) fieldError('#selection-error', '선택한 좌석이 먼저 판매되어 선택에서 제외했어요. 다른 좌석을 선택해 주세요.');
      renderSelection();
    }
    function renderSelection() {
      document.querySelectorAll('[data-seat]').forEach(el => {
        const selected = chosen.has(el.dataset.seat);
        el.setAttribute('aria-pressed', String(selected));
        el.textContent = el.disabled ? '×' : selected ? '✓' : '';
        el.setAttribute('aria-label', el.dataset.seat[0] + '열 ' + el.dataset.seat.slice(1) + '번' + (el.disabled ? ' 판매 완료' : selected ? ' 선택됨' : ' 선택 가능'));
      });
      const count = reserved ? chosen.size : quantity;
      $('#selected-count').textContent = count;
      $('#selected-label').textContent = reserved ? ([...chosen].map(s => s[0] + '열 ' + s.slice(1) + '번').join(' · ') || '좌석을 선택해 주세요') : '자유석 ' + quantity + '명';
      $('#total-amount').textContent = (count*price).toLocaleString('ko-KR') + '원';
      $('#confirm-booking').disabled = isBlocked() || busy || isOffline() || count === 0 || (!reserved && quantity > remaining);
      if ($('#quantity-value')) {
        $('#quantity-value').textContent = quantity;
        $('#quantity-minus').disabled = quantity <= 1;
        $('#quantity-plus').disabled = quantity >= Math.min(4, remaining);
      }
      storage.setItem('tg-selection-' + attemptId, JSON.stringify({seats: [...chosen], quantity}));
    }

    try {
      const saved = JSON.parse(storage.getItem('tg-selection-' + attemptId));
      if (saved) {
        chosen = new Set(saved.seats.filter(s => [...document.querySelectorAll('[data-seat]:not(:disabled)')].some(el => el.dataset.seat === s)).slice(0, 4));
        quantity = Math.max(1, Math.min(4, remaining, saved.quantity || 1));
      }
    } catch (_) { /* Ignore invalid browser-local draft. */ }
    document.querySelectorAll('[data-seat]').forEach(el => el.addEventListener('click', () => {
      if (chosen.has(el.dataset.seat)) { chosen.delete(el.dataset.seat); event('seat_cancel',{seatId:el.dataset.seat,selectedCount:chosen.size}); }
      else {
        if (chosen.size >= 4) return fieldError('#selection-error', '최대 4석까지 선택할 수 있어요. 선택 내역을 수정해 주세요.');
        chosen.add(el.dataset.seat); event('seat_select',{seatId:el.dataset.seat,selectedCount:chosen.size});
      }
      $('#selection-error').hidden = true;
      renderSelection();
    }));
    $('#quantity-minus')?.addEventListener('click', () => { const previousQuantity=quantity; if (quantity > 1) quantity--; renderSelection(); event('quantity_change',{previousQuantity,quantity}); });
    $('#quantity-plus')?.addEventListener('click', () => { const previousQuantity=quantity; if (quantity < Math.min(4, remaining)) quantity++; renderSelection(); event('quantity_change',{previousQuantity,quantity}); });
    renderSelection();
    async function confirm(repeat = false) {
      if (busy || isBlocked() || isOffline()) return;
      busy = true;
      sequence++;
      latestSequence = sequence;
      const sent = sequence;
      storage.setItem('tg-seq-' + attemptId, String(sequence));
      renderSelection();
      $('#confirm-booking').textContent = '예매를 확인하고 있어요…';
      const payload = {sequence: sent, seats: [...chosen], quantity};
      try {
        const results = repeat ? await Promise.all([api('confirm', payload), api('confirm', payload)]) : [await api('confirm', payload)];
        if (sent !== latestSequence) return;
        storage.removeItem('tg-active');
        storage.removeItem('tg-selection-' + attemptId);
        go(results[0].redirect);
      } catch (error) {
        if (sent !== latestSequence) return;
        // The server may have confirmed already; a retry returns that same booking.
        fieldError('#selection-error', error.code === 'TIMEOUT'
          ? '예매 확인 응답이 지연되고 있어요. 다시 누르면 같은 예매로 안전하게 처리돼요.' : error.error);
        $('#selection-error').focus();
        if (error.sold) document.querySelectorAll('[data-seat]').forEach(el => {
          if (error.sold.includes(el.dataset.seat)) { el.disabled = true; el.classList.add('sold'); chosen.delete(el.dataset.seat); }
        });
        if (error.remaining !== undefined && $('#remaining')) { remaining = error.remaining; $('#remaining').textContent = remaining; }
        if (isConnectionError(error)) setOffline(error.code);
        else if (error.redirect || error.code === 'DUPLICATE_PAGE') failure(error);
      } finally { busy = false; $('#confirm-booking').textContent = '예매 확정 →'; renderSelection(); }
    }
    $('#confirm-booking')?.addEventListener('click', () => confirm());
    $('#repeat-confirm')?.addEventListener('click', async () => { try { await api('scenario',{name:'repeat_confirm',showId}); await confirm(true); } catch(error) { failure(error); } });
    $('#old-confirm')?.addEventListener('click', async () => {
      try { await api('scenario',{name:'old_confirm',showId}); } catch(error) { return failure(error); }
      sequence++;
      latestSequence = sequence;
      storage.setItem('tg-seq-' + attemptId, String(sequence));
      try { await api('confirm', {sequence, seats: [], quantity: 0}); } catch (_) { /* Reserve sequence with deliberately invalid selection. */ }
      try { await api('confirm', {sequence, seats: [...chosen], quantity}); }
      catch (error) { fieldError('#selection-error', error.error); }
    });

    return {updateInventory, renderSelection, selectedSeats: () => [...chosen]};
  };
})();
