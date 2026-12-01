(() => {
  'use strict';

  window.ticketGuardPages.mountAccount = ({$, api, storage, go, failure, fieldError, isConnectionError}) => {
    [['#toggle-password', '#password'], ['#toggle-signup-password', '#signup-password']].forEach(([toggle, input]) => {
      $(toggle)?.addEventListener('click', (e) => {
        const visible = $(input).type === 'password';
        $(input).type = visible ? 'text' : 'password';
        e.currentTarget.textContent = visible ? '숨기기' : '보기';
        e.currentTarget.setAttribute('aria-pressed', String(visible));
      });
    });
    $('#signup-form')?.addEventListener('submit', async e => {
      e.preventDefault();
      const button = e.currentTarget.querySelector('[type=submit]');
      button.disabled = true;
      $('#signup-error').hidden = true;
      try {
        const result = await api('signup', {username: $('#signup-username').value.trim(), password: $('#signup-password').value});
        $('#signup-password').value = '';
        go(result.redirect);
      } catch (error) {
        $('#signup-password').value = '';
        fieldError('#signup-error', error.error);
      } finally { button.disabled = false; }
    });
    $('#login-form')?.addEventListener('submit', async e => {
      e.preventDefault();
      const button = e.currentTarget.querySelector('[type=submit]');
      button.disabled = true;
      $('#login-error').hidden = true;
      $('#login-lock').hidden = true;
      try { const result = await api('login', {username: $('#username').value.trim(), password: $('#password').value}); storage.removeItem('tg-active'); storage.removeItem('tg-events'); go(result.redirect); }
      catch (error) {
        // Locked: say so, without any remaining time. The form stays usable for a later retry.
        if (error.code === 'LOGIN_LOCKED') { $('#login-lock-message').textContent = error.error; $('#login-lock').hidden = false; $('#password').value = ''; return; }
        fieldError('#login-error', error.error);
        if (!isConnectionError(error) && error.code !== 'FORBIDDEN') { $('#password').setAttribute('aria-invalid', 'true'); $('#password').setAttribute('aria-describedby', 'login-error'); $('#password').focus(); }
      }
      finally { button.disabled = false; }
    });
    $('#logout')?.addEventListener('click', async () => {
      try { const result = await api('logout'); storage.removeItem('tg-active'); storage.removeItem('tg-events'); go(result.redirect); }
      catch (error) { failure(error); }
    });
  };
})();
