"""웹 프로세스와 예매 저장소 상태 확인."""
from django.conf import settings
from django.http import JsonResponse
from pymongo.errors import PyMongoError

from .prevention_store import Store


def health(request):
    return JsonResponse({'status':'ok','mode':'phase-2-kafka' if settings.EVENT_PUBLISHER=='kafka' else 'mock'})


def ready(request):
    try:
        missing=Store().check_ready()
    except (PyMongoError, ValueError):
        return JsonResponse({'status':'unavailable'},status=503)
    return JsonResponse({'status':'unprepared' if missing else 'ready'},status=503 if missing else 200)
