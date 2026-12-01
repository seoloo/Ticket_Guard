(() => {
  'use strict';

  window.ticketGuardPages.mountCaptcha = ({
    $, api, showId, getPageId, pageViewId, attemptId, notify, go, failure,
    fieldError, isConnectionError, setOffline, isBlocked, isOffline,
  }) => {
    let verificationOutage = false;
    $('#verification-outage')?.addEventListener('click', async () => {
      try { await api('scenario',{name:'verification_outage',showId}); } catch(error) { return failure(error); }
      verificationOutage = true;
      notify('다음 보안문자 제출에서 통신 오류를 재현합니다. 오답 횟수는 증가하지 않아요.');
    });
    function refreshCaptcha(reason='initial') {
      if ($('#captcha-image')) $('#captcha-image').src = '/captcha.png?pageId=' + encodeURIComponent(getPageId()) + '&pageViewId='+encodeURIComponent(pageViewId)+'&attemptId=' + encodeURIComponent(attemptId) + '&reason='+reason+'&v=' + Date.now();
    }
    $('#captcha-image')?.addEventListener('error', () => notify('보안문자 이미지를 불러오지 못했어요. 문제 바꾸기를 눌러 주세요.'));
    $('#refresh-captcha')?.addEventListener('click', () => refreshCaptcha('user_refresh'));
    $('#captcha-form')?.addEventListener('submit', async e => {
      e.preventDefault();
      if (verificationOutage) { verificationOutage = false; return fieldError('#captcha-error', '통신 오류가 발생했어요. 오답 횟수는 그대로예요. 다시 확인해 주세요.'); }
      const button = e.currentTarget.querySelector('[type=submit]');
      button.disabled = true;
      try { const result = await api('verify', {answer: $('#captcha-answer').value}); go(result.redirect); }
      catch (error) {
        fieldError('#captcha-error', error.error);
        $('#captcha-answer').setAttribute('aria-invalid', 'true');
        $('#captcha-answer').focus();
        if (isConnectionError(error)) setOffline(error.code);
        else if (error.redirect || error.code !== 'CAPTCHA_WRONG') failure(error);
      } finally { button.disabled = isBlocked() || isOffline(); }
    });

    return {refreshCaptcha};
  };
})();
