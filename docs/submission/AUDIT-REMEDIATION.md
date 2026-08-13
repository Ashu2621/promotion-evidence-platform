# Audit Remediation Record

Date: 2026-08-14

Baseline: `0.7.0` submission release candidate

Scope: 31-item Promotion Evidence Platform audit plus live chat visibility

## Outcome

All four P0, six P1, ten P2, and eleven P3 findings were remediated and verified. The
SuperDocs chat is now a visible, linked workspace surface with persisted prompts, conversation
history, material-change filtering, explicit review controls, and clear draft/role/status gates.

## Remediation matrix

| Priority | Finding | Resolution |
|---|---|---|
| P0 | Packet search fails | Corrected the PostgreSQL escape literal and added `%`, `_`, and `\` regression coverage. |
| P0 | Unhandled failures violate API contract | Added an outer catch-all error middleware and safe `ErrorEnvelope` response. |
| P0 | Error responses lack CORS | Made CORS outermost and verified CORS plus request IDs on unexpected 500 responses. |
| P0 | Tracebacks discarded | Structured logs now include the formatted traceback. |
| P1 | Client idempotency defeated | Keys are created per logical intent and reused by retries; deterministic versioned keys protect decisions, edits, and exports. |
| P1 | PENDING keys never recover | Expired records are reclaimed with a bounded opportunistic sweep. |
| P1 | Background editor overwrite | Dirty work is preserved; remote changes require merge or discard, with a before-unload guard. |
| P1 | Multi-chunk edits under-reported | Touched chunks are derived from a baseline HTML diff. |
| P1 | Qdrant clients leaked | Vector clients are reused and closed during application shutdown. |
| P1 | Readiness checks only PostgreSQL | Readiness probes PostgreSQL, Redis, Qdrant, object storage, and Kafka with bounded timeouts. |
| P2 | Metrics fail open | Enabled metrics require a configured bearer token. |
| P2 | No-op provider changes | Normalized no-op edits are removed before review and completion. |
| P2 | Fabricated rejection reason | Reviewers must enter a real rejection reason. |
| P2 | Packet aggregates always zero | Packet and status responses now use canonical coverage, pending-review, and active-work data. |
| P2 | Swagger unavailable | `/docs` redirects to `/api/docs`; the docs CSP permits only required Swagger assets. |
| P2 | Duplicate selection requests | Refresh occurs only when processing transitions from active to zero. |
| P2 | Infinite processing polling | Polling backs off and stops with a visible stalled state after two minutes. |
| P2 | Shared contracts unused | The web client imports core API contracts from the shared TypeScript package. |
| P2 | Pagination unreachable | Packet and evidence cursor navigation is wired through API and UI. |
| P2 | Cookie reader drift | Authentication, rate limiting, and origin protection use the configured cookie name. |
| P3 | Session/cursor/config/operations polish | Added verify-time secret checks, accurate expiry, expiring dedicated cursors, browser-origin fail-closed handling, MinIO timeouts and least privilege, streaming exports, expensive-GET throttling, single app creation, centralized version metadata, and corrected editor/filter branches. |

## Verification evidence

- Ruff: passed.
- Strict mypy: passed across 83 Python source files.
- Bandit: passed.
- Python unit suite: 61 tests passed; measured unit coverage is 60.29% with a 58% CI floor.
- Integration suite: 11 tests passed.
- Live SuperDocs development contract: 2 tests passed.
- Web and Word add-in tests: 4 tests passed.
- Web, Word add-in, and shared-contract production builds: passed.
- Python dependency audit, `pip check`, repository secret scan, and npm audit: passed with zero known vulnerabilities.
- Kubernetes render: 24 expected resources.
- Live health/readiness: healthy, with all five dependencies ready.
- Live browser: chat visible at `/#superdocs-chat`; persisted conversation, five material changes, five review controls, and required rejection feedback verified.

## Credential handling

The SuperDocs development credential remains backend-only and is not copied into source,
client bundles, logs, tests, or this record. Rotate any credential that was pasted into a chat or
screenshot before a real submission or deployment.
