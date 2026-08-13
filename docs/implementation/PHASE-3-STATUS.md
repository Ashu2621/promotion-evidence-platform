# Phase 3 Implementation Status

Status: reviewed rubric coverage and citation-backed claims running and verified  
Date: 13 August 2026  
Branch: `codex/phase0-bootstrap`

## Outcome

Indexed evidence is now analyzed against versioned rubric criteria. The system produces
deterministic evidence mappings, exposes covered/weak/missing/conflicting states, and requires a
reviewer decision before a mapping can become a claim. Every proposed claim carries an exact
source quote and locator. A database constraint prevents approval unless the citation and its
evidence mapping are approved.

## Delivered

- Alembic revisions `0003_phase3`, `0004_phase3_aggregate_retention`, and
  `0005_phase3_decision_retention`;
- four deterministic promotion criteria with stable public IDs and versioned definitions;
- durable criteria-analysis jobs with leases, attempts, retry state and Celery recovery;
- tenant- and packet-filtered Qdrant retrieval followed by PostgreSQL re-authorization;
- deterministic whole-token scoring, top-three evidence mapping and conflict detection;
- coverage computation for `COVERED`, `WEAK`, `MISSING`, and `CONFLICTING`;
- reviewer-only approve/reject decisions with reasons, optimistic version checks and exact
  idempotent replay;
- citation-backed claim generation from approved evidence mappings;
- an append-only, hash-chained decision audit log and durable outbox events;
- database-enforced prohibition on approving a claim without an approved citation;
- packet transitions from `EVIDENCE_REVIEW` to `CLAIM_REVIEW` and `DOCUMENT_REVIEW`;
- React coverage cards, role switch, reviewer queue, rejection reason and citation display;
- shared TypeScript contracts for coverage, mappings, reviews, citations and claims;
- API version `0.3.0`.

## API additions

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/v1/packets/{packet_id}/evidence/search?q=...` | Authorized semantic evidence retrieval |
| GET | `/api/v1/packets/{packet_id}/coverage` | Rubric coverage, gaps, conflicts and mappings |
| GET | `/api/v1/packets/{packet_id}/reviews` | Pending reviewer decision queue |
| POST | `/api/v1/packets/{packet_id}/reviews/{review_id}/decisions` | Versioned, idempotent approval/rejection |
| GET | `/api/v1/packets/{packet_id}/claims` | Claims and exact citations |

Decision requests require reviewer scope, `If-Match`, and `Idempotency-Key`. Rejections also
require a reason. A stale version returns HTTP 412; an employee decision returns HTTP 403.

## Runtime proof

The browser verification created packet `pkt_-NP4oOJKe4qmd2dmyfhWYA`, uploaded one synthetic
text artifact, and observed the complete asynchronous pipeline:

```text
DRAFT -> EVIDENCE_PROCESSING -> EVIDENCE_REVIEW
      -> reviewer approves evidence -> CLAIM_REVIEW
      -> reviewer approves cited claim -> DOCUMENT_REVIEW
```

The worker safely extracted and indexed one chunk, the criteria worker mapped it to Measurable
impact, and the UI changed coverage from `WEAK` to `COVERED`. The proposed claim displayed the
exact source quote. After approval, no decisions remained pending and the claim was visibly
`APPROVED`.

## Verification evidence

- Ruff: clean;
- Mypy strict mode: clean across 50 source files;
- Pytest: 27 passed, including all real-infrastructure integrations;
- one external SuperDocs live test intentionally skipped because no API key is configured;
- ESLint and all TypeScript workspaces: clean;
- Vitest web test: passed;
- web, Word add-in and shared-contract production builds: passed;
- PostgreSQL, Redis, Kafka, Qdrant and MinIO: healthy;
- API health and database readiness: HTTP 200, version `0.3.0`;
- npm production audit: zero known vulnerabilities;
- Python dependency audit: zero known vulnerabilities;
- Python dependency consistency: no broken requirements;
- `git diff --check`: clean.

## Security properties

- Qdrant searches always include tenant and packet filters, then hydrate authorized rows from
  PostgreSQL;
- an employee cannot make review decisions;
- optimistic locking prevents stale reviewers from overwriting newer decisions;
- exact idempotency replay is safe and key reuse with a changed request fails closed;
- decisions and audit facts cannot be updated or deleted directly;
- audit facts form a tamper-evident SHA-256 hash chain;
- citation quotes and locators resolve to canonical indexed evidence chunks;
- claims cannot be approved without an approved mapping and citation;
- production Qdrant configuration rejects plaintext HTTP;
- no additional development credential is required; the only planned credential remains the
  backend-only `SUPERDOCS_API_KEY`.

## Running processes

| Component | Command |
|---|---|
| API | `python -m uvicorn promotion_gateway.app:create_app --factory --host 127.0.0.1 --port 8000` |
| Web | `npm run dev:web` |
| Evidence and criteria worker | `npm run dev:worker` |
| Scheduler and outbox publisher | `npm run dev:beat` |
| Kafka lifecycle consumer | `npm run dev:consumer` |

## Intentionally pending for Phase 4

- generate a document draft strictly from approved claims and their citations;
- send exact document proposals through the SuperDocs review workflow;
- apply approved proposals and reconcile provider/job state;
- verify DOCX/PDF exports by reparsing them and resolving every factual citation;
- expose verified export state and failure recovery in the web workspace;
- run the live SuperDocs contract test after the development API key is supplied.

## Repeat verification

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
npm audit --omit=dev
.\.venv\Scripts\python.exe -m pip_audit --skip-editable
```
