"""예매 상태에서 이동할 주소와 관리자 시작 주소."""


ADMIN_HOME_URL = '/qa/'  # 팀 입구(nginx)가 QA 대시보드로 넘김


def stage_url(attempt):
    if attempt['stage'] == 'complete':
        return '/complete/' + attempt['booking_id'] + '/'
    if attempt['stage'] in ('queue', 'captcha', 'select'):
        return '/' + attempt['stage'] + '/'
    return '/detail/' + attempt['show_id'] + '/'
