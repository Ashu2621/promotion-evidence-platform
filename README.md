# Promotion Evidence Platform

Evidence-grounded promotion packet builder with explicit human review, durable asynchronous workflows, SuperDocs document editing, a rich web editor, and a Microsoft Word add-in.

Current verified milestone: submission release candidate (`0.7.0`). The final acceptance record is
[`docs/submission/ACCEPTANCE-MATRIX.md`](docs/submission/ACCEPTANCE-MATRIX.md).

## Current implementation phase

The complete Phase 0-6 implementation provides:

- strict Python/FastAPI foundation;
- backend-only SuperDocs MCP and REST clients;
- live-proven four-call upload, async edit, explicit review and export contract;
- LangGraph orchestration with PostgreSQL/SQLite checkpoints and process-kill resume proof;
- framework-neutral review state machine;
- signed local demo sessions with tenant- and scope-aware authorization;
- PostgreSQL/Alembic canonical schema and deterministic synthetic seed data;
- idempotent packet APIs with signed cursor pagination and transactional outbox events;
- validated artifact intake into a private MinIO bucket with immutable version metadata;
- a separately deployable Celery evidence-processing microservice;
- policy scanning and safe PDF, DOCX, Markdown, text and KPI CSV extraction;
- deterministic source locators, bounded chunks and local credential-free classification;
- Redis job dispatch with durable database recovery and attempt history;
- Kafka transactional-outbox publishing and tamper-aware idempotent inbox consumption;
- rebuildable Qdrant semantic projections using deterministic local embeddings;
- React/TypeScript upload polling, processing summaries and extracted-evidence preview;
- versioned rubric criteria and durable automatic criteria-analysis jobs;
- tenant-safe semantic evidence retrieval with canonical PostgreSQL re-authorization;
- covered, weak, missing and conflicting rubric coverage;
- reviewer-only, versioned and idempotent evidence/claim decisions;
- citation-backed claims with an append-only hash-chained audit trail;
- database-enforced approval gates and the React reviewer workspace;
- approved-claim document snapshots and exact document proposal review;
- current-document-only DOCX/PDF generation with private object storage;
- export reparsing that verifies every claim, citation marker and exact source quote;
- integrity-checked authorized downloads and a React document/export workspace;
- Docker Compose dependencies for PostgreSQL, Kafka, Redis, Qdrant and MinIO;
- unit, database/object-storage integration, browser, lint and build checks;
- secret-safe local configuration.
- production OIDC/JWT authentication with pre-provisioned tenant-safe identities;
- fail-fast TLS/credential checks, distributed Redis throttling, JSON logs and Prometheus metrics;
- non-root production containers and restricted Kubernetes manifests;
- pinned CI/security gates and dependency/secret/container scans;
- checksum-protected PostgreSQL/object backups with an isolated restore drill.
- canonical identity-preserving TipTap editing with XSS and citation guards;
- sideloadable Office.js task pane with exact-range, reject-no-op and stale-target protection.

Canonical business data will live in PostgreSQL. Kafka transports durable lifecycle events, Redis/Celery executes transient background work, Qdrant is a rebuildable semantic index, and MinIO/S3 stores immutable artifacts and exports.

## Security rules

- Never commit `.env` or a real API key.
- SuperDocs credentials are accepted only by backend services.
- Browser and Word clients call the platform gateway, never SuperDocs directly.
- All demo/test inputs are synthetic.
- Missing authorization, evidence, version, chunk, or Word range fails closed.

Application ingestion accepts PDF, DOCX, UTF-8 Markdown (`.md`/`.markdown`), UTF-8 text and
validated KPI CSV. The filesystem watcher intentionally accepts only text-native `.txt`, `.md`, `.csv`,
`.html` and `.htm` because it performs focused text deltas; PDF/DOCX enter through the application
upload pipeline. The public Promotion Packet Builder declares its own provider-native set and limits.

## Local prerequisites

- Python 3.12+
- Node.js 24+
- Docker Desktop with Compose
- Git

