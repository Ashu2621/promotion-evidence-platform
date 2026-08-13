# ADR-001: Phase 0 foundation

Status: Accepted  
Date: 13 August 2026

## Decision

Use one private monorepo with FastAPI services, React/TypeScript clients, PostgreSQL canonical state, Kafka events, Redis/Celery task execution, Qdrant semantic retrieval, MinIO/S3 bytes, and a backend-only SuperDocs adapter.

For the first vertical slice, the gateway, SuperDocs client and reusable review FSM are implemented before service/database expansion. Offline tests are the default; a live SuperDocs connectivity test is opt-in and synthetic.

## Consequences

- Provider credentials cannot enter web or Word bundles.
- Long work is acknowledged after durable command storage and executed asynchronously.
- Redis and Qdrant can be discarded and rebuilt without canonical loss.
- Service-owned schemas and event contracts are required before distributed business logic.

