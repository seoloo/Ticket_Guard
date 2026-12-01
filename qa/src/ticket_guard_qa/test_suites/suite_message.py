"""Format sampled failure details for suite result messages."""
from collections.abc import Iterable, Sequence

from ticket_guard_qa.domain.models import FAIL_LINE_PREFIX


def format_sampled_failures(failures: Iterable[tuple[str, Sequence[str]]]) -> list[str]:
    return [f"{FAIL_LINE_PREFIX}{title} · {', '.join(items[:2])}" for title, items in failures if items]
