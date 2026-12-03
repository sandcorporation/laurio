"""시험 DB 템플릿을 시험 없이 만든다 — main 의 덤프 캐시를 채우는 `release-cache.yml` 의 `pgtpl` 잡용(#1609).

pytest 에서는 DB 픽스처가 처음 쓰일 때만 템플릿이 선다. 시험 파일을 골라 돌려 템플릿이 생기기를 바라지 않고,
픽스처와 같은 길(`tests/db_template.py` 의 `prebuild_template`)을 같은 표(스키마 해시)로 직접 부른다. 덤프는
`scripts/ci/pgtpl.sh save` 가 남긴다(`sub-checks.sh pgtpl`).

    cd backend && uv run python ../scripts/ci/pgtpl_build.py

설정을 읽으므로 DJANGO_*·POSTGRES_* 환경이 있어야 한다(CI 는 scripts/ci/backend-test.env).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2] / "backend"


def build() -> None:
    from django.db import connections

    from tests import db_template

    db_template.prebuild_template(connections, token=db_template.schema_fingerprint(), verbosity=1)


def main() -> None:
    sys.path.insert(0, str(BACKEND_ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

    import django

    django.setup()
    build()


if __name__ == "__main__":
    main()
