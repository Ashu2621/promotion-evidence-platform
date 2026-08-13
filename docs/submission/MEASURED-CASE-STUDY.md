# Measured Case Study - Promotion Packet Builder

Status: measured locally on 14 August 2026; raw outputs are committed beside this document.

## Problem

A synthetic employee promotion case spans multiple artifacts. The system must identify support and gaps,
keep every final claim tied to an exact source, allow mixed human decisions, surgically edit the controlled
document and survive interruption.

## Method declared before result

- Hardware/software environment: record OS, CPU/memory, Python/Node/Docker versions.
- Corpus: committed synthetic fixtures only; list file count/type/bytes and ground-truth expectations.
- Sample: at least 10 offline end-to-end runs plus one bounded live SuperDocs four-call run.
- Warm-up: ten excluded health requests for the API load run; no warm-up for the ten agent runs.
- Timing: record each agent stage plus API acknowledgment and provider time separately.
- Correctness: count grounded final claims, exact citations, missing/contradictory facts surfaced, decisions
  respected and unchanged hashes.
- Recovery: kill the process at the review gate; record resume latency and duplicate logical effects.
- Statistics: median, p95, minimum, maximum and sample standard deviation; never average alone.
- Stopping rule: stop at declared sample size or first correctness failure; investigate before rerun.

## Results

| Measure | Result | Raw source |
|---|---:|---|
| Offline agent runs | 10/10 correct | `docs/submission/raw/verification.json` |
| Final-claim citation coverage | 100% | same |
| Mixed decisions respected | 10/10 | same |
| Agent total latency median / p95 | 16.309 / 22.557 ms | same |
| Agent min / max / sample standard deviation | 14.293 / 22.557 / 2.597 ms | same |
| Unchanged-claim hash preservation | Pass | same |
| Killed-process recovery latency | 18.350 ms | `docs/submission/raw/kill-resume.json` |
| Pending work preserved / duplicate logical effects | 1 / 0 | same |
| Local API load | 500/500 HTTP 200 at concurrency 25 | `docs/submission/raw/api-load.json` |
| API throughput / median / p95 | 162.92 req/s / 118.21 / 389.14 ms | same |
| Live SuperDocs reviewed export | Completed; valid 37,148-byte DOCX | `docs/submission/raw/superdocs-live.json` |

The agent timing is an in-process deterministic orchestration benchmark, not model or provider latency.
The API test targets only local health/readiness endpoints and uses a declared 750 ms p95 threshold. The
live provider run is a single bounded correctness proof, not a statistically meaningful latency sample.

## Limitations

Synthetic evidence does not establish production extraction quality. Deterministic local embeddings avoid
credential cost but do not represent a production semantic model. Provider latency varies and the live sample
is intentionally small. The Word host and clean kind deployment are separate acceptance environments.
Hardware and tool versions are recorded in `docs/submission/raw/environment.json`.
