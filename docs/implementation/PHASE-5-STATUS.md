# Phase 5: Live SuperDocs integration

Status: complete and live-verified  
Date: 13 August 2026  
API version: `0.5.0`

## Outcome

Phase 5 connects controlled in-review document versions to the live SuperDocs async API without
exposing the development key to the browser. The employee starts a bounded editing instruction,
the backend persists the provider session and job, the UI polls recoverable state, and the reviewer
explicitly approves or rejects every proposed change. Approved changes are applied only when all
approved claims, `[C#]` markers, exact evidence quotes and `data-chunk-id` anchors remain intact.

## Delivered

- Alembic revision `0007_phase5` for durable provider jobs, change decisions, continuation
  decisions, expiry, retry metadata, progress and append-only review records;
- one active provider job per document enforced in PostgreSQL;
- backend-only provider key, session ID and job ID handling;
- current SuperDocs async states: pending, in progress, awaiting review, continuation, completed,
  failed, cancelled and expired;
- explicit `If-Match` concurrency control and idempotency for provider decisions;
- human review with side-by-side before/after cards;
- configurable Standard, High and Maximum provider precision without exposing provider internals;
- `data-chunk-id` generation and preservation on controlled HTML blocks;
- exact-change application from reviewer-approved snapshots, not untrusted whole-document output;
- fail-closed grounding verification before canonical HTML is updated;
- immutable approved document content and a controlled revision action;
- SuperDocs-aware DOCX/PDF rendering followed by existing claim/citation reparsing;
- API version `0.5.0` and a configured/backend-only status surface.

## API surface

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/v1/packets/{packet_id}/superdocs/jobs` | List persisted provider jobs |
| POST | `/api/v1/packets/{packet_id}/superdocs/jobs` | Start a controlled async edit |
| POST | `/api/v1/packets/{packet_id}/superdocs/jobs/{job_id}/refresh` | Reconcile provider state |
| POST | `/api/v1/packets/{packet_id}/superdocs/jobs/{job_id}/decisions` | Submit reviewer decisions |
| POST | `/api/v1/packets/{packet_id}/superdocs/jobs/{job_id}/continue` | Decide a large-edit continuation |
| POST | `/api/v1/packets/{packet_id}/superdocs/jobs/{job_id}/cancel` | Cancel eligible provider work |

Provider identifiers and credentials are not returned by these endpoints.

## Live verification evidence

Packet `pkt_-NP4oOJKe4qmd2dmyfhWYA` was used with its synthetic evidence. A controlled version 2 was
created, sent to the live provider with an instruction to change only the title, reviewed in the
web UI and explicitly approved by the reviewer. The recovered durable state was:

```text
document v2: APPROVED / SUPERDOCS
provider job: COMPLETED / 100% / approval round 1
provider decisions: 1
verified exports: 1 DOCX
packet: COMPLETE
```

The final title includes `Phase 5 verified`; the original approved claim, citation marker, exact
evidence quote and all source chunk anchors were preserved. The append-only audit chain includes
`SUPERDOCS_CHANGES_DECIDED` for the provider decision.

## Verification

- Ruff: clean;
- Mypy strict mode: clean across 56 Python source and test files;
- Pytest: 32 local/infrastructure tests passed;
- live SuperDocs credential contract: passed;
- frontend lint, strict TypeScript, Vitest and production builds: passed;
- live browser flow: passed;
- post-provider DOCX generation and reparsing: verified;
- API health/readiness: HTTP 200, version `0.5.0`;
- SuperDocs integration status: configured, backend-only.

## Credential boundary

`SUPERDOCS_API_KEY` is stored only in the ignored local `.env` file. It is not present in source,
browser bundles, API payloads, provider job responses, logs or tracked documentation. Because the
key was pasted into a chat message during development, rotate it before any shared or production
use and update only the secret store or ignored `.env` value.

## Remaining Phase 6

- production identity/SSO and tenant provisioning;
- managed secrets, TLS, deployment manifests and backup/restore drills;
- centralized logs, metrics, traces, alerts and operational dashboards;
- load, resilience, disaster-recovery and final security acceptance testing.
