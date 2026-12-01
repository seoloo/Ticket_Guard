"""예매 시도의 보안문자 이미지 응답."""
import io
import random

from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from PIL import Image, ImageDraw, ImageFont

from . import services
from .booking_errors import FlowError
from .events import event_request_context


@require_GET
@never_cache
@event_request_context
def captcha(request):
    user = request.session.get('user')
    if not user:
        return HttpResponse(status=401)
    try:
        reason=request.GET.get('reason','initial')
        if reason not in ('initial','user_refresh'): raise FlowError('잘못된 교체 사유예요.')
        answer = services.repo.challenge(user, request.GET.get('pageId'), request.GET.get('attemptId'), reason)
    except FlowError as e:
        return HttpResponse(status=e.status)
    image = Image.new('RGB', (300, 94), '#edf2fc')
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 39)
    except OSError:
        font = ImageFont.load_default(size=39)
    for _ in range(250):
        x, y = random.randrange(300), random.randrange(94)
        draw.point((x, y), fill='#95acd2')
    for i, char in enumerate(answer):
        draw.text((25 + i*50, 20 + random.randint(-6, 6)), char, font=font, fill='#182d51')
    for _ in range(5):
        draw.line((random.randrange(300), random.randrange(94), random.randrange(300), random.randrange(94)), fill='#6584ae', width=1)
    output = io.BytesIO()
    image.save(output, 'PNG')
    return HttpResponse(output.getvalue(), content_type='image/png')
