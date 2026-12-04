#!/usr/bin/env python3
"""백엔드 시험 파일이 닿는 앱을 읽는다 — pytest 선택 실행(`scripts/ci/pytest_plan.py`, #1088)이 `touched()` 를 쓴다.

닿는 앱은 import 하는 앱(헬퍼·다른 시험 파일을 거친 것 포함 — 다른 시험 파일은 통째로)과 부르는 주소의 앱
(`config/routes.py` 의 라우터 선언과 맞춰 본다 — 다른 시험 파일에서는 가져온 이름이 부르는 주소만)이다.
전체 주소(`config.urls`·`/api/health` 등)에 기대거나 정적으로 안 보이는 주소를 부르는 파일(`OVERRIDES`)은 늘 돈다.

시험 파일을 앱 폴더로 옮기던 `plan`·`apply` 는 지웠다(#1651) — 자리는 이제 사람이 정하고 이 스크립트는 읽기만 한다.
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
TESTS = BACKEND / "tests"
INTEGRATION = "integration"
STAY = "tests"

sys.path.insert(0, str(ROOT / "scripts"))
from app_deps import load_table  # noqa: E402

#: 손으로 정한 자리 — 파일 이름 → 앱 이름 · "integration" · "tests"(그대로)
OVERRIDES: dict[str, str] = {
    # 저장소 전체의 앱 경계·공유층을 재는 구조 시험 — 어느 한 앱의 시험이 아니다
    "test_app_boundaries.py": STAY,
    "test_shared_layer_ports.py": STAY,
    "test_runtime_settings_port.py": STAY,
    # 정적으로 안 보이는 주소를 부른다 — 시드 명령이 안에서 운영자 주소를 친다, 헬퍼가 주소를 조립한다
    "test_e2e_seed_api.py": INTEGRATION,
    "test_operator_free_contests.py": INTEGRATION,
}

#: 앱이 아니라 전체 주소에 붙는 것
CONFIG_URLS = ("/api/health", "/api/openapi.json", "/api/docs", "/metrics")
CONFIG_MODULES = ("config.api", "config.urls")

DOTTED = re.compile(r"^([a-z_][a-z0-9_]*)\.[A-Za-z_][A-Za-z0-9_.]*$")
HOLE = "\x00"


# --- 주소 → 앱 ---------------------------------------------------------------


def _route_regex(full: str) -> re.Pattern[str]:
    out, pos = "", 0
    for m in re.finditer(r"\{([^}]*)\}", full):
        out += re.escape(full[pos : m.start()])
        out += ".+" if m.group(1).startswith("path:") else "[^/]+"
        pos = m.end()
    out += re.escape(full[pos:])
    return re.compile(f"^{out}/?$")


def _router_paths(module: str, var: str) -> list[str]:
    file = BACKEND.joinpath(*module.split(".")).with_suffix(".py")
    tree = ast.parse(file.read_text(encoding="utf-8"))
    out: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for deco in node.decorator_list:
            if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)):
                continue
            owner = deco.func.value
            if not (isinstance(owner, ast.Name) and owner.id == var):
                continue
            args = deco.args[1:] if deco.func.attr == "api_operation" else deco.args
            if args and isinstance(args[0], ast.Constant) and isinstance(args[0].value, str):
                out.append(args[0].value)
    return out


def _routes_module() -> ast.Module:
    return ast.parse((BACKEND / "config" / "routes.py").read_text(encoding="utf-8"))


def route_table() -> list[tuple[re.Pattern[str], str]]:
    """(주소 정규식, 앱) — `config/routes.py` 의 표 순서대로(먼저 붙은 쪽이 이긴다)."""

    out: list[tuple[re.Pattern[str], str]] = [(re.compile("^" + re.escape(u) + "/?$"), "config") for u in CONFIG_URLS]
    for node in ast.walk(_routes_module()):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        consts = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
        if node.func.id == "Mount" and len(consts) == 2:
            prefix, dotted = consts
            module, var = dotted.rsplit(".", 1)
            app = dotted.split(".", 1)[0]
            out += [(_route_regex(f"/api{prefix}{p}"), app) for p in _router_paths(module, var)]
        elif node.func.id == "View" and len(consts) == 2:
            out.append((_route_regex("/" + consts[0]), consts[1].split(".", 1)[0]))
    return out


def _url_literals(tree: ast.AST) -> list[str]:
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(v.value if isinstance(v, ast.Constant) else HOLE for v in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
        else:
            continue
        if text.startswith(("/api/", "/metrics")):
            out.append(text.split("?", 1)[0])
    return out


def url_apps(urls: Iterable[str], table: list[tuple[re.Pattern[str], str]]) -> tuple[set[str], list[str]]:
    found: set[str] = set()
    unknown: list[str] = []
    for url in urls:
        sample = url.replace(HOLE, "x1")
        for regex, app in table:
            if regex.match(sample):
                found.add(app)
                break
        else:
            if HOLE not in url.split("/api/", 1)[-1][:1]:
                unknown.append(url)
    return found, unknown


# --- 파일 하나 ---------------------------------------------------------------


#: 시험 꾸러미 안의 모듈 — `tests.x` · `tests.integration.x` · `<앱>.tests.x` (+ 그 안의 이름)
TEST_REF = re.compile(r"^(?:[a-z_]+\.)?tests(?:\.integration)?\.(\w+)(?:\.(\w+))?")
TEST_PKG = re.compile(r"^(?:[a-z_]+\.)?tests(?:\.integration)?$")


@dataclass
class Info:
    name: str
    tree: ast.Module
    apps: set[str] = field(default_factory=set)
    #: 시험 꾸러미의 모듈 → 가져온 이름(None 이면 모듈 통째)
    deps: dict[str, set[str] | None] = field(default_factory=dict)
    #: 이 파일의 이름 → (가져온 모듈, 그 모듈의 이름)
    aliases: dict[str, tuple[str, str]] = field(default_factory=dict)
    config: bool = False


def _need(info: Info, dep: str, name: str | None) -> None:
    if name is None or info.deps.get(dep, set()) is None:
        info.deps[dep] = None
    else:
        info.deps.setdefault(dep, set()).add(name)  # type: ignore[union-attr]


def scan(path: Path, apps: frozenset[str]) -> Info:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    info = Info(path.stem, tree)
    for node in ast.walk(tree):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = f"tests.{module}" if module else "tests"
            ref = TEST_REF.match(module)
            if TEST_PKG.match(module):  # from tests import test_x (as y) — 모듈 통째
                for a in node.names:
                    _need(info, a.name, None)
            elif ref and not ref.group(2):
                for a in node.names:
                    _need(info, ref.group(1), a.name)
                    info.aliases[a.asname or a.name] = (ref.group(1), a.name)
            else:
                modules = [module]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            ref = TEST_REF.match(node.value)
            if ref and DOTTED.match(node.value):
                _need(info, ref.group(1), ref.group(2))
            elif DOTTED.match(node.value) and node.value.split(".", 1)[0] in apps:
                modules = [node.value]
        for name in modules:
            ref = TEST_REF.match(name)
            if ref:
                _need(info, ref.group(1), None)
            elif name.split(".", 1)[0] in apps:
                info.apps.add(name.split(".", 1)[0])
            elif name.startswith(CONFIG_MODULES):
                info.config = True
    return info


def _top_level(tree: ast.Module) -> dict[str, ast.AST]:
    out: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name):
                    out[t.id] = node
    return out


def reach(stem: str, names: set[str] | None, infos: dict[str, Info], seen: set[tuple[str, str]]) -> tuple[set[str], list[str], bool]:
    """(앱, 주소, 전체 주소에 기대는가) — 모듈 `stem` 의 `names`(None 이면 통째)가 닿는 것.

    다른 시험 파일에서는 가져온 이름과 그 이름이 부르는 같은 파일의 이름만 따라간다 — 헬퍼 하나 때문에 그 파일이
    부르는 주소 전부를 물려받지 않게. 앱은 모듈 통째로 센다(빠뜨리면 선택 실행이 이 시험을 놓친다).
    """

    info = infos.get(stem)
    if info is None:
        return set(), [], False
    apps, urls, config = set(info.apps), [], info.config
    if names is None:
        if (stem, "*") in seen:
            return apps, urls, config
        seen.add((stem, "*"))
        urls += _url_literals(info.tree)
        follow: list[tuple[str, set[str] | None]] = list(info.deps.items())
    else:
        top = _top_level(info.tree)
        todo, follow = list(names), []
        while todo:
            name = todo.pop()
            if (stem, name) in seen:
                continue
            seen.add((stem, name))
            if name in info.aliases:
                follow.append((info.aliases[name][0], {info.aliases[name][1]}))
            node = top.get(name)
            if node is None:
                continue
            urls += _url_literals(node)
            todo += [n.id for n in ast.walk(node) if isinstance(n, ast.Name) and n.id != name]
        # 모듈 통째로 가져온 것(`from tests import test_x as y`)·문자열로 가리킨 것은 이 파일 몫 그대로 따라간다
        follow += [(d, n) for d, n in info.deps.items() if n is None]
    for dep, dep_names in follow:
        sub_apps, sub_urls, sub_config = reach(dep, dep_names, infos, seen)
        apps |= sub_apps
        urls += sub_urls
        config |= sub_config
        # 앱은 모듈 통째로
        if dep in infos:
            apps |= _module_apps(dep, infos, set())
    return apps, urls, config


def _module_apps(stem: str, infos: dict[str, Info], seen: set[str]) -> set[str]:
    if stem in seen or stem not in infos:
        return set()
    seen.add(stem)
    out = set(infos[stem].apps)
    for dep in infos[stem].deps:
        out |= _module_apps(dep, infos, seen)
    return out


# --- 읽기 --------------------------------------------------------------------


def _module_files() -> dict[str, Path]:
    """`tests.<이름>` 로 불리던 모듈 → 지금 파일(옮긴 시험 포함)."""

    out = {p.stem: p for p in TESTS.glob("*.py")}
    for p in sorted(BACKEND.glob("*/tests/test_*.py")) + sorted((TESTS / INTEGRATION).glob("test_*.py")):
        out.setdefault(p.stem, p)
    return out


def touched() -> dict[str, set[str] | None]:
    """시험 파일(backend 기준 경로) → 닿는 앱(import·주소). pytest 선택 실행(#1088)이 읽는다.

    None 은 「다 안 보인다」 — 전체 주소(config)에 기대거나, 정적으로 안 보이는 주소를 불러 늘 도는
    파일(OVERRIDES)이다. 고르는 쪽은 None 을 늘 돌린다.
    """

    table = load_table()
    routes = route_table()
    files = _module_files()
    infos = {stem: scan(p, frozenset(table)) for stem, p in files.items()}
    out: dict[str, set[str] | None] = {}
    for p in files.values():
        if not p.name.startswith("test_"):
            continue
        rel = p.relative_to(BACKEND).as_posix()
        if p.name in OVERRIDES:
            out[rel] = None
            continue
        apps, urls, config = reach(p.stem, None, infos, set())
        uapps, _ = url_apps(urls, routes)
        out[rel] = None if config or "config" in uapps else apps | uapps
    return out
