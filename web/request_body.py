"""예매 API와 이벤트 API의 JSON 객체 입력 검증."""
import json

from .booking_errors import FlowError


def read_body(request):
    if len(request.body) > 16384:
        raise FlowError('요청이 너무 커요.')
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (ValueError, UnicodeDecodeError):
        raise FlowError('요청 형식이 올바르지 않아요.')
