# Public Pull Request Descriptions

Opened on 24 August 2026:

- Promotion Packet Builder: <https://github.com/superdocsapp/superdocs-builds/pull/150>
- Crash-resume durability: <https://github.com/superdocsapp/superdocs-builds/pull/151>
- Async review FSM: <https://github.com/superdocsapp/superdocs-builds/pull/152>

Open one PR per project unless the hiring instructions explicitly request a combined PR. Copy only the
named project folder into the exact upstream path.

## Promotion Packet Builder

**Title:** `Ashutosh — Promotion Packet Builder`

**Body:**

> Adds an evidence-grounded promotion packet workflow under
> `use-cases/Ashu2621/promotion-packet-builder`. It demonstrates multi-document upload, active-session
> search, templates, reviewed async edits, exact quoted citations, revised review rounds, and bounded
> DOCX/PDF export through the SuperDocs MCP server. Includes backend-only key handling, 10 offline tests,
> measured results, limitations, and one-command local startup.

## S2 crash-resume durability

**Title:** `Ashutosh — Crash-resume durability demo`

**Body:**

> Adds `use-cases/Ashu2621/crash-resume-durability-demo`, a dependency-light reproducible proof that
> kills a worker after one review decision, resumes from durable state in fresh processes, reconciles
> provider state, finishes a mixed decision, emits a valid DOCX, and records zero duplicate logical
> effects. Includes an automated process-kill test and a compact architecture diagram.

## S3 asynchronous review FSM

**Title:** `Ashutosh — Async review FSM library`

**Body:**

> Adds `extensions/Ashu2621/async-review-fsm`, a reusable declarative state machine with persistence
> hooks, SQLite adapter, durable outbox, provider reconciliation, FastAPI binding, a Mermaid diagram
> generated from the transition table, and 134 exhaustive offline tests.
