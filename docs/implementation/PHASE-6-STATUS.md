# Phase 6: Production readiness and security acceptance

Status: implementation complete; production deployment pending external inputs  
Date: 14 August 2026  
API version: `0.7.0`

## Outcome

Phase 6 turns the Phase 5 local vertical slice into a production release candidate. The code now has
a real production identity path, strict TLS/secret boundaries, distributed mutation protection,
structured observability, secure containers, hardened Kubernetes manifests, automated security
gates and a tested database/object disaster-recovery workflow.

This phase does not claim that a cloud production system is already deployed. A public domain, OIDC
tenant/client, managed services, registry digests, TLS certificate, secret manager and monitoring
destination are intentionally external and remain required before go-live.

## Delivered

- Alembic revision `0008_phase6` for unique pre-provisioned OIDC issuer/subject mappings, with the
  current schema advanced through `0013_kafka` for durable Kafka dead-letter handling;
- fixed-algorithm OIDC/JWT validation plus database-authoritative tenant, user and scope lookup;
- browser Authorization Code + PKCE support with runtime-injected public OIDC configuration;
- fail-fast production settings and TLS verification requirements;
- Redis-backed IP and credential mutation throttling;
- Prometheus request/error/latency/in-progress metrics and PII-safe JSON logs;
- API, worker and unprivileged Nginx web images with non-root runtime;
- 25-resource Kubernetes base: restricted namespace, service accounts, deployments, services,
  migration job, ingress/TLS, HPA, PDB, probes, resources and allow-list network policies;
- pinned GitHub CI quality/integration/image jobs, dependency updates and image scan;
- secret-pattern scanning, Bandit, pip-audit and npm audit gates;
- portable PostgreSQL/object backup, checksums and isolated restore drill;
- production, disaster-recovery and security-acceptance runbooks.

## Acceptance evidence

Local database migrated through `0013_kafka`. The final DR drill restored backup `20260814T055347Z` into
a generated isolated database and round-tripped all 11 private objects with SHA-256 equality. A bounded
500-request health/readiness run at concurrency 10 returned 500 HTTP 200 responses with 0 transport
errors, 76.69 requests/second and p95 286.84 ms. Concurrency 25 also returned 500/500 but p95 rose to
1095.90 ms. A later authenticated packet-list run returned 500/500 at concurrency 25 with p95
472.36 ms; an abrupt 1,000-request/concurrency-100 burst returned every response successfully but
exceeded the provisional latency target. Real multi-replica cluster autoscaling remains a production gate.

The API, web and worker images were also executed as non-root with read-only filesystems, all Linux
capabilities dropped and `no-new-privileges`. Browser smoke testing of the hardened web image rendered
the workflow and editor with no console warnings or errors. The configured SuperDocs development API
key passed the opt-in live contract test against the user's Pro account.

## Credential boundary

Only development SuperDocs access is used locally. No real credential is stored in source, frontend
bundles, manifests, runbooks or CI. `secret.template.yaml` contains placeholders only. Because the
development SuperDocs key was pasted into chat during the project, rotate it before shared or
production use. The active key is intentionally stored only in the git-ignored local `.env` file.
