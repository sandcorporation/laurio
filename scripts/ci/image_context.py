#!/usr/bin/env python3
"""배포 이미지 하나의 「빌드 문맥 해시」 — 같으면 같은 이미지라 다시 굽지 않는다(#705).

    image_context.py services                         서비스 이름(한 줄에 하나)
    image_context.py field <서비스> <dockerfile|target>
    image_context.py paths <서비스>                   해시에 드는 경로
    image_context.py hash <서비스> <플랫폼> [빌드 인자 파일]
    image_context.py check                            Dockerfile 의 COPY 원본이 전부 문맥에 있는가
    image_context.py changed <옛 커밋> <새 커밋> [플랫폼]  문맥이 바뀐 서비스(한 줄에 하나) — deploy.sh plan

`scripts/ci/images.sh` 가 서비스마다 이 해시를 내고, 태그 `ctx-<해시>-<arch>` 가 ghcr 에 있으면
굽지 않고 커밋 태그만 그 매니페스트에 더한다. 해시에 드는 것: 아래 표의 경로마다 `git rev-parse
HEAD:<경로>` 대신 그 경로 아래 파일 중 **`.dockerignore` 가 문맥에서 빼지 않는 것**의 blob 목록(#714 —
e2e 스펙·단위 시험만 고친 커밋은 해시가 그대로다), Dockerfile, 루트 `.dockerignore`와 (있으면)
`docker/<서비스>.Dockerfile.dockerignore`(무엇이 문맥에 드는지를 바꾼다 — BuildKit 처럼 그것이 있으면
루트 것 대신 그 규칙을 적용한다), 빌드 대상·플랫폼, (주면) 빌드 인자 값. 세 Next 앱도 지금은 빌드 인자가 없다 — 공개 값은 실행
env 다(#711, ADR-0062).

**가장 위험한 자리는 표가 Dockerfile 보다 좁은 것이다** — Dockerfile 이 읽는 파일이 표에 없으면 그
파일을 고친 커밋이 옛 이미지로 배포된다. 그래서 `check` 와 `scripts/test_image_context.py` 가
Dockerfile 의 `COPY`/`ADD`(다른 단계에서 가져오는 `--from` 은 빼고)·`RUN --mount=type=bind` 원본을
읽어 전부 표 안에 있는지 본다. 표가 넓은 것(쓰지 않는 패키지까지 든다)은 괜찮다 — 덜 건너뛸 뿐이다.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass

# 해시 계산 방식을 바꾸면 올린다 — 옛 ctx 태그와 섞이지 않게.
HASH_VERSION = "2"

# 모든 서비스의 문맥에 드는 것(Dockerfile 자신은 서비스마다 더한다).
COMMON_PATHS = (".dockerignore",)

NODE_WORKSPACE = ("packages", "package.json", "pnpm-workspace.yaml", "pnpm-lock.yaml")


@dataclass(frozen=True)
class Service:
    name: str
    paths: tuple[str, ...]
    target: str = ""

    @property
    def dockerfile(self) -> str:
        return f"docker/{self.name}.Dockerfile"


SERVICES: dict[str, Service] = {
    s.name: s
    for s in (
        # vendor/python — pyproject 의 `../vendor/python/…` 가 가리키는 공용 키트 휠(#1553)을 COPY 한다.
        Service("backend", ("backend", "vendor/python")),
        # docker/entrypoint — 세 앱 runner 가 COPY 하는 진입점(#869), 바뀌면 이미지가 다시 구워져야 한다.
        Service("frontend", ("frontend", *NODE_WORKSPACE, "docker/entrypoint"), target="runner"),
        Service("operator", ("operator", *NODE_WORKSPACE, "docker/entrypoint"), target="runner"),
        Service("classroom", ("classroom", *NODE_WORKSPACE, "docker/entrypoint"), target="runner"),
        Service("search", ()),
        Service("pgbouncer", ("docker/pgbouncer",)),
        # 에이전트 채점 실행기(#999) — 실행 틀 파일, 그 옆의 루프(#1245), 벤더·빌드 폴더 판정(#1300) 셋만 읽는다
        # (문맥은 `agent-grader.Dockerfile.dockerignore`).
        Service("agent-grader", ("backend/scoring/agent_runner.py", "backend/scoring/selfloop.py", "backend/core/vendor_paths.py")),
    )
}


def own_ignore(service: Service) -> str:
    return f"{service.dockerfile}.dockerignore"


def context_paths(service: Service) -> list[str]:
    paths = {*COMMON_PATHS, service.dockerfile, *service.paths}
    # BuildKit 은 `<Dockerfile>.dockerignore` 가 있으면 루트 `.dockerignore` 대신 그것을 쓴다 — 있을 때만
    # 표에 넣는다(지금 있는 것은 ci 이미지의 것뿐이다, #709). 지금 디렉터리(저장소 루트)를 기준으로 본다.
    if os.path.exists(own_ignore(service)):
        paths.add(own_ignore(service))
    return sorted(paths)


# ── .dockerignore ───────────────────────────────────────────────────────────
# BuildKit 이 쓰는 moby `patternmatcher` 를 그대로 옮긴다. **여기가 BuildKit 보다 더 많이 빼면 위험하다** —
# 문맥에 드는 파일의 변경을 해시가 못 봐 옛 이미지가 배포된다. 덜 빼는 쪽은 덜 건너뛸 뿐이다.

_REGEX_SPECIAL = set(".+()|{}$^")


def _pattern_regex(pattern: str) -> re.Pattern[str]:
    out = "^"
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "*":
            if pattern[i + 1 : i + 2] == "*":
                i += 1
                if pattern[i + 1 : i + 2] == "/":
                    i += 1  # `**/` 는 `**` 로 본다
                out += ".*" if i + 1 >= len(pattern) else "(.*/)?"
            else:
                out += "[^/]*"
        elif ch == "?":
            out += "[^/]"
        elif ch == "\\":
            i += 1
            out += re.escape(pattern[i]) if i < len(pattern) else "\\\\"
        elif ch in _REGEX_SPECIAL:
            out += "\\" + ch
        else:
            out += ch  # `[...]` 문자 묶음은 그대로 정규식으로 간다(moby 와 같다)
        i += 1
    return re.compile(out + "$")


def parse_dockerignore(text: str) -> list[tuple[bool, re.Pattern[str]]]:
    """(제외를 뒤집는 `!` 인가, 정규식) 목록 — 순서대로, 마지막에 맞은 것이 이긴다."""
    rules: list[tuple[bool, re.Pattern[str]]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        if negate:
            line = line[1:].strip()
            if not line:
                continue
        line = os.path.normpath(line).replace(os.sep, "/")
        if len(line) > 1 and line.startswith("/"):
            line = line.lstrip("/") or "/"
        rules.append((negate, _pattern_regex(line)))
    return rules


def is_ignored(path: str, rules: list[tuple[bool, re.Pattern[str]]]) -> bool:
    """moby `MatchesOrParentMatches` — 파일 자신이나 그 상위 디렉터리 하나가 규칙에 맞으면 그 규칙이 정한다."""
    parts = path.split("/")
    parents = ["/".join(parts[: i + 1]) for i in range(len(parts) - 1)]
    ignored = False
    for negate, regex in rules:
        if negate != ignored:
            continue
        if regex.match(path) or any(regex.match(p) for p in parents):
            ignored = not negate
    return ignored


# ── Dockerfile 읽기 ─────────────────────────────────────────────────────────


def _instructions(text: str) -> list[str]:
    """줄 잇기(`\\`)를 풀고 주석·빈 줄을 뺀 지시문들."""
    out: list[str] = []
    pending = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not pending and (not line or line.startswith("#")):
            continue
        if pending and line.startswith("#"):
            continue
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        out.append((pending + line).strip())
        pending = ""
    if pending.strip():
        out.append(pending.strip())
    return out


def copy_sources(dockerfile_text: str) -> list[str]:
    """빌드 문맥에서 읽는 경로 — `COPY`/`ADD` 원본(`--from` 제외)과 `RUN --mount=type=bind` 의 source."""
    found: list[str] = []
    for ins in _instructions(dockerfile_text):
        head, _, rest = ins.partition(" ")
        keyword = head.upper()
        if keyword in ("COPY", "ADD"):
            rest = rest.strip()
            flags: list[str] = []
            while rest.startswith("--"):
                flag, _, rest = rest.partition(" ")
                flags.append(flag)
                rest = rest.strip()
            if any(f.startswith("--from=") for f in flags):
                continue
            if rest.startswith("["):
                args = json.loads(rest)
            else:
                args = shlex.split(rest)
            for src in args[:-1]:
                if keyword == "ADD" and "://" in src:
                    continue
                found.append(src)
        elif keyword == "RUN":
            for token in shlex.split(rest, posix=True):
                if not token.startswith("--mount="):
                    continue
                opts = dict(
                    part.split("=", 1) if "=" in part else (part, "")
                    for part in token[len("--mount=") :].split(",")
                )
                if opts.get("type") == "bind" and "from" not in opts:
                    found.append(opts.get("source") or opts.get("src") or ".")
    return found


def _normalize(path: str) -> str:
    path = path.strip()
    while path.startswith("./"):
        path = path[2:]
    path = path.rstrip("/")
    return path or "."


def is_covered(source: str, paths: list[str] | tuple[str, ...]) -> bool:
    """`source` 가 `paths` 중 하나 안에 드는가. 와일드카드는 그 앞의 디렉터리로 본다."""
    src = _normalize(source)
    for i, ch in enumerate(src):
        if ch in "*?[":
            src = _normalize(src[:i].rsplit("/", 1)[0] if "/" in src[:i] else ".")
            break
    if src == ".":
        return False  # 문맥 통째 — 어떤 표도 덮지 못한다
    for p in paths:
        p = _normalize(p)
        if src == p or src.startswith(p + "/"):
            return True
    return False


def uncovered(service: Service, dockerfile_text: str) -> list[str]:
    paths = context_paths(service)
    return [s for s in copy_sources(dockerfile_text) if not is_covered(s, paths)]


# ── 해시 ────────────────────────────────────────────────────────────────────


def context_digest(
    objects: dict[str, str], target: str, platform: str, build_args: dict[str, str], version: str = HASH_VERSION
) -> str:
    """순수 함수 — 경로별 git 객체 해시 + 대상 + 플랫폼 + 빌드 인자 → 24자 16진."""
    h = hashlib.sha256()
    h.update(f"v{version}\n".encode())
    for path in sorted(objects):
        h.update(f"path {path} {objects[path]}\n".encode())
    h.update(f"target {target}\nplatform {platform}\n".encode())
    for key in sorted(build_args):
        h.update(f"arg {key}={build_args[key]}\n".encode())
    return h.hexdigest()[:24]


def parse_build_args(text: str) -> dict[str, str]:
    args: dict[str, str] = {}
    for line in text.splitlines():
        line = line.rstrip("\r")
        if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        args[key.strip()] = value
    return args


_FULL_SHA = re.compile(r"[0-9a-f]{40}")
_git_cache: dict[tuple[str, tuple[str, ...]], str] = {}


def _git(*args: str) -> str:
    """읽기 전용 git 한 번. 객체 이름이 커밋 해시 전체인 호출은 같은 프로세스 안에서 답이 바뀌지 않으니
    한 번만 부른다(#1419) — 서비스 일곱이 `.dockerignore`·`packages`·잠금 파일을 같이 읽는다. macOS 의 git 은
    실행마다 CPU 3~8ms 라 이 수가 시험 CPU 한도를 갈랐다. `changed` 는 커밋 이름(`HEAD`)을 먼저 해시로
    푼다(#1597) — 풀지 않으면 그 이름으로 묻는 쪽은 한 번도 기억되지 않는다."""
    key = (os.getcwd(), args)
    pinned = any(_FULL_SHA.match(a) for a in args)
    if pinned and key in _git_cache:
        return _git_cache[key]
    out = subprocess.run(
        ["git", "-c", f"safe.directory={os.getcwd()}", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if pinned:
        _git_cache[key] = out
    return out


def _commit(rev: str) -> str:
    """`rev` 가 가리키는 커밋 해시 전체. 모르는 이름이면 `rev` 그대로."""
    try:
        return _git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    except subprocess.CalledProcessError:
        return rev


def git_objects(paths: list[str], rev: str = "HEAD") -> dict[str, str]:
    """경로마다 `rev` 에서의 객체 해시. 없는 경로가 있으면 멈춘다 — 표가 낡았다."""
    objects: dict[str, str] = {}
    for path in paths:
        try:
            objects[path] = _git("rev-parse", "--verify", "--quiet", f"{rev}:{path}")
        except subprocess.CalledProcessError:
            raise SystemExit(f"{rev} 에 {path} 가 없다 — scripts/ci/image_context.py 의 표를 고친다")
    return objects


def service_objects(service: Service, rev: str = "HEAD") -> dict[str, str]:
    """`git_objects` 에서 디렉터리 경로를 「`.dockerignore` 가 남기는 파일들의 blob 목록」의 해시로 바꾼다.

    Dockerfile 과 ignore 파일 자신은 그대로 둔다(빌드가 늘 읽는다). 적용하는 규칙은 BuildKit 과 같이
    `docker/<서비스>.Dockerfile.dockerignore` 가 `rev` 에 있으면 그것, 없으면 루트 `.dockerignore` 다.
    """
    paths = context_paths(service)
    objects = git_objects(paths, rev)
    try:
        ignore_text = _git("show", f"{rev}:{own_ignore(service)}")
    except subprocess.CalledProcessError:
        ignore_text = _git("show", f"{rev}:.dockerignore")
    rules = parse_dockerignore(ignore_text)
    fixed = {service.dockerfile, own_ignore(service), *COMMON_PATHS}
    for path in paths:
        if path in fixed:
            continue
        listing = _git("ls-tree", "-r", "-z", "--full-tree", rev, "--", path)
        kept = [
            entry
            for entry in listing.split("\0")
            if entry and not is_ignored(entry.split("\t", 1)[1], rules)
        ]
        objects[path] = hashlib.sha256("\n".join(kept).encode()).hexdigest()
    return objects


TABLE_FILE = "scripts/ci/image_context.py"
_TABLE_VERSION = re.compile(r'^HASH_VERSION = "([^"]*)"', re.MULTILINE)
_TABLE_SERVICE = re.compile(r'^\s*Service\("([\w-]+)"(.*)$', re.MULTILINE)
_TABLE_TARGET = re.compile(r'target="([^"]*)"')
_TABLE_PATHS = re.compile(r'^\s*,\s*\(([^()]*)\)')
_TABLE_TUPLE = r'^{name} = \(([^()]*)\)'


def _table_paths(items: str, text: str) -> tuple[str, ...]:
    """표 한 칸의 경로 튜플 안쪽(`"a", *NODE_WORKSPACE`)을 경로 목록으로 — 실행하지 않고 읽는다.

    `*이름` 은 같은 파일의 `이름 = (…)` 한 줄에서 읽는다. 모르는 모양이면 SystemExit — 모르는 것이다.
    """
    paths: list[str] = []
    for item in (part.strip() for part in items.split(",")):
        if not item:
            continue
        literal = re.fullmatch(r'"([^"]*)"', item)
        if literal:
            paths.append(literal.group(1))
            continue
        star = re.fullmatch(r"\*([A-Z_]+)", item)
        shared = re.search(_TABLE_TUPLE.format(name=star.group(1)), text, re.MULTILINE) if star else None
        if not shared:
            raise SystemExit(f"{TABLE_FILE} 의 표에서 경로 {item} 를 읽지 못했다")
        paths.extend(_table_paths(shared.group(1), ""))
    return tuple(paths)


def table_at(rev: str) -> tuple[str, dict[str, Service]] | None:
    """`rev` 의 이 파일에서 (HASH_VERSION, 서비스 → 경로·빌드 대상)을 읽는다 — 실행하지 않고 줄로 읽는다.

    파일이 그 커밋에 없으면 None(이 표를 그대로 쓴다). 있는데 읽지 못하면 SystemExit — 모르는 것이다.
    """
    try:
        text = _git("show", f"{rev}:{TABLE_FILE}")
    except subprocess.CalledProcessError:
        return None
    version = _TABLE_VERSION.search(text)
    services = {}
    for match in _TABLE_SERVICE.finditer(text):
        rest = match.group(2)
        paths = _TABLE_PATHS.search(rest)
        if not paths:
            raise SystemExit(f"{rev} 의 {TABLE_FILE} 에서 {match.group(1)} 의 경로를 읽지 못했다")
        target = _TABLE_TARGET.search(rest[paths.end():])
        services[match.group(1)] = Service(
            match.group(1), _table_paths(paths.group(1), text), target.group(1) if target else ""
        )
    if not version or not services:
        raise SystemExit(f"{rev} 의 {TABLE_FILE} 에서 표를 읽지 못했다")
    return version.group(1), services


def changed_services(old: str, new: str, platform: str = "") -> list[str]:
    """두 커밋 사이에 빌드 문맥이 바뀐 서비스(표의 순서) — `deploy.sh plan` 이 바꿔 끼울 것을 고른다(#712).

    `images.sh` 가 굽기·건너뛰기를 정하는 바로 그 해시라, 「이미지가 같다」와 「다시 띄우지 않는다」가 한
    기준이다(예전의 경로 패턴은 `.dockerignore` 가 빼는 파일도 「바뀜」으로 봤다). 경로별 객체만이 아니라
    **양쪽 커밋의 표**에서 빌드 대상과 `HASH_VERSION` 을 읽어 해시 전체를 견준다(#729) — 표의 target 만 바꾼
    커밋은 `codemit/deploy` 가 다시 굽는데, 예전의 `changed` 는 이 파일(새 커밋의 표)의 target 을 양쪽에
    써서 그 서비스를 바꿔 끼우지 않았다. 경로 목록도 그 커밋의 표의 것을 쓴다(#738) — 표에서 경로를 빼기만 한
    커밋을 지금 표로 양쪽에 재면 「같다」가 됐다. 플랫폼은 배포 호스트 하나의 것이라 양쪽이 같다(해시에는 넣는다).
    어느 쪽에서든 표의 경로가 없거나(옛 커밋이 그 디렉터리를 몰랐다) 표를 읽지 못하면 모르는 것이고, 모르면
    바꿔 끼운다. 옛 커밋에 표가 아예 없으면 이 표를 쓴다.
    """
    here = (HASH_VERSION, SERVICES)
    # `deploy.sh` 는 새 커밋을 `HEAD` 라는 이름으로 준다 — 커밋 해시 전체로 풀어야 `_git` 이 그쪽 답도
    # 한 번만 묻는다(#1597). 풀 수 없는 이름은 그대로 둔다(아래에서 「모르면 바꿔 끼운다」가 된다).
    old, new = _commit(old), _commit(new)
    try:
        tables = {rev: table_at(rev) or here for rev in (old, new)}
    except (SystemExit, subprocess.CalledProcessError):
        return list(SERVICES)
    changed = []
    for svc in SERVICES.values():
        try:
            digests = set()
            for rev, (version, table) in tables.items():
                if svc.name not in table:
                    raise SystemExit(f"{rev} 의 표에 {svc.name} 이 없다")
                then = table[svc.name]
                digests.add(context_digest(service_objects(then, rev), then.target, platform, {}, version))
            same = len(digests) == 1
        except (SystemExit, subprocess.CalledProcessError):
            same = False
        if not same:
            changed.append(svc.name)
    return changed


def _service(name: str) -> Service:
    if name not in SERVICES:
        raise SystemExit(f"모르는 서비스: {name} (있는 것: {' '.join(SERVICES)})")
    return SERVICES[name]


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "services":
        print("\n".join(SERVICES))
    elif cmd == "field":
        svc = _service(rest[0])
        value = getattr(svc, rest[1])
        print(("true" if value else "false") if isinstance(value, bool) else value)
    elif cmd == "paths":
        print("\n".join(context_paths(_service(rest[0]))))
    elif cmd == "hash":
        svc = _service(rest[0])
        platform = rest[1]
        args = parse_build_args(open(rest[2], encoding="utf-8").read()) if len(rest) > 2 else {}
        print(context_digest(service_objects(svc), svc.target, platform, args))
    elif cmd == "changed":
        if len(rest) not in (2, 3):
            print(__doc__, file=sys.stderr)
            return 2
        for name in changed_services(rest[0], rest[1], rest[2] if len(rest) > 2 else ""):
            print(name)
    elif cmd == "check":
        bad = 0
        for svc in SERVICES.values():
            with open(svc.dockerfile, encoding="utf-8") as f:
                missing = uncovered(svc, f.read())
            for src in missing:
                print(f"{svc.dockerfile}: {src} 가 문맥 표에 없다", file=sys.stderr)
            bad += len(missing)
        return 1 if bad else 0
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
