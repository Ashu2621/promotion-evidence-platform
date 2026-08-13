# Phase 0 Implementation Status

Status: foundation running and verified  
Date: 13 August 2026  
Branch: `codex/phase0-bootstrap`

## Delivered

- private monorepo foundation for Python and TypeScript workspaces;
- FastAPI gateway with request IDs, restricted CORS, trusted hosts, no-store API responses and defensive browser headers;
- secret-safe SuperDocs server client for sessions, async edits, polling, approval decisions, continuation, cancellation and export;
- pure, framework-neutral review state machine with version, duplicate-event, terminal-state and recovery guards;
- responsive React/Vite dashboard and lazy-loaded TipTap editor foundation;
- Office.js Word task-pane shell and sideload manifest foundation;
- shared TypeScript contract package;
- pinned Docker Compose services for PostgreSQL, Redis, Kafka, Qdrant and MinIO;
- PostgreSQL bootstrap for ten service-owned schemas;
- one-command verification script.

## Verified evidence

- Ruff: clean;
- Mypy strict mode: clean across 15 source files;
- Pytest: 15 offline tests passed; 1 opt-in live SuperDocs test excluded;
- TypeScript: all workspaces pass strict typecheck;
- ESLint: clean;
- Vitest: web smoke test passed;
- production builds: web, Word shell and shared contracts passed;
- npm production dependency audit: zero known vulnerabilities;
- Python environment dependency audit: zero known vulnerabilities (the unpublished local project itself is not a PyPI audit target);
- initial web JavaScript: 229.22 kB (71.62 kB gzip);
- editor isolated into a lazy chunk: 327.89 kB (99.93 kB gzip);
- browser desktop and mobile layout inspected;
- browser CTA, lazy editor and formatting interaction tested with zero console errors;
- API health probe returned HTTP 200 with the supplied request ID and defensive headers;
- all five Docker dependencies are running and healthy;
- PostgreSQL created all ten expected schemas;
- Redis authenticated probe returned `PONG`;
- Kafka broker command succeeded;
- Qdrant authenticated collection probe succeeded;
- MinIO liveness returned HTTP 200.

## Running endpoints

| Component | URL/port |
|---|---|
| Web | `http://127.0.0.1:5173` |
| API | `http://127.0.0.1:8000/api/v1` |
| API docs (local only) | `http://127.0.0.1:8000/api/docs` |
| PostgreSQL | `127.0.0.1:55432` |
| Redis | `127.0.0.1:6379` |
| Kafka | `127.0.0.1:9092` |
| Qdrant | `http://127.0.0.1:6333` |
| MinIO API/console | `http://127.0.0.1:9000` / `http://127.0.0.1:9001` |

Port `55432` is used because an existing local PostgreSQL process already owns `5432`; that process was left untouched.

## Intentionally pending

- `SUPERDOCS_API_KEY` is not present in the project environment, so the live connectivity test is not run;
- no external API credential other than the development SuperDocs key is required;
- Phase 1 still needs canonical migrations/tables, repositories, transactional outbox/inbox and the first artifact-to-review vertical slice;
- the Word task pane is a compiled shell; HTTPS development certificates and an exact-range Office host test belong to the document-client phase;
- Kubernetes/Helm/kind deployment remains a later acceptance phase.

## Repeat verification

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
npm run infra:status
```

Enable the external synthetic connectivity test only after adding the development key to the ignored `.env` file:

```powershell
$env:SUPERDOCS_LIVE_TESTS='true'
.\.venv\Scripts\python.exe -m pytest -m live
```
