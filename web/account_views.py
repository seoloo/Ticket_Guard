"""계정 가입·로그인·로그아웃과 관리자 세션 확인."""
import secrets
import time

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from pymongo.errors import PyMongoError

from . import services
from .accounts import (
    AccountError, authenticate_account, canonical_username, create_account,
    record_signup_event, reserved_username,
)
from .booking_errors import FlowError
from .events import emit
from .login_guard import login_client, login_guard
from .navigation import ADMIN_HOME_URL
from .prevention import login_attempt
from .qa_test_hooks import is_test_account_login


LOGIN_LOCKED_MESSAGE = '로그인 오류가 반복되어 계정 보호를 위해 로그인을 막았어요. 잠시 후 다시 시도해 주세요.'


def is_admin_login(username, password):
    if not settings.DEMO_ADMIN_PASSWORD:
        return False
    return username == settings.DEMO_ADMIN_USERNAME and secrets.compare_digest(password, settings.DEMO_ADMIN_PASSWORD)


@require_GET
@never_cache
def check_admin(request):
    """팀 입구(nginx)가 /qa/ 요청마다 묻는 주소 · 관리자면 200 + X-Admin-User"""
    if request.session.get('role') != 'admin':
        return HttpResponse(status=401)
    response = HttpResponse(status=200)
    response['X-Admin-User'] = request.session['user']
    return response


def signup(request, data):
    try:
        record_signup_event('signup_requested')
        if request.session.get('user'):
            raise AccountError('로그아웃 후 회원가입을 진행해 주세요.', 'ALREADY_LOGGED_IN', 409)
        create_account(data.get('username'), data.get('password'))
    except AccountError as error:
        record_signup_event('signup_fail', error_code=error.code)
        return JsonResponse({'error': error.message, 'code': error.code}, status=error.status)
    except PyMongoError:
        emit(None, 'signup_fail', result='failure', errorCode='STORAGE_UNAVAILABLE')
        return JsonResponse({'error': '계정 저장소에 연결할 수 없어요. 잠시 후 다시 시도해 주세요.',
                             'code': 'STORAGE_UNAVAILABLE'}, status=503)
    return JsonResponse({'redirect': '/login/?registered=1'}, status=201)


def login(request, data):
    username, password = data.get('username', ''), data.get('password', '')
    if not isinstance(username, str) or not isinstance(password, str):
        raise FlowError('아이디와 비밀번호를 확인해 주세요.')
    if not reserved_username(canonical_username(username)):
        username = canonical_username(username)
    # Counted per browser, whatever usernames are tried. Locked = refused even with the right password.
    client = login_client(request)
    if login_guard.is_locked(client):
        emit(None, 'login_fail', result='rejected', errorCode='LOGIN_LOCKED', details={'reason': 'locked'})
        raise FlowError(LOGIN_LOCKED_MESSAGE, 'LOGIN_LOCKED', 429)
    if not 1 <= len(username) <= 256:
        raise FlowError('아이디와 비밀번호를 확인해 주세요.')
    is_admin = is_admin_login(username, password)
    authenticated, account_locked = login_attempt(username, lambda:
        is_admin or (username in (settings.DEMO_USERNAME, settings.DEMO_SECOND_USERNAME)
        and secrets.compare_digest(password, settings.DEMO_PASSWORD)) or is_test_account_login(username, password)
        or authenticate_account(username, password))
    if not authenticated:
        failures, locked_now = login_guard.fail(client)
        emit(None, 'login_fail', result='failure', errorCode='INVALID_CREDENTIALS',
             details={'failureCount': failures, 'maxFailures': settings.LOGIN_MAX_FAILURES})
        if locked_now or account_locked:
            emit(None, 'login_fail', result='rejected', errorCode='LOGIN_LOCKED',
                 details={'reason': 'limit_reached', 'failureCount': failures})
            raise FlowError(LOGIN_LOCKED_MESSAGE, 'LOGIN_LOCKED', 429)
        error = FlowError(f'아이디 또는 비밀번호를 확인해 주세요 · 로그인 오류 {failures}회', 'LOGIN_FAILED', 401)
        error.extra = {'failureCount': failures}
        raise error
    login_guard.succeed(client)
    request.session.flush()
    request.session['user'] = username
    request.session['role'] = 'admin' if is_admin else 'customer'
    emit(username, 'login_success')
    return JsonResponse({'redirect': ADMIN_HOME_URL if is_admin else '/'})


def logout(request, user):
    with services.repo.lock:
        a = services.repo.current(user, False)
        if a and a['stage'] not in ('complete', 'cancelled', 'expired'):
            a['stage'], a['captcha'] = 'cancelled', ''
            emit(user,'queue_cancel',a,details={'reason':'logout','elapsedMs':round((time.time()-a['entered'])*1000,2)})
    request.session.flush()
    return JsonResponse({'redirect': '/login/'})
