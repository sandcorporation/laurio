"""`manage.py sync_operator_roles --all` — 운영자 역할 파생을 원천에 다시 맞춘다 (#1558).

User 저장 신호가 없는 길(`QuerySet.update`·`bulk_update`·원시 SQL)로 `is_staff` 등을 바꿨을 때 쓴다. 멱등이고, 출력은
바뀐 사용자 수 한 줄이다.
"""

from django.core.management.base import BaseCommand

from accounts.kit_roles import sync_all_operator_roles


class Command(BaseCommand):
    help = "운영자 멤버십·역할을 is_staff·is_superuser·is_active 에 맞춘다(멱등)"

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", required=True, help="운영자 전부를 맞춘다")

    def handle(self, *args, **options):
        changed = sync_all_operator_roles()
        self.stdout.write(f"바뀐 수: {changed}")
