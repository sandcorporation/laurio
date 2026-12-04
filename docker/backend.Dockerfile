FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim@sha256:7cf77f594be8042dab6daa9fe326f90962252268b4f120a7f5dccce4d947e6c1

# 가상환경을 /app 밖에 둔다. dev compose가 소스를 /app에 바인드 마운트하므로
# 안에 두면 마운트가 가려버린다.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# 상장 PDF(#1126, certificates/rendering.py) 를 그리는 WeasyPrint 가 부르는 시스템 라이브러리 —
# pango(글자 배치)와 harfbuzz-subset(PDF 에 넣을 글꼴 서브셋, 없으면 fontTools 로 돌아 몇 배 느리다).
# 글꼴은 저장소에 담긴 것만 쓰므로 시스템 글꼴 패키지는 넣지 않는다.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
    && rm -rf /var/lib/apt/lists/*

# 시험 의존(dev 그룹)은 넣지 않는다 — 이 이미지가 운영 이미지다. pytest 는 호스트와 CI 이미지(ci.Dockerfile)에서 돈다.
# ENV 의 UV_NO_DEV 는 컨테이너 안 `uv run` 이 dev 그룹을 다시 깔지 않게 한다.
# 락파일만 먼저 복사해 의존성 레이어를 캐시한다. 소스가 바뀌어도 재설치하지 않는다.
# 공용 키트 휠(#1553)은 pyproject 의 `../vendor/python/…` 가 가리키는 자리 — WORKDIR 이 /app 이라 /vendor/python 이다.
COPY vendor/python/sandcorp_kit-0.4.0-py3-none-any.whl /vendor/python/
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

# 문법 검사(#409)가 쓰는 tree-sitter 문법을 이미지에 넣는다. tree-sitter-language-pack 은
# 문법을 설치 때가 아니라 처음 쓸 때 인터넷에서 받으므로, 이 단계가 없으면 새 컨테이너의
# 첫 채점이 GitHub 에 기대다 파싱 시간 제한에 걸린다(2026-09-15 CI 에서 드러났다). 채점
# 중에는 내려받지 않고, 없는 문법의 파일은 AI 판정으로 넘긴다(classroom/syntax_check.py).
# **backend 소스 복사 앞 층이다**(#1205) — 받기 스크립트 하나(Django 를 가져오지 않는다)만
# 복사해 직접 돌리므로, backend 파일이 바뀌어도 이 층은 CACHED 로 남아 GitHub 를 다시
# 부르지 않는다. 언어 목록은 그 스크립트 안에 있다. 받기가 끊기면 스크립트가 짧게 다시 시도한다.
# 캐시 위치를 /app 밖에 둔다 — dev compose 가 /app 을 바인드 마운트한다.
ENV XDG_CACHE_HOME=/opt/codemit-cache
COPY backend/classroom/grammar_prefetch.py /opt/grammar-prefetch/grammar_prefetch.py
# 받은 묶음 압축본(bundles/)은 풀린 뒤 쓰이지 않는다 — 이미지에서 뺀다(약 60MB).
RUN python -I /opt/grammar-prefetch/grammar_prefetch.py \
    && rm -rf /opt/codemit-cache/tree-sitter-language-pack/*/bundles

COPY backend/ ./

EXPOSE 8000

CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
