"""Shared time zone and read deadline for the administrator dashboard."""
from datetime import timedelta, timezone


KST = timezone(timedelta(hours=9))
READ_TIMEOUT_MS = 3000
