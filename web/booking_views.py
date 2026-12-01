"""예매 명령 디스패치와 기존 HTTP 응답 계약."""
import time

from django.conf import settings
from django.http import Http404, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from . import account_views, services
from .booking_errors import FlowError
from .booking_schedule import window
from .catalog import SHOWS
from .events import emit, event_request_context
from .login_guard import issue_login_cookie, login_guard
from .navigation import stage_url
from .request_body import read_body


def snapshot(a):
    rank, wait = services.repo.queue_status(a)
    return dict(id=a['id'], stage=a['stage'], redirect=stage_url(a),
                rank=rank, wait=wait,
                wrong=a['wrong'], sequence=a['sequence'], sold=sorted(services.repo.sold_for(a['show_id'])), remaining=services.repo.remaining_for(a['show_id']))


@require_GET
@never_cache
def availability(request, identifier):
    if identifier not in SHOWS:
        raise Http404
    with services.repo.lock:
        sale = window(identifier)
        return JsonResponse(dict(server_time=int(time.time() * 1000),
            opens_at=int(services.repo.opens_at(request.session.get('user'), identifier) * 1000),
            resets_at=int(sale['resets_at'] * 1000) if sale else None,
            sold=sorted(services.repo.sold_for(identifier)), remaining=services.repo.remaining_for(identifier)))


@require_POST
@never_cache
def qa_reset(request):
    """QA 테스트 훅 · 시험 데이터 초기화 · 관리자 전용 · QA_RESET_ENABLED=1일 때만 (Issue #6)"""
    if not settings.QA_RESET_ENABLED:
        raise Http404
    if request.session.get('role') != 'admin':
        return JsonResponse({'error': '관리자 권한이 필요해요.'}, status=403)
    services.repo.reset()
    login_guard.reset()
    return JsonResponse({'ok': True})


def _attempt_response(attempt):
    with services.repo.lock:
        return JsonResponse(snapshot(attempt))


def _start(user, data):
    attempt = services.repo.start(user, data.get('showId'), data.get('pageId'))
    return _attempt_response(attempt)


def _heartbeat(user, data):
    attempt = services.repo.tick(user, data.get('pageId'), data.get('attemptId'))
    return _attempt_response(attempt)


def _verify(user, data):
    answer = data.get('answer', '')
    if not isinstance(answer, str):
        raise FlowError('보안문자를 입력해 주세요.')
    attempt = services.repo.verify(user, data.get('pageId'), data.get('attemptId'), answer)
    return _attempt_response(attempt)


def _cancel(user, data):
    reason = data.get('reason', 'user_cancel')
    if reason not in ('user_cancel', 'menu_navigation', 'page_navigation'):
        raise FlowError('취소 사유가 올바르지 않아요.')
    attempt = services.repo.cancel(user, data.get('pageId'), data.get('attemptId'), reason)
    return _attempt_response(attempt)


def _confirm(user, data):
    sequence = data.get('sequence')
    booking = services.repo.confirm(
        user, data.get('pageId'), data.get('attemptId'), sequence, data.get('seats'), data.get('quantity'),
    )
    return JsonResponse({'redirect': '/complete/' + booking['id'] + '/', 'sequence': sequence})


def _scenario(user, data):
    if not settings.SHOW_SCENARIOS:
        raise FlowError('사용할 수 없는 요청이에요.')
    services.repo.scenario(
        user, data.get('pageId'), data.get('attemptId'), data.get('name'), data.get('seats', []), data.get('showId'),
    )
    return JsonResponse({'ok': True})


BOOKING_COMMANDS = {
    'start': _start,
    'heartbeat': _heartbeat,
    'verify': _verify,
    'cancel': _cancel,
    'confirm': _confirm,
    'scenario': _scenario,
}


def _error_response(request, data, command, error):
    user = request.session.get('user')
    safe_action = (
        command if isinstance(command, str) and (command in ('login', 'logout') or command in BOOKING_COMMANDS)
        else 'unknown'
    )
    with services.repo.lock:
        attempt = services.repo.attempts.get(user)
        if not attempt or attempt['page_id'] != data.get('pageId'):
            attempt = None

        if error.code == 'NOT_OPEN':
            show = data.get('showId')
            emit(
                user, 'booking_not_open', result='rejected', errorCode=error.code,
                showId=show if isinstance(show, str) and show in SHOWS else None,
                details={'action': 'start'},
                isSimulation=bool(services.repo.scenario_context(user, show)) if isinstance(show, str) else False,
                scenarioName=services.repo.scenario_context(user, show) if isinstance(show, str) else None,
            )
        elif command == 'confirm' and not getattr(error, 'logged', False):
            emit(user, 'booking_confirm_rejected', attempt, result='rejected', errorCode=error.code,
                 details={'action': 'confirm'})
        elif error.code in ('AUTH_REQUIRED', 'DUPLICATE_PAGE', 'ACTIVE_ATTEMPT', 'STALE_ATTEMPT', 'EXPIRED'):
            emit(user, 'booking_access_rejected', attempt, result='rejected', errorCode=error.code,
                 details={'action': safe_action})

    body = dict(error=error.message, code=error.code, redirect=error.redirect, **getattr(error, 'extra', {}))
    if error.code in ('SEAT_SOLD', 'INSUFFICIENT_STOCK'):
        with services.repo.lock:
            body.update(sold=sorted(services.repo.sold_for(attempt['show_id'])),
                        remaining=services.repo.remaining_for(attempt['show_id']))
    return JsonResponse(body, status=error.status)


@require_POST
@never_cache
@issue_login_cookie
@event_request_context
def action(request):
    data = {}
    command = None
    try:
        data = read_body(request)
        command = data.get('action')
        if command == 'signup':
            return account_views.signup(request, data)
        if command == 'login':
            return account_views.login(request, data)
        user = request.session.get('user')
        if not user:
            raise FlowError('로그인이 필요해요.', 'AUTH_REQUIRED', 401, '/login/')
        if command == 'logout':
            return account_views.logout(request, user)

        handler = BOOKING_COMMANDS.get(command) if isinstance(command, str) else None
        if handler is None:
            raise FlowError('사용할 수 없는 요청이에요.')
        return handler(user, data)
    except FlowError as error:
        return _error_response(request, data, command, error)
