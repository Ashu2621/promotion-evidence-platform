# Promotion Evidence Platform - One-Page Write-Up

## Result

I built an evidence-grounded promotion packet workflow for employees and managers. It turns mixed
synthetic artifacts into source-located evidence, identifies missing or contradictory support, drafts
only grounded claims, requires item-by-item human decisions, applies reviewed changes through
SuperDocs and verifies the final DOCX/PDF by reparsing it. The same canonical packet is usable through
the React workspace, machine API and Microsoft Word task pane.

The strongest result is not fluent prose; it is refusal. An unsupported source produces a gap, a
contradiction blocks a definitive claim, a source that tells the agent what to do is recorded as
untrusted data, and a stale Word range causes no write.

## Measured proof

Ten declared offline end-to-end runs completed correctly: every final claim was cited, all ten mixed
approve/reject batches were respected, and unchanged-claim hashes were preserved. Total in-process agent
latency was 16.309 ms median and 22.557 ms p95 (14.293 ms minimum, 22.557 ms maximum, 2.597 ms sample
standard deviation). The process-kill proof restored one pending proposal in 18.350 ms with zero duplicate
logical effects. A separate local health/readiness load sent 500 requests at concurrency 25: 500 returned
HTTP 200, throughput was 157.40 requests/s and p95 was 360.90 ms against a declared 750 ms limit.

The offline suite also exercises same-document concurrency, prompt injection, honest zero findings,
idempotent replay, tenant boundaries, provider contracts and exact-range Word planning. Runs expose
per-stage latency, estimated cost, commit hashes and unchanged claim hashes. Exact raw measurements are
committed in `docs/submission/raw/`.

The real SuperDocs development contract was proven with one synthetic primary document and two evidence
attachments across upload -> async edit -> explicit approval -> completed -> export. The exported DOCX was
37,148 bytes, had valid OPC/Word structure and still contained the promotion evidence after reparsing. A
separate earlier synthetic integration exercise also proved mixed approval/rejection and a revised review
round. The application uses the same MCP tools, not a parallel local imitation.

## Architecture and trade-offs

PostgreSQL is canonical because decisions, checkpoints and idempotency must survive loss of processes,
Redis or derived indexes. LangGraph supplies visible orchestration and interrupt/checkpoint semantics.
Kafka handles lifecycle delivery, Celery/Redis executes recoverable work, Qdrant is a rebuildable semantic
projection, and MinIO/S3 stores immutable source/export bytes. SuperDocs remains the document-aware
edit/review/export provider. This is more operational machinery than a small demo needs, but it makes
the failure model explicit and provides independently testable boundaries.

The web editor deliberately supports an allowlisted structure rather than arbitrary HTML. It preserves
stable chunk IDs and citation order and reports touched chunks; unsupported attributes fail closed.
The Word add-in maps unique paragraph text to content controls and writes approved targets range by
range. That protects unrelated styles/content but excludes complex Word structures until a richer mapping
and host test suite exists.

## Limitations

The committed verification is local Docker Compose, not a managed production deployment. Kubernetes
manifests render and satisfy static security gates but have not completed a clean kind installation in this
workspace. Word pure logic and production build are tested, but the final sideload/save/reopen comparison
requires a real Word host. Local embeddings are deterministic and credential-free, not production-grade.
The SuperDocs development proof is intentionally bounded and dated separately, so offline tests are the
default and the current hardened review logic is not misrepresented as a newer live-provider run.
