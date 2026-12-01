"""예매 화면과 관람 이력 렌더링."""
import time

from django.conf import settings
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from . import services
from .booking_errors import FlowError
from .booking_rules import SEAT_COLUMNS, SEAT_ROWS
from .booking_schedule import window
from .catalog import SHOWS
from .events import emit
from .navigation import ADMIN_HOME_URL, stage_url


def _reserved_rows(sold):
    rows = []
    for row in SEAT_ROWS:
        seats = []
        for column in SEAT_COLUMNS:
            seat_id = f'{row}{column}'
            seats.append(dict(id=seat_id, number=column, sold=seat_id in sold))
        rows.append(dict(label=row, seats=seats))
    return rows


@never_cache
@ensure_csrf_cookie
def page(request, screen, identifier=None):
    if screen not in {'login', 'signup', 'shows', 'detail', 'queue', 'captcha', 'select', 'complete', 'history'}:
        raise Http404
    user = request.session.get('user')
    # The show listing is the public landing page.  Guests can browse it;
    # starting a booking and all subsequent steps still require a login.
    if not user and screen not in {'login', 'signup', 'shows'}:
        return redirect('/login/')
    if user and screen in {'login', 'signup'}:
        return redirect(ADMIN_HOME_URL if request.session.get('role') == 'admin' else '/')
    context = dict(screen=screen, screen_template=f'booking/{screen}.html', user=user,
                   scenarios=settings.SHOW_SCENARIOS, capture_enabled=settings.CAPTURE_ENABLED,
                   demo_user=settings.DEMO_USERNAME, genres=['전체', '콘서트', '뮤지컬', '연극', '페스티벌', '클래식', '무용'])
    with services.repo.lock:
        try:
            if screen == 'shows':
                query, genre = request.GET.get('q', '')[:100], request.GET.get('genre', '전체')
                context.update(query=query, genre=genre, shows=[s for s in SHOWS.values()
                    if (not query or query.casefold() in (s['title'] + s['venue']).casefold())
                    and (genre == '전체' or s['genre'] == genre)], featured_shows=list(SHOWS.values())[:5])
            elif screen == 'detail':
                if identifier not in SHOWS:
                    raise Http404
                sale = window(identifier)
                context.update(show=SHOWS[identifier], opens_at=int(services.repo.opens_at(user, identifier)*1000),
                               resets_at=int(sale['resets_at']*1000) if sale else '', server_time=int(time.time()*1000))
            elif screen in ('queue', 'captcha', 'select'):
                attempt = services.repo.current(user)
                services.repo.advance_queue()
                if attempt['stage'] != screen:
                    emit(user, 'booking_access_rejected', attempt, result='rejected', errorCode='INVALID_STEP',
                         details={'action': 'page_' + screen})
                    return redirect(stage_url(attempt))
                show_id = attempt['show_id']
                show = SHOWS[show_id]
                context.update(show=show, attempt_id=attempt['id'], sequence=attempt['sequence'], wrong=attempt['wrong'])
                if screen == 'queue':
                    rank, queue_wait = services.repo.queue_status(attempt)
                    context.update(rank=rank, queue_wait=queue_wait)
                elif screen == 'select':
                    if show['kind'] == 'reserved':
                        context['rows'] = _reserved_rows(services.repo.sold_for(show_id))
                    else:
                        context['remaining'] = services.repo.remaining_for(show_id)
            elif screen == 'complete':
                b = services.repo.booking(user, identifier)
                context.update(booking=b, show=SHOWS[b['show_id']])
            elif screen == 'history':
                context['bookings'] = [dict(b, show=SHOWS[b['show_id']]) for b in services.repo.history(user)]
        except FlowError as e:
            if e.status == 404:
                raise Http404
            emit(user,'booking_access_rejected',result='rejected',errorCode=e.code,details={'action':'page_'+screen})
            return redirect(e.redirect or '/')
    context['progress'] = [{'label': label, 'status': 'done' if i < {'queue': 1, 'captcha': 2, 'select': 3, 'complete': 5}.get(screen, 0)
                            else 'active' if i == {'queue': 1, 'captcha': 2, 'select': 3}.get(screen, -1) else ''}
                           for i, label in enumerate(['공연 선택', '접속 대기', '보안 확인', '좌석/인원 선택', '예매 완료'])]
    return render(request, 'page.html', context)
