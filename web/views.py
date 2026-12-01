"""기존 URL과 import 경로에서 사용하는 Django 뷰 진입점."""
from .account_views import LOGIN_LOCKED_MESSAGE, check_admin, is_admin_login
from .booking_views import action, availability, qa_reset, snapshot
from .captcha_views import captcha
from .event_views import events
from .health_views import health, ready
from .navigation import ADMIN_HOME_URL, stage_url
from .page_views import page
from .request_body import read_body

__all__ = [
    'ADMIN_HOME_URL', 'LOGIN_LOCKED_MESSAGE', 'action', 'availability', 'captcha',
    'check_admin', 'events', 'health', 'is_admin_login', 'page', 'qa_reset',
    'read_body', 'ready', 'snapshot', 'stage_url',
]