`kubectl` is needed to render the production Kubernetes base. A real Kubernetes cluster is required
only for the pending target-environment acceptance gate.

## One-command fresh-clone start

From a fresh clone, the following single command creates local configuration and the virtual environment,
installs locked Python/Node dependencies, starts all five infrastructure dependencies, migrates/seeds the
database, and starts the API, web app, worker, scheduler and lifecycle consumer:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_local.ps1
```

Open `http://127.0.0.1:5173`. Logs and the recoverable process registry live under the ignored
`runtime/local/` directory. Stop everything with
`powershell -ExecutionPolicy Bypass -File scripts\stop_local.ps1`.

## Manual bootstrap

```powershell
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -r requirements-lock.txt
.\.venv\Scripts\python -m pip install --no-deps -e .
npm install
npm run infra:up
npm run db:bootstrap
```

Set `SUPERDOCS_API_KEY` only in the ignored `.env` file or your secret manager. Do not paste it into source files or command history.

`requirements-lock.txt` pins the local verification environment; `requirements-prod-lock.txt` is the
smaller exact production-image dependency set. Python images install the production lock first and then
install this project with `--no-deps`, so a rebuild cannot silently resolve newer transitive versions.

## Run quality checks

The lifecycle runner covers this self-contained repository and writes machine-readable and
Markdown evidence reports:

```powershell
npm run lifecycle:inventory
npm run lifecycle:quick
npm run lifecycle:full
```

The full profile adds local infrastructure, migrations, integration tests,
container builds and fixable high/critical CVE gates, an authenticated load benchmark,
and an isolated backup/restore drill. Production publishing and deployment stay
approval-gated. See
[`docs/operations/ENGINEERING-LIFECYCLE.md`](docs/operations/ENGINEERING-LIFECYCLE.md)
for profile details.

```powershell
.\.venv\Scripts\python -m ruff check .
.\.venv\Scripts\python -m mypy services packages
.\.venv\Scripts\python -m pytest
npm test
npm run build
npm run infra:config
.\scripts\verify.ps1
```

## Manual component start

```powershell
npm run infra:up
npm run db:bootstrap
.\.venv\Scripts\python -m uvicorn promotion_gateway.app:create_app --factory --host 127.0.0.1 --port 8000
npm run dev:web
```

Run each background component in its own terminal:

```powershell
npm run dev:worker
npm run dev:beat
npm run dev:consumer
```

Celery carries transient work through Redis, but every processing job remains durable in
PostgreSQL. Beat redelivers undispatched jobs and publishes the transactional outbox. The Kafka
consumer persists each lifecycle event once in the inbox/event log. Qdrant is a rebuildable
projection; PostgreSQL remains canonical.

Rebuild the configured Qdrant collection from canonical READY chunks (this intentionally replaces
only the exact configured collection):

```powershell
npm run vectors:rebuild
```

Health endpoints:

- `GET http://127.0.0.1:8000/api/v1/health`
- `GET http://127.0.0.1:8000/api/v1/readiness`

Local OpenAPI documentation is available at `http://127.0.0.1:8000/api/docs`.
Start the synthetic employee session from the web application; the browser receives an
HttpOnly cookie and never receives the SuperDocs credential.

### Evidence Replay / Proof Mode

The release-candidate Evidence Replay surface reconstructs a run without making a new
model/provider call. It exposes tenant-scoped, bounded read APIs for run selection, claim/source
proof and independent verification:

- `GET /api/v1/packets/{packet_id}/agent/runs`
- `GET /api/v1/packets/{packet_id}/agent/runs/{run_id}/proof`
- `GET /api/v1/packets/{packet_id}/agent/runs/{run_id}/proof/verify`

Every generated claim includes its exact source identity and quote (redacted when the actor lacks
`artifacts:read`), before/after content, reviewer decision, and current/previous SHA-256. Incremental
runs prove preserved claims against both run states. Run events are append-only and hash-chained;
the verification endpoint recomputes claim, citation, event-chain and existing export-manifest
checks. The visual event replay happens in the browser from stored events and never mutates state.

