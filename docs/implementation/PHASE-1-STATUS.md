# Phase 1 Implementation Status

Status: packet and evidence-intake vertical slice running and verified  
Date: 13 August 2026  
Branch: `codex/phase0-bootstrap`

## Outcome

The platform now supports its first durable end-to-end workflow: a synthetic employee
starts a signed local session, creates a tenant-scoped promotion packet, uploads validated
evidence into private object storage, and sees the packet advance from `DRAFT` to
`EVIDENCE_PROCESSING`.

## Delivered

- Alembic migration tooling plus deterministic local database bootstrap and seed;
- tenant-scoped identity, catalog, packet, artifact, idempotency and outbox tables;
- signed HMAC demo sessions in an HttpOnly, SameSite cookie;
- scope enforcement for employee and reviewer demo roles;
- idempotent packet creation and artifact upload APIs;
- packet list/get/status APIs with signed cursor pagination;
- upload allow-list for PDF, DOCX, Markdown, text and KPI CSV files;
- filename, media type, size, signature, ZIP expansion, UTF-8 and CSV structure checks;
- SHA-256 duplicate detection and immutable artifact-version metadata;
- private MinIO storage with opaque tenant-prefixed object keys;
- transactional `packet.created` and `artifact.accepted` outbox events;
- React packet creation, authorized packet selection and evidence upload UI;
- normalized request-validation errors, origin enforcement and database-aware readiness;
- Windows-safe async PostgreSQL runtime through the `asyncpg` SQLAlchemy driver.

## API surface

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/v1/auth/demo/session` | Create a local synthetic role session |
| GET | `/api/v1/auth/me` | Return the current actor and scopes |
| POST | `/api/v1/packets` | Create an idempotent packet |
| GET | `/api/v1/packets` | List authorized packets |
| GET | `/api/v1/packets/{packet_id}` | Read one authorized packet |
| GET | `/api/v1/packets/{packet_id}/status` | Read packet workflow status |
| POST | `/api/v1/packets/{packet_id}/artifacts` | Validate and quarantine an artifact |
| GET | `/api/v1/packets/{packet_id}/artifacts` | List packet artifacts |

State-changing packet and artifact requests require an `Idempotency-Key`. API responses
include a request ID. Browser state-changing calls with an unapproved `Origin` fail closed.

## Verification evidence

- Ruff: clean;
- Mypy strict mode: clean across 23 Python source files;
- Pytest: all 20 local tests passed, including the real PostgreSQL/MinIO integration;
- the opt-in external SuperDocs test was intentionally deselected;
- TypeScript strict typecheck: passed;
- ESLint: clean;
- Vitest: web smoke test passed;
- production web build: passed;
- browser flow: session, packet creation and artifact upload passed;
- browser result: packet reached `EVIDENCE_PROCESSING` version 2 and artifact reached
  `QUARANTINED`;
- API readiness: HTTP 200 with a live database query;
- Docker Compose: PostgreSQL, Redis, Kafka, Qdrant and MinIO are healthy;
- npm production audit: zero known vulnerabilities;
- Python dependency audit: zero known vulnerabilities;
- Python dependency consistency check: no broken requirements.

The integration test also proves idempotent replay, mismatched-key rejection, duplicate-byte
rejection, reviewer write denial, private MinIO access, tenant-safe database lookup and two
outbox records. Its generated database and object-storage data is removed during cleanup.

## Credential boundary

No external credential is required for Phase 1. The only planned development API credential
is `SUPERDOCS_API_KEY`; it remains blank, is loaded only by the backend from ignored local
configuration, and is never returned to the browser. The live SuperDocs test therefore remains
intentionally skipped.

## Running endpoints

| Component | URL/port |
|---|---|
| Web | `http://127.0.0.1:5173` |
| API | `http://127.0.0.1:8000/api/v1` |
| API readiness | `http://127.0.0.1:8000/api/v1/readiness` |
| API docs | `http://127.0.0.1:8000/api/docs` |
| PostgreSQL | `127.0.0.1:55432` |
| Redis | `127.0.0.1:6379` |
| Kafka | `127.0.0.1:9092` |
| Qdrant | `http://127.0.0.1:6333` |
| MinIO API/console | `http://127.0.0.1:9000` / `http://127.0.0.1:9001` |

## Intentionally pending for Phase 2

- background artifact processing through Redis/Celery;
- normalized, line-addressable evidence chunks in PostgreSQL;
- transactional outbox publishing to Kafka and an idempotent consumer inbox;
- extraction adapters for PDF, DOCX, text, Markdown and KPI CSV;
- malware-scanner adapter and manual-review route for unsafe or failed inputs;
- Qdrant projection for rebuildable semantic search;
- reviewer UI and review-decision persistence;
- live SuperDocs connection, which stays blocked only on the development API key.

## Repeat verification

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
npm run infra:status
```
