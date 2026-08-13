# Architecture Diagram

Rendered one-page submission artifact: `output/pdf/promotion-evidence-architecture.pdf`.

```mermaid
flowchart TB
    Human["Employee / Reviewer"] --> Web["React + identity-preserving TipTap"]
    Word["Microsoft Word task pane"] --> Gateway["FastAPI gateway"]
    Machine["Machine API / MCP client"] --> Gateway
    Web --> Gateway

    Gateway --> PG[("PostgreSQL canonical state + LangGraph checkpoints")]
    Gateway --> Storage[("MinIO / S3 immutable artifacts + verified exports")]
    Gateway --> Qdrant[("Qdrant rebuildable evidence index")]
    Gateway --> SuperDocs["SuperDocs MCP: upload / chat / review / export"]

    Gateway --> Outbox["Transactional outbox"]
    Outbox --> Kafka["Kafka lifecycle events"]
    Kafka --> Inbox["Idempotent consumer inbox"]
    Gateway --> Redis["Redis / Celery queues"]
    Redis --> Workers["Evidence + criteria workers"]
    Workers --> PG
    Workers --> Qdrant
    Workers --> Storage

    PG --> Agent["LangGraph inventory -> extract -> rules -> conflicts -> draft"]
    Agent --> Gate{"Explicit item review"}
    Gate -->|Approve / reject| PG
    PG --> SuperDocs
    SuperDocs --> ProviderGate{"Proposed document changes"}
    ProviderGate -->|Explicit mixed decisions| SuperDocs
    SuperDocs --> Verify["DOCX / PDF reparse + claim / citation verification"]
    Verify --> Storage
```

Trust boundaries: clients never receive the SuperDocs key; uploaded documents are untrusted data;
external effects are idempotent and occur outside database transactions; PostgreSQL remains authority
when Redis, Kafka delivery state or Qdrant projections disagree.