The same web application exposes the durable agent control and exact source evidence inside each
selected packet. Start a normal run or a deterministic recovery demo, then switch to the reviewer
role for retry/skip/escalate and item-level decisions. This surface is available from the single
fresh-clone start at `http://127.0.0.1:5173/#agent-workflow`.

Local hashing supplies Phase 2 embeddings and classification, so it requires no external AI
credential. Production deployments must use TLS for Qdrant and secret-manager-backed service
credentials.

## Production release candidate

Production OIDC uses Authorization Code + PKCE in the browser and verifies API bearer tokens against
the configured JWKS URL, issuer and audience. Provision users without handling their access tokens:

```powershell
.\.venv\Scripts\python scripts\provision_oidc_identity.py --help
```

Render the hardened Kubernetes base:

```powershell
kubectl kustomize infrastructure/kubernetes/base
```

Example hostnames and zero image digests must be replaced in a deployment overlay. Never apply
`infrastructure/kubernetes/secret.template.yaml` with placeholders or real values committed to Git.
See [`docs/operations/PRODUCTION-RUNBOOK.md`](docs/operations/PRODUCTION-RUNBOOK.md),
[`docs/operations/BACKUP-RESTORE-RUNBOOK.md`](docs/operations/BACKUP-RESTORE-RUNBOOK.md) and
[`docs/operations/SECURITY-ACCEPTANCE.md`](docs/operations/SECURITY-ACCEPTANCE.md).

## SuperDocs connectivity

The connectivity check is backend-only and initializes the official MCP server, discovers the
required tools and performs its health check. The complete upload/edit/review/export contract uses
Streamable HTTP MCP. The REST adapter intentionally covers edit/review/export compatibility only; it is
not advertised as an ingest fallback. Files above 100 KB can use the client's presigned streaming path,
up to the provider's declared 100 MB limit.

```powershell
$env:SUPERDOCS_LIVE_TESTS='true'
.\.venv\Scripts\python -m pytest -m live
```

The live test skips unless both `SUPERDOCS_LIVE_TESTS=true` and `SUPERDOCS_API_KEY` are present.

## Word task pane

The Office.js add-in uses trusted local HTTPS and talks only to the gateway. Install dependencies,
run `npm run dev --workspace @promotion/word-addin`, then sideload
`apps/word-addin/manifest.xml` in Word. The first development run creates/trusts a localhost Office
certificate. Load a packet/document review, map backend chunk IDs to exact paragraph content
controls, make one decision per proposal and apply only approved ranges. Missing, duplicate or stale
targets fail closed; reject is a document no-op. A pending approved plan is stored in document
settings so a task-pane reload can resume without duplicating already-applied text.

## Declared inputs and assumptions

- Agent Task accepts TXT, Markdown, HTML and declared KPI CSV evidence whose extracted text is
  available to the graph; application ingestion additionally accepts PDF and DOCX.
- Synthetic/public inputs only. No confidential employer or third-party data belongs in tests/demos.
- PostgreSQL is canonical. Redis, Kafka and Qdrant are execution/projection systems, never approval
  authorities.
- SuperDocs failures degrade to explicit provider errors; local document generation stays available,
  but a SuperDocs-edited document can only export from its completed provider session.
- The local deterministic embedding is a credential-free demonstration, not a production semantic
  model. Production provider/model, OIDC, TLS endpoints and secret manager remain environment choices.
- Word mapping supports uniquely matching text paragraphs/content controls; tables, floating shapes
  and raw Word XML are intentionally unsupported and fail closed.

## Repository layout

```text
apps/                   Web and Word clients
services/               Gateway and domain services
packages/               Shared versioned contracts and reusable libraries
infrastructure/         Compose, Kustomize, migrations and synthetic seed assets
tests/                  Unit, contract, integration and live tests
docs/                   ADRs, runbooks and implementation notes
```
