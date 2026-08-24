# Security acceptance

Release: `0.7.0`  
Decision: local release candidate; production deployment approval pending external infrastructure

## Implemented controls

- production OIDC bearer authentication with JWKS key lookup, fixed asymmetric algorithm allow-list,
  issuer, audience, expiry and tenant claim validation;
- pre-provisioned issuer/subject-to-tenant identity mapping and database-authoritative scopes;
- local demo cookie authentication unavailable in production;
- fail-fast production validation for HTTPS/TLS, explicit hosts, service credentials, rate limiting
  and protected metrics;
- distributed Redis throttling for mutating requests by client IP and credential fingerprint;
- strict request IDs, origin/host checks, CSP/HSTS and browser security headers;
- PII-safe JSON access logs and bounded Prometheus labels;
- non-root/read-only containers, dropped capabilities, seccomp, restricted Pod Security admission,
  resource bounds, probes, disruption budgets, autoscaling and default-deny network policies;
- backend-only SuperDocs key, private object storage and exact-source export verification inherited
  from earlier phases;
- pinned CI actions, static analysis, Python/Node audits, secret-pattern scan and container scanning;
- checksum-protected backup and isolated database/object restore drill.

## Verified locally

- strict Ruff and mypy checks;
- Bandit with no reported findings;
- installed third-party Python packages and npm packages: zero known vulnerabilities;
- Kubernetes base renders 25 valid YAML documents;
- API, worker and web images validate as non-root/read-only compatible; the final locally scanned
  images have zero fixable high or critical Docker Scout findings;
- a fresh isolated PostgreSQL restore reached `0013_kafka`; all 11 object hashes round-tripped;
- 500 health/readiness requests at concurrency 10: 500 HTTP 200, 0 transport failures, p95 286.84 ms;
- authenticated packet-list read: 500/500 HTTP 200 at concurrency 25, 0 transport failures,
  104.75 requests/second and p95 472.36 ms;
- abrupt local burst: 1,000/1,000 HTTP 200 at concurrency 100 with 0 transport failures, but the
  single-host p95 exceeded 750 ms. Correct overload behavior is proven locally; production latency
  and autoscaling are not.

## Pending production gates

- rotate the disclosed development SuperDocs key;
- connect real OIDC, domains, registry digests, TLS and managed-service secrets;
- enforce NetworkPolicy with a compatible CNI and restrict egress to actual destination CIDRs;
- run image CVE scan/SBOM/signature policy in the target registry;
- perform real-cluster load/failover and backup/PITR tests;
- scale Kafka consumers from consumer lag/oldest-job external metrics, then verify partition-aware
  scaling and dead-letter alerting;
- approve RPO/RTO, monitoring routes, alert thresholds, privacy retention and incident ownership;
- external penetration test and threat-model sign-off.
