"""브라우저 예매 이벤트 검증, 발행 및 수신 상태 조회."""
from datetime import datetime, timezone
from uuid import UUID

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache

from . import services
from .booking_errors import FlowError
from .catalog import SHOWS
from .event_schema import CLIENT_EVENTS, timestamp, validate_details, validate_event
from .events import build_event, publisher
from .request_body import read_body
from .telemetry import TELEMETRY_EVENTS, sanitize


@never_cache
def events(request):
    user = request.session.get('user')
    if not user:
        return JsonResponse({'error': '로그인이 필요해요.'}, status=401)
    if request.method == 'GET':
        event_id=request.GET.get('eventId')
        if event_id:
            status=publisher.status(event_id,user)
            if status is None: return JsonResponse({'state':'unknown'},status=404)
            return JsonResponse({k:status[k] for k in ('state','attempts','retryable')})
        if not settings.SHOW_SCENARIOS:
            return HttpResponse(status=404)
        return JsonResponse({'events':publisher.for_user(user),'deliveryMetrics':publisher.metrics()})
    if request.method != 'POST':
        return HttpResponse(status=405)
    try:
        data = read_body(request)
        allowed={'eventType','eventId','occurredAt','pageInstanceId','pageViewId','showId','scheduleId','details'}
        if set(data)-allowed: raise FlowError('허용되지 않은 이벤트 필드예요.')
        kind, event_id = data.get('eventType'), data.get('eventId')
        if kind not in CLIENT_EVENTS:
            raise FlowError('허용되지 않은 이벤트예요.')
        UUID(event_id)
        page_id = data.get('pageInstanceId')
        if not isinstance(page_id, str) or len(page_id) > 80:
            raise FlowError('페이지 식별자가 필요해요.')
        view_id=data.get('pageViewId')
        UUID(view_id)
        occurred = timestamp(data.get('occurredAt',''))
        if abs((datetime.now(timezone.utc)-occurred).total_seconds()) > 86400:
            raise FlowError('이벤트 시간이 올바르지 않아요.')
        show_id = data.get('showId')
        if show_id is not None and (not isinstance(show_id,str) or show_id not in SHOWS):
            raise FlowError('공연 식별자가 올바르지 않아요.')
        schedule=data.get('scheduleId')
        if schedule is not None and (not show_id or schedule!=show_id+'-evening'):
            raise FlowError('공연 회차가 올바르지 않아요.')
        details=data.get('details',{})
        if kind in TELEMETRY_EVENTS:
            details = sanitize(details)
        validate_details(kind,details,require=True)
        if kind in ('show_select','schedule_select','seat_select','seat_cancel','quantity_change') and not show_id:
            raise FlowError('공연 정보가 필요해요.')
        if kind=='schedule_select' and (schedule is None or details['selectedDate']!=SHOWS[show_id]['date']):
            raise FlowError('선택한 일정이 올바르지 않아요.')
        with services.repo.lock:
            a = services.repo.current(user, False)
            if not a or a['page_id'] != page_id or (show_id and a['show_id']!=show_id) or a['stage'] in ('cancelled','expired'):
                a = None
            if kind in ('page_enter','page_exit') and details['pageName'] not in ('queue','captcha','select','complete'): a=None
            if kind in ('show_select','search_change','genre_change'): a=None
            scenario=a.get('scenario') if a else services.repo.scenarios.get((user,show_id)) if show_id else None
            event=build_event(user,kind,a,eventId=event_id,occurredAt=occurred.isoformat(),pageInstanceId=page_id,
                              pageViewId=view_id,showId=show_id,scheduleId=schedule,source='browser',details=details,
                              isSimulation=bool(scenario),scenarioName=scenario)
        validate_event(event,require_details=True)
        receipt=publisher.publish(event)
        response={k:receipt[k] for k in ('state','attempts','retryable','duplicate')}
        response['accepted']=receipt['state']!='failed'
        return JsonResponse(response,status=503 if receipt['state']=='failed' else 200 if receipt['state']=='delivered' else 202)
    except BufferError:
        return JsonResponse({'accepted':False,'state':'failed','retryable':True,'error':'이벤트 처리 지연'},status=503)
    except (FlowError, ValueError, TypeError, AttributeError) as e:
        return JsonResponse({'error': e.message if isinstance(e, FlowError) else '이벤트 형식이 올바르지 않아요.'}, status=400)
