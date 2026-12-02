# vendor — 샌드코프 키트

| 자리 | 내용 |
|---|---|
| `python/` | `sandcorp-kit` 휠 + sdist |
| `npm/` | `@sandcorp-kit/ui` tgz(소스 포함) |
| `src/` | 빌드 가능한 키트 전체 소스 |
| `wheelhouse/`·`npm-cache/` | 제3자 의존성(폐쇄망 묶음에만) |
| `LICENSE.md` | 사용권 |
| `NOTICE.md` | 제3자 구성요소 |
| `Pretendard-LICENSE.txt` | 글꼴 라이선스 원문(SIL OFL 1.1, `tools/vendor/` 에서 복사) |
| `CHANGELOG-*.md` | 변경 기록 |
| `SHA256SUMS` | 모든 파일 해시 |

## 가리키기

```toml
# pyproject.toml
[tool.uv.sources]
sandcorp-kit = { path = "vendor/python/sandcorp_kit-<판>-py3-none-any.whl" }
```

```json
// package.json
"@sandcorp-kit/ui": "file:vendor/npm/sandcorp-kit-ui-<판>.tgz"
```

잠금 파일(`uv.lock`·`package-lock.json`)을 커밋한다.

## 설치

```sh
(cd vendor && sha256sum -c SHA256SUMS)
uv sync --locked
npm ci
# 폐쇄망
uv export --frozen --format requirements-txt --all-groups --no-emit-project -o requirements.txt
uv venv && uv pip sync --offline --no-index --find-links vendor/wheelhouse requirements.txt
npm ci --offline --cache vendor/npm-cache
```

> 자사 서비스 — 납품 사용권 ④ 해당 없음. 그래서 이 공개 저장소에는 휠(`python/`)만 두고 소스·npm 묶음은 두지 않는다.
