# Phase 2 Implementation Status

Status: asynchronous evidence-processing vertical slice running and verified  
Date: 13 August 2026  
Branch: `codex/phase0-bootstrap`

## Outcome

Evidence no longer stops in quarantine. A durable processing job is created in the same
transaction as each accepted artifact. Celery retrieves the private object, applies fail-closed
policy checks, safely extracts source text, creates bounded source-addressable chunks, projects
them into Qdrant, advances canonical packet state, and emits durable Kafka lifecycle events.

The web application polls this state and displays processing progress, classification and the
latest extracted evidence without exposing MinIO keys or service credentials.

## Delivered

- Alembic revision `0002_phase2` for processing jobs, attempts, chunks, inbox and event log;
- separately packaged `evidence_worker` microservice with its own Dockerfile;
- Celery/Redis dispatch plus database-backed recovery of undispatched jobs;
- bounded leases, attempt history, retries and terminal recovery states;
- deterministic policy scanner adapter for malware-test signatures, active PDF content,
  macro-capable DOCX content and external DOCX relationships;
- fail-closed manual-review routing for unsafe, encrypted, malformed or textless inputs;
- safe extractors for PDF, DOCX, Markdown, UTF-8 text and KPI CSV;
- source locators for text lines, PDF pages/lines, DOCX blocks/tables and CSV rows;
- deterministic maximum-size chunking with content hashes and stable Qdrant point IDs;
- local whole-word classification and local normalized hash embeddings with no AI API key;
- Qdrant collection creation, idempotent upsert and artifact-version deletion support;
- Kafka idempotent producer with at-least-once transactional-outbox delivery;
- Kafka consumer with a payload-hash-checked idempotent inbox and canonical event log;
- API endpoints for indexed evidence chunks and processing summaries;
- web polling, processing summary, artifact outcome and newest-chunk preview;
- API version `0.2.0` and database-aware readiness.

## State flow

```text
QUARANTINED -> SCANNING -> PARSING -> INDEXING -> READY
                    |          |
                    +----------+-> MANUAL_REVIEW (policy/extraction failure)
                               +-> QUEUED retry -> RECOVERY_REQUIRED (retry exhausted)
```

When every active artifact is ready, the packet moves to `EVIDENCE_REVIEW`. A policy or safe
extraction failure moves it to `MANUAL_REVIEW`. An exhausted transient failure moves it to
`RECOVERY_REQUIRED`.

## API additions

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/v1/packets/{packet_id}/evidence/processing-summary` | Job and indexed-chunk totals |
| GET | `/api/v1/packets/{packet_id}/evidence/chunks` | Authorized indexed chunks and locators |

Artifact responses now include the public processing-job ID, classification, confidence,
chunk count and safe error code. Only chunks whose Qdrant upsert completed are exposed.

## Runtime proof

- the local Celery worker connected to authenticated Redis and reported ready;
- Celery Beat recovered and dispatched two pre-existing durable jobs;
- both jobs completed as `READY` against real MinIO, PostgreSQL and Qdrant;
- Beat published their lifecycle events through Kafka;
- the dedicated Kafka consumer persisted processed inbox/event-log records;
- browser upload visibly progressed from `QUARANTINED`/processing to `READY`;
- browser result showed `PROJECT_EVIDENCE`, one indexed chunk and packet
  `EVIDENCE_REVIEW`;
- an integration test sent the standard inert antivirus test signature through the full
  processor and proved `REJECTED` plus packet `MANUAL_REVIEW` with zero exposed chunks.

## Verification evidence

- Ruff: clean;
- Mypy strict mode: clean across 37 Python source files;
- Pytest: all 26 local tests passed, including three real-infrastructure integrations;
- the external SuperDocs connectivity test was intentionally deselected;
- all TypeScript workspaces passed strict typecheck;
- ESLint: clean;
- Vitest web test: passed;
- web, Word add-in and shared-contract production builds: passed;
- evidence-worker container image built successfully (`promotion-evidence-worker:phase2`);
- web Phase 2 chunk: 8.80 kB (2.95 kB gzip);
- API health and database readiness: HTTP 200 on version `0.2.0`;
- PostgreSQL, Redis, Kafka, Qdrant and MinIO: healthy;
- npm production audit: zero known vulnerabilities;
- Python dependency audit: zero known vulnerabilities;
- Python dependency consistency: no broken requirements;
- `git diff --check`: clean.

## Security properties

- source objects remain private and opaque MinIO keys never enter API responses;
- parsers receive bytes only after validation and policy scanning;
- archive expansion limits remain enforced before asynchronous processing;
- no shell, macro, JavaScript or external relationship is executed;
- classification and embeddings run locally and require no external credential;
- state-changing intake remains tenant-scoped, scope-checked and idempotent;
- PostgreSQL is canonical; Redis, Kafka and Qdrant can be recovered or rebuilt;
- Kafka duplicate delivery is safe, while same-ID/different-payload replay fails closed;
- production Qdrant configuration rejects plaintext HTTP;
- the only planned development API credential remains `SUPERDOCS_API_KEY`, which is blank and
  backend-only.

## Running processes

| Component | Command |
|---|---|
| API | `python -m uvicorn promotion_gateway.app:create_app --factory --host 127.0.0.1 --port 8000` |
| Web | `npm run dev:web` |
| Evidence worker | `npm run dev:worker` |
| Scheduler/outbox publisher | `npm run dev:beat` |
| Kafka inbox consumer | `npm run dev:consumer` |

PostgreSQL, Redis, Kafka, Qdrant and MinIO continue to run through `npm run infra:up`.

## Intentionally pending for Phase 3

- rubric-criterion persistence and deterministic coverage calculation;
- semantic retrieval constrained by tenant, packet and artifact authorization;
- evidence-to-criterion mappings with citation resolution;
- reviewer decisions, override reasons and append-only audit records;
- web reviewer workspace for covered, weak, missing and conflicting criteria;
- claims proposed from approved evidence with mandatory citation gates;
- enterprise antivirus integration behind the existing scanner adapter;
- live SuperDocs connectivity after the development API key is supplied.

## Repeat verification

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
npm audit --omit=dev
.\.venv\Scripts\python.exe -m pip_audit --skip-editable
```
