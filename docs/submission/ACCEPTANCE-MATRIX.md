# Submission Acceptance Matrix

Release: `0.7.0`  
Basis: `SuperDocs-Task-Engineer.pdf`, selected open-list cards and the product requirements.

## Mandatory Task 1 - Agentic document system

| Acceptance behavior | Implementation | Executable proof | Status |
|---|---|---|---|
| Visible stages and branch-changing retry/skip/escalate | LangGraph stages and interrupt gate | `tests/test_agent_orchestrator.py` | Pass |
| Kill process and resume without lost work | SQLite/PostgreSQL checkpointers | `tests/test_agent_kill_resume.py`, `scripts/kill_resume_demo.py` | Pass |
| Mixed item-level human gate | Explicit proposal decision set and commit filter | `tests/test_agent_orchestrator.py` | Pass |
| Full machine drive including gate | FastAPI start/get/branch/review/history operations | `tests/integration/test_agent_machine_workflow.py` | Pass |
| Never bluff / honest zero findings | Evidence-only drafts, blocking conflicts, zero-findings state | `tests/test_agent_orchestrator.py` | Pass |
| Fresh-clone documented setup | Bootstrap and one verification script | `README.md`, `scripts/verify.ps1` | Pass |
| Offline tests for core behaviors | Deterministic graph, fixtures, fake provider transports | Python/TypeScript test suites | Pass |
| Document prompt injection stays data | Injection scanner blocks source from command path | `tests/test_agent_orchestrator.py` | Pass |
| Concurrent runs remain isolated | Per-run thread IDs/checkpoints | `tests/test_agent_orchestrator.py` | Pass |
| Stage time and estimated cost report | Trace, timings and cost fields/API | Agent tests and machine integration | Pass |

## Mandatory Task 2 - Promotion packet builder

| Required behavior | Implementation | Proof | Status |
|---|---|---|---|
| Multi-document evidence | Immutable artifact versions and source-aware chunks | Phase 2 integration | Pass |
| Search | Tenant-safe Qdrant with canonical PostgreSQL reauthorization | Phase 3 integration | Pass |
| Template/document | Controlled evidence-backed HTML snapshot | Phase 4 integration | Pass |
| Four-call SuperDocs minimum | MCP upload, async chat, explicit approve and provider export | MCP contract tests and live synthetic proof | Pass |
| Every claim links to artifact/source | Claim/citation database gates plus export reparse | Phase 3-5 integrations | Pass |
| Revised proposals after rejection | Repeated approval rounds and polling | SuperDocs workflow/client tests | Pass |
| Key backend-only | Ignored env, no client provider import/header | secret scanner and unit tests | Pass |

## Selected voluntary cards

| Card | Band | Evidence | Status |
|---|---:|---|---|
| Case study from your own build, with numbers | S1 | Case study plus five committed raw measurement JSON files | Pass; human publication remains |
| Crash-resume durability demo | S2 | Private proof plus standalone public extension | Pass |
| Asynchronous job and review state machine as a library | S3 | Private package plus standalone public extension | Pass |

## Required Task 3/4 artifacts

| Artifact | Location | Status |
|---|---|---|
| About ten buyer-specific use cases | `docs/submission/TASK-3-BUYER-USE-CASES.md` | Draft ready for candidate review |
| One-page measured write-up | `docs/submission/ONE-PAGE-WRITE-UP.md` | Draft ready for candidate voice |
| One-page architecture diagram | Markdown source plus `output/pdf/promotion-evidence-architecture.pdf` | Rendered and visually verified |
| Four written answers | `docs/submission/FOUR-ANSWERS.md` | Draft ready for candidate voice |
| Bugs/rough edges log | `docs/submission/SUPERDOCS-FEEDBACK.md` | Evidence-backed draft |
| Three-to-five minute demo | `docs/submission/DEMO-SCRIPT.md` | Script ready; human recording required |
| Public build folder/PR | `submission-public/` | Three independently tested folders ready; human PR remains |
| Private Task 1 repository/invite | This repo must be renamed/pushed privately | Human GitHub action required |

## Honest remaining external gates

- A real Microsoft Word host must sideload the manifest and run the exact-range save/reopen proof.
- A clean kind/Helm cluster install is not proven; the hardened 24-resource Kustomize base is rendered
  and validated instead.
- The human must record/upload the demo, revise prose into their own voice, create repositories/PRs,
  invite `o-kadam`, and submit through the form. No automated outreach or submission is performed.
- The pasted development key must be rotated before any public screenshot or handoff.
