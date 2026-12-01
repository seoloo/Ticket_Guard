"""Server-owned show data and schedule identifiers."""
from datetime import datetime

from .poster_catalog import WINTER_SHOWS


_DEMO_SHOWS = {
    'blue-hour': dict(id='blue-hour', title='온기', english='WARM FREQUENCIES',
        genre='콘서트', venue='한빛아트홀', date='2026.11.25', time='19:00',
        price=55000, kind='reserved', kind_label='지정석', poster='warm.png',
        tagline='11월의 차가운 공기를 감싸는 따뜻한 라이브.',
        description='WARM FREQUENCIES — 온기. 한빛아트홀에서 만나는 11월 라이브 세션입니다.'),
    'open-air': dict(id='open-air', title='겨울의 문턱', english='NOVEMBER LIVE',
        genre='콘서트', venue='리버사이드 파크', date='2026.11.26', time='18:00',
        price=35000, kind='general', kind_label='자유석', poster='winter.png',
        tagline='가을과 겨울 사이, 음악으로 만나는 11월.',
        description='겨울의 문턱 — NOVEMBER LIVE. 리버사이드 파크에서 만나는 11월 라이브 공연입니다.')
    , 'spring-concert': dict(id='spring-concert', title='입동의 소리', english='INDIE LIVE / NOVEMBER',
        genre='콘서트', venue='올림픽공원 올림픽홀', date='2026.11.27', time='19:00', price=65000,
        kind='reserved', kind_label='지정석', poster='november.png', tagline='11월을 채우는 인디 라이브 사운드.',
        description='입동의 소리 — INDIE LIVE / NOVEMBER. 올림픽공원 올림픽홀에서 열리는 인디 라이브 공연입니다.')
    , 'city-night': dict(id='city-night', title='온기', english='WARM FREQUENCIES',
        genre='페스티벌', venue='세빛섬 컨벤션홀', date='2026.11.28', time='20:00', price=48000,
        kind='reserved', kind_label='지정석', poster='warm.png', tagline='11월의 차가운 공기를 감싸는 따뜻한 라이브.',
        description='WARM FREQUENCIES — 온기. 세빛섬 컨벤션홀에서 만나는 11월 라이브 세션입니다.')
    , 'starlight': dict(id='starlight', title='겨울의 문턱', english='NOVEMBER LIVE',
        genre='뮤지컬', venue='서울숲 야외무대', date='2026.11.29', time='18:30', price=42000,
        kind='general', kind_label='자유석', poster='winter.png', tagline='가을과 겨울 사이, 음악으로 만나는 11월.',
        description='겨울의 문턱 — NOVEMBER LIVE. 서울숲 야외무대에서 만나는 11월 라이브 공연입니다.')
    , 'summer-rhythm': dict(id='summer-rhythm', title='입동의 소리', english='INDIE LIVE / NOVEMBER',
        genre='연극', venue='잠실실내체육관', date='2026.11.30', time='19:30', price=58000,
        kind='reserved', kind_label='지정석', poster='november.png', tagline='11월을 채우는 인디 라이브 사운드.',
        description='입동의 소리 — INDIE LIVE / NOVEMBER. 잠실실내체육관에서 열리는 인디 라이브 공연입니다.')
}

SHOWS = {**WINTER_SHOWS, **_DEMO_SHOWS}
for show in SHOWS.values():
    # 신규 공연도 서버가 정의한 회차 ID와 날짜 기준 요일을 함께 사용한다.
    show['schedule_id'] = show['id'] + '-evening'
    show['weekday'] = '월화수목금토일'[datetime.strptime(show['date'], '%Y.%m.%d').weekday()]
