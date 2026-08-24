# Submission Acceptance Matrix

Release: `0.7.0`  
Basis: `SuperDocs-Task-Engineer.pdf`, selected open-list cards and the product requirements.

## Conformance summary

This is an implementation/evidence record, not a prediction of reviewer scoring. Statuses distinguish
locally executable evidence from acceptance that still requires an external service or host.

| Deliverable | Status | Evidence state |
|---|---|---|
| Task 1 - agentic document system | Implemented; locally verified | All mandatory behaviors plus dynamic planning, MCP and incremental causal proof |
| Task 2 - Promotion Packet Builder | Implemented; locally verified | Multi-document upload/search/templates, grounded review, idempotency and streamed export |
| Task 3 - buyer-specific use cases | Prepared | Ten buyer/operator/company-specific hypotheses |
| Task 4 - write-up, diagram, answers | Partial external gate | Written artifacts are complete; required video/public handoff is not claimed |
| S1 - measured case study | Prepared; external publication gate | Byline, declared method, variance/raw data, constraints, cost, limits and next changes are complete; public URL is pending |
| S2 - crash-resume demo | Implemented; locally verified | Real OS kill, fresh-process reconciliation, valid export and zero duplicate effects |
| S3 - review FSM library | Implemented; locally verified | Declarative FSM, durable adapter, framework binding, reconciliation and exhaustive tests |

No aggregate percentage is reported: local implementation coverage is not equivalent to external
production or evaluator acceptance.

## Mandatory Task 1 - Agentic document system

| Acceptance behavior | Implementation | Executable proof | Status |
|---|---|---|---|
| Visible stages and branch-changing retry/skip/escalate | Data-driven planner selects a visible execution plan; LangGraph branches and interrupt gate remain explicit | `tests/test_agent_orchestrator.py` | Pass |
| Kill process and resume without lost work | SQLite/PostgreSQL checkpointers | `tests/test_agent_kill_resume.py`, `scripts/kill_resume_demo.py` | Pass |
| Mixed item-level human gate | Every proposal and every finding requires an explicit item decision before commit | `tests/test_agent_orchestrator.py` | Pass |
| Full machine drive including gate | Authenticated FastAPI and MCP start/get/branch/review/history tools share one runtime | `tests/test_gateway.py`, `tests/integration/test_agent_machine_workflow.py` | Pass |
| Never bluff / honest zero findings | Evidence-only drafts, blocking conflicts, zero-findings state | `tests/test_agent_orchestrator.py` | Pass |
| Fresh-clone documented setup | One command creates the environment, installs, starts infrastructure and all five processes | `README.md`, `scripts/start_local.ps1`, `scripts/stop_local.ps1` | Pass |
| Offline tests for core behaviors | Deterministic graph, fixtures, fake provider transports | Python/TypeScript test suites | Pass |
| Document prompt injection stays data | Injection scanner blocks source from command path | `tests/test_agent_orchestrator.py` | Pass |
| Concurrent runs remain isolated | Per-run thread IDs/checkpoints | `tests/test_agent_orchestrator.py` | Pass |
| Stage time and estimated cost report | Trace, timings and cost fields/API | Agent tests and machine integration | Pass |
| Incremental arrival with surgical proof | Persistent watched-location journal runs only deltas and records preserved/superseded claims plus causal change manifest | `tests/test_agent_orchestrator.py` | Pass |

## Mandatory Task 2 - Promotion packet builder

| Required behavior | Implementation | Proof | Status |
|---|---|---|---|
| Multi-document evidence | Immutable artifact versions plus public multi-attachment workflow | Phase 2 integration and public builder tests | Pass |
| Search | Tenant-safe private search plus explicit non-editing active-session search in the public builder | Phase 3 integration and `test_search_templates_and_idempotent_replay` | Pass |
| Template/document | Reusable template upload/list/select plus controlled evidence-backed document | Public builder tests and Phase 4 integration | Pass |
| Four-call SuperDocs minimum | MCP upload, async chat, explicit approve and provider export | MCP contract tests and live synthetic proof | Pass |
| Every claim links to artifact/source | Approval is blocked unless each accepted change includes an exact quoted citation resolving to an uploaded artifact; export requires grounded complete review | Public builder citation tests plus Phase 3-5 integrations | Pass |
| Revised proposals after rejection | Repeated approval rounds and polling | SuperDocs workflow/client tests | Pass |
| Key backend-only | Ignored env, no client provider import/header | secret scanner and unit tests | Pass |
| Idempotent billed intents | Browser creates one key per upload/search/edit/review/export intent and server replays the same result | Public builder idempotency tests | Pass |
| Large real files use upload path | Files over 100 KB use the verified presigned MCP path, streamed in 64 KiB chunks; 100 MB hard limit | Public builder and Python-client large-path tests | Pass |

## Selected voluntary cards

| Card | Band | Evidence | Status |
|---|---:|---|---|
| Case study from your own build, with numbers | S1 | Publish-ready bylined draft, method-before-result, constraints, cost, limits, next changes and six raw JSON files | Prepared; public post pending |
| Crash-resume durability demo | S2 | OS kill after one decision; two fresh recovery processes; provider reconciliation; mixed decision; valid DOCX; zero duplicate effects | Pass |
| Asynchronous job and review state machine as a library | S3 | Declarative reducer, SQLite outbox, real FastAPI binding, provider reconciliation and exhaustive transition matrix | Pass |

## Required Task 3/4 artifacts

| Artifact | Location | Status |
|---|---|---|
| About ten buyer-specific use cases | `docs/submission/TASK-3-BUYER-USE-CASES.md` | Pass |
| One-page measured write-up | Markdown source plus `output/pdf/promotion-evidence-one-page-writeup.pdf` | Pass; one rendered page verified |
| One-page architecture diagram | Markdown source plus `output/pdf/promotion-evidence-architecture.pdf` | Rendered and visually verified |
| Four written answers | `docs/submission/FOUR-ANSWERS.md` | Pass |
| Bugs/rough edges log | `docs/submission/SUPERDOCS-FEEDBACK.md` | Pass |
| Known-issues/conduct control sheet | `docs/submission/CONDUCT-COMPLIANCE.md` | Prepared; manual report and disclosure confirmation pending |

## Honest non-scored environment boundaries

- A real Microsoft Word host must sideload the manifest and run the exact-range save/reopen proof.
- A clean target-cluster install is not proven; the hardened 25-resource Kustomize base is rendered
  and validated instead.
- Production OIDC, managed Kafka/PostgreSQL/Redis/Qdrant/object storage, target-registry policy and
  multi-replica load/failover remain target-environment gates.
- The private repository and three public contribution PRs were created on 24 August 2026; merge and
  reviewer acceptance remain external gates. The required video and media uploads are still pending.
- The pasted development key must be rotated before any public screenshot or handoff.
- Provider feedback is report-ready but has not been sent by automation; the candidate must submit it
  through the official channel and record the reference without using `urgent` for non-blocking issues.
- Buyer outreach, the case-study public post, application submission, and the candidate's human
  demo/live conversation remain outside automation. GitHub repositories and contribution PRs were
  opened by AI-assisted tooling only after Ashutosh's explicit instruction.
