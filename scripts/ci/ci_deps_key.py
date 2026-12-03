#!/usr/bin/env python3
"""CI 이미지 `deps` 단계의 이름 — 그 단계가 읽는 파일의 내용 해시(#1572).

    ci_deps_key.py            24자 16진 하나(`pr-images.sh` 가 태그 `ci-deps-<해시>` 로 쓴다)

`docker/ci.Dockerfile` 의 `deps` 단계(처음부터 `FROM ${CI_DEPS}` 앞까지)가 `COPY` 하는 원본의 git 객체 해시 + 그 Dockerfile 자신. 단계가 읽는 파일은
Dockerfile 에서 읽어 오니 매니페스트를 더해도 여기를 고칠 일이 없다. 소스는 `deps` 에 들지 않는다 — 같은 해시면 같은 의존이라 이미지를 다시 굽지 않는다.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import image_context  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent
DOCKERFILE = "docker/ci.Dockerfile"
# 키 계산을 바꾸면 올린다 — 옛 태그와 섞이지 않게.
VERSION = "1"


def deps_stage(text: str) -> str:
    """Dockerfile 에서 마지막 단계(`FROM ${CI_DEPS}`) 앞까지."""
    marker = "FROM ${CI_DEPS}"
    head, found, _ = text.partition(marker)
    if not found:
        raise SystemExit(f"{DOCKERFILE} 에 `{marker}` 가 없다 — deps 단계를 못 가른다")
    return head


def key(root: Path = ROOT) -> str:
    text = (root / DOCKERFILE).read_text(encoding="utf-8")
    sources = image_context.copy_sources(deps_stage(text))
    if not sources:
        raise SystemExit("deps 단계가 읽는 원본이 없다")
    h = hashlib.sha256()
    h.update(f"v{VERSION}\n".encode())
    h.update(text.encode())
    for src in sorted(set(sources)):
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-s", "--", src], check=True, capture_output=True, text=True
        ).stdout
        if not out.strip():
            raise SystemExit(f"deps 단계가 읽는 {src} 가 git 에 없다")
        for line in sorted(out.splitlines()):
            meta, _, path = line.partition("\t")
            h.update(f"{path} {meta.split()[1]}\n".encode())
    return h.hexdigest()[:24]


if __name__ == "__main__":
    print(key())
