"""서버 요청·응답 본문, 처리 시간과 오류를 수집하는 관측 미들웨어."""
import json
import logging
import time
import traceback
from urllib.parse import parse_qsl
from uuid import UUID, uuid4

from django.conf import settings

from .events import build_capture, publisher
from .telemetry import body_snapshot, credential_values


logger = logging.getLogger('ticketguard.capture')
UNCAPTURED_PATHS = ('/api/events/', '/api/capture/', '/health/')
CONTEXT_FIELDS = (
    ('pageId', 'pageInstanceId'), ('pageViewId', 'pageViewId'),
    ('attemptId', 'bookingAttemptId'), ('showId', 'showId'),
)


def _capture_request_body(request, excluded):
    if excluded:
        return {'state': 'unavailable', 'reason': 'not_observed'}, []
    known = []
    try:
        content_type = request.headers.get('Content-Type', request.content_type or '')
        body = body_snapshot(request.body, content_type, request.encoding or 'utf-8')
        known = credential_values(body) + list(request.COOKIES.values())
        for header in ('X-CSRFToken', 'Authorization'):
            if request.headers.get(header):
                known.append(request.headers[header])
    except Exception as error:
        body = {'state': 'failed', 'reason': type(error).__name__}
    return body, known


def _response_details(request, response, request_body, started):
    details = {
        'requestId': request.capture_request_id,
        'request': {
            'url': request.get_full_path(), 'method': request.method,
            'query': [{'name': name, 'value': value} for name, value in
                      parse_qsl(request.META.get('QUERY_STRING', ''), keep_blank_values=True)],
            'headers': [{'name': name, 'value': value} for name, value in request.headers.items()],
            'body': request_body, 'protocol': request.META.get('SERVER_PROTOCOL'),
            'remoteAddress': request.META.get('REMOTE_ADDR'),
        },
        'response': {
            'status': response.status_code, 'reason': response.reason_phrase,
            'headers': [{'name': name, 'value': value} for name, value in response.headers.items()],
            'cookies': [{'name': name, 'value': cookie.OutputString()} for name, cookie in response.cookies.items()],
            'streaming': response.streaming,
        },
        'timing': {'headersReadyMs': (time.perf_counter() - started) * 1000},
        'limitations': ['server_observation_not_wire_bytes', 'framework_header_normalization'],
    }
    if hasattr(request, 'capture_exception'):
        details['exception'] = request.capture_exception
    return details


def _capture_context(request):
    context = {'anonymousId': request.capture_owner}
    if request.content_type != 'application/json':
        return context
    try:
        data = json.loads(request.body)
        if isinstance(data, dict):
            for source, target in CONTEXT_FIELDS:
                if isinstance(data.get(source), str):
                    context[target] = data[source] or None
    except Exception:
        pass  # 요청 본문을 읽을 수 없어도 관측 응답은 기록한다.
    return context


def _finish_stream(chunks, complete, snapshot, finish):
    try:
        body = snapshot(b''.join(chunks))
        body['streamComplete'] = complete
        if not complete:
            body['state'] = 'partial'
        finish(body)
    except Exception as error:
        finish({'state': 'failed', 'reason': type(error).__name__})


def _observe_stream(original, snapshot, finish):
    chunks = []
    complete = False
    try:
        for chunk in original:
            chunks.append(bytes(chunk))
            yield chunk
        complete = True
    finally:
        _finish_stream(chunks, complete, snapshot, finish)


async def _observe_async_stream(original, snapshot, finish):
    chunks = []
    complete = False
    try:
        async for chunk in original:
            chunks.append(bytes(chunk))
            yield chunk
        complete = True
    finally:
        _finish_stream(chunks, complete, snapshot, finish)


def _observe_response(request, response, request_body, known, started):
    details = _response_details(request, response, request_body, started)
    context = _capture_context(request)

    def finish(body):
        try:
            details['response']['body'] = body
            details['timing']['observationDurationMs'] = (time.perf_counter() - started) * 1000
            event = build_capture(request.session.get('user'), 'server_request', details, context, known=known)
            publisher.publish(event)
        except Exception as error:
            publisher.failed += 1
            logger.error('capture_failed requestId=%s errorClass=%s', request.capture_request_id, type(error).__name__)

    def snapshot(raw):
        if request.path == '/captcha.png':
            return {'state': 'unavailable', 'reason': 'authentication_challenge_image'}
        return body_snapshot(raw, response.get('Content-Type', ''), response.charset, known)

    if response.streaming:
        header_details = {
            **details, 'response': {
                **details['response'], 'body': {'state': 'pending', 'reason': 'stream_not_finished'},
            },
        }
        try:
            event = build_capture(request.session.get('user'), 'server_response_headers', header_details, context, known=known)
            publisher.publish(event)
        except Exception as error:
            logger.error('capture_headers_failed requestId=%s errorClass=%s',
                         request.capture_request_id, type(error).__name__)

        observe = _observe_async_stream if response.is_async else _observe_stream
        response.streaming_content = observe(response.streaming_content, snapshot, finish)
    else:
        try:
            finish(snapshot(response.content))
        except Exception as error:
            finish({'state': 'failed', 'reason': type(error).__name__})


class RequestTelemetryMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def process_exception(self, request, exception):
        request.capture_exception = {
            'type': type(exception).__name__, 'message': str(exception),
            'stack': ''.join(traceback.format_exception(type(exception), exception, exception.__traceback__)),
        }
        return None

    def __call__(self, request):
        if not getattr(settings, 'CAPTURE_ENABLED', True):
            return self.get_response(request)

        owner = request.get_signed_cookie('tg_capture', default=None, salt='capture-owner')
        try:
            UUID(owner)
        except (ValueError, TypeError, AttributeError):
            owner = str(uuid4())
        request.capture_owner = owner
        excluded = request.path.startswith(UNCAPTURED_PATHS)
        started = time.perf_counter()
        try:
            request_id = str(UUID(request.headers.get('X-Capture-Request-ID')))
        except (ValueError, TypeError, AttributeError):
            request_id = str(uuid4())
        request.capture_request_id = request_id  # 에러 페이지 번호와 server_request를 연결한다.
        request_body, known = _capture_request_body(request, excluded)

        response = self.get_response(request)
        if request.get_signed_cookie('tg_capture', default=None, salt='capture-owner') != owner:
            response.set_signed_cookie('tg_capture', owner, salt='capture-owner', httponly=True,
                                       samesite='Lax', secure=not settings.DEBUG)
        if not excluded and getattr(settings, 'CAPTURE_ENABLED', True):
            response['X-Request-ID'] = request_id
            _observe_response(request, response, request_body, known, started)
        return response
