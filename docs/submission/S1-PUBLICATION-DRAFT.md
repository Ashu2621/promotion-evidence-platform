# What It Took to Make a Promotion Packet Agent Refuse Unsupported Claims

**By Ashutosh — SuperDocs engineering-task case study**

Promotion packets look like a writing problem, but the difficult part is evidence control. A polished
sentence is a failure if nobody can show where its facts came from, if a new review silently invalidates
an old claim, or if a process restart loses the human decision that made the edit acceptable.

I built a local Promotion Evidence Platform around one invariant: no factual claim is committed without
an exact source and an explicit human decision. It ingests mixed synthetic PDF, DOCX, Markdown, text and
KPI CSV artifacts; preserves canonical page/block/row/line locations; surfaces gaps and conflicts; plans
only the stages justified by the corpus; pauses for retry/skip/escalate when a stage fails; and pauses
again for item-level claim and finding decisions. SuperDocs handles the document-aware
upload/search/edit/review/export path. PostgreSQL remains the canonical authority for the private system.

## What I measured

I declared the method and stopping rule before collecting results. Ten deterministic offline runs were
executed with committed synthetic fixtures. A separate process-kill trial terminated the worker after a
review decision. A local API check sent 500 health/readiness requests at concurrency 25. One bounded live
SuperDocs workflow exercised a primary document, two evidence attachments, async edit, explicit approval,
terminal polling and export.

- **10/10 offline runs** produced the expected grounded result and respected mixed decisions.
- **100% final-claim citation coverage** was observed in those declared runs.
- Agent latency was **16.309 ms median** and **22.557 ms p95** in the deterministic in-process benchmark.
- The killed-process proof resumed in **18.350 ms** with **zero duplicate logical effects**.
- The API check returned **500/500 HTTP 200**, with **157.40 requests/second** and **360.90 ms p95**.
- The live SuperDocs proof produced a structurally valid **37,148-byte DOCX** containing the expected
  synthetic promotion evidence after reparsing.

Raw JSON, environment details, variance and the declared measurement method are committed with the
project. The agent timing is not model latency, the API check is not a production capacity claim, and one
live provider run is a correctness proof rather than a latency sample.

## Constraints and cost

All evidence was synthetic. No employee or employer material was used. Cross-session memory and search
were disabled, every external intent was idempotent, and review used `ask_every_time`. Offline work had
zero marginal provider cost. The live development account exposed no billed amount, so the observed
charge was zero; that is not a production-cost estimate.

## What did not fit cleanly

The provider's long-running job state can be quiet, and a mixed decision can produce another review round.
The integration therefore treats a successful HTTP response as insufficient: it polls the owned job,
reviews every current round, and exports only when the reviewed job is terminal. Signed export URLs also
need a fresh unauthenticated client, host restrictions, redirect blocking and a response-size ceiling.

The local deterministic embedding is a reproducible demo choice, not production semantic quality. Word
save/reopen fidelity still needs a real Word host. Kubernetes manifests render, but a managed deployment,
production identity provider and production-sized load test remain separate acceptance environments.

## What I would change next

I would run at least 30 provider trials across declared small, medium and large DOCX/PDF strata; record
operation counts and end-to-end p50/p95/p99; and inject failure after every provider mutation. I would
also label a permitted real-world corpus and measure extraction and citation precision/recall. Those tests
would turn the present correctness and recovery proof into capacity and document-quality evidence.

This project was AI-assisted. I directed the scope, evaluated the behavior, reviewed the sources and remain
responsible for the code, claims, security decisions and publication.
