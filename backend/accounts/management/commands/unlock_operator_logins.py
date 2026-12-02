"""`manage.py unlock_operator_logins [--username U]` — 키트 로그인 잠금을 푼다 (#1561).

키트 세션 로그인은 같은 아이디의 실패가 창(15분) 안에 5회면 맞는 비밀번호도 막는다. 남이 알려진 운영자 아이디를 일부러 틀려 잠글 수
있다는 것이 그 대가이고(스펙 E6), 기본은 15분을 기다리는 것이다. 마지막 활성 슈퍼유저까지 잠겼을 때의 서버 조치로 이 명령이 있다:
키트 공개 모델 `LoginFailure` 행을 지운다 — `--username` 이면 키트와 같은 키 계산(`hash_secret("login:" + 정규화한 아이디)`)의 행만,
없으면 전부. 지운 행 수를 출력한다.
"""

from django.core.management.base import BaseCommand

from sandcorp_kit.auth.crypto import hash_secret
from sandcorp_kit.auth.models import LoginFailure


class Command(BaseCommand):
    help = "키트 로그인 실패 잠금을 푼다(--username 이 없으면 전부)"

    def add_arguments(self, parser):
        parser.add_argument("--username", help="이 아이디의 실패만 지운다")

    def handle(self, *args, **options):
        rows = LoginFailure.objects.all()
        username = options.get("username")
        if username:
            rows = rows.filter(key=hash_secret("login:" + username.strip().lower()))
        deleted, _ = rows.delete()
        self.stdout.write(f"풀린 실패 기록: {deleted}")
