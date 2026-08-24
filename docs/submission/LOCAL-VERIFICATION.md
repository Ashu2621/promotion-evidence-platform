# Local Verification Record

Initially verified by Ashutosh's local development environment on **20 August 2026** and fully
revalidated before GitHub handoff on **24 August 2026**. This record covers reproducible local
implementation evidence. The GitHub PR state is recorded separately; it does not claim that the
case-study post, video uploads, application form, PR merges, or evaluator acceptance have occurred.

## Verified results

| Gate | Result |
|---|---:|
| Python unit tests | 212 passed |
| PostgreSQL/Redis/Kafka/Qdrant/MinIO integration tests | 13 passed |
| Web UI tests | 4 passed |
| Word add-in tests | 2 passed |
| Promotion Packet Builder standalone tests | 10 passed |
| Crash-resume standalone tests | 1 passed |
| Async review FSM standalone tests | 134 passed |
| Current SuperDocs read-only contract | 2 passed: list sessions; MCP health/tool discovery |
| Ruff / strict MyPy / Bandit | Pass; MyPy checked 91 source files |
| Python / npm dependency audit | 0 known vulnerabilities / 0 npm vulnerabilities |
| Compose / migration | 5 services healthy / migration `0013_kafka` |
| Clean-clone CI reproduction (24 August) | 212 quality tests without infrastructure; 13 integration tests on fresh isolated volumes with deterministic seed |
| One-command start/stop | 5 application processes alive; health `ok`, readiness `ready`, web HTTP 200; clean stop |
| Kubernetes render | 25 valid YAML documents |
| Authenticated load check | 500/500 HTTP 200; p95 360.90 ms at concurrency 25 |
| Backup and isolated restore | Pass; 11 object hashes verified |
| API image Scout scan | `dd7be5068d5b`: 0 Critical, 0 High |
| Worker image Scout scan | `072b3b380fa2`: 0 Critical, 0 High |
| Web image Scout scan | `8124533e7dd3`: 0 Critical, 0 High |
| Public-builder browser DOM | Pass; search, exact-quote gate, revised-round gate and export gate visible |

The Python images use `python:3.12.14-slim-trixie`, install the exact
`requirements-prod-lock.txt`, and remove the unused vulnerable Perl runtime.
The earlier Bookworm image failed the High-severity gate because of a distribution OpenSSL advisory;
that image is not the release target.

## Canonical commands

```powershell
.\scripts\start_local.ps1
.\.venv\Scripts\python.exe -m pytest -m "not integration and not live" -W error
.\.venv\Scripts\python.exe -m pytest -m "integration and not live" -W error
npm run lint
npm run typecheck
npm test
npm run build
npm audit --audit-level=high
npm run lifecycle:quick
.\.venv\Scripts\python.exe scripts\engineering_lifecycle.py --profile full-local --fail-fast
.\scripts\stop_local.ps1
```

Each public package also runs from its own directory using its documented command. The builder uses a
fake MCP transport offline. Current read-only SuperDocs connectivity passed on 20 August 2026; the
mutating provider record remains the bounded synthetic proof from 14 August 2026 in
`docs/submission/raw/superdocs-live.json`. The hardened exact-quote and revised-round logic added afterward
is covered offline and is intentionally not represented as a new mutating provider run.

Machine-readable consolidated results are in `docs/submission/raw/release-verification.json`; the load
sample is in `docs/submission/raw/api-load.json`.
