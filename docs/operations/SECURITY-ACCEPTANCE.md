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
- Bandit with only narrowly documented safe-query suppressions;
- installed third-party Python packages and npm packages: zero known vulnerabilities;
- Kubernetes base renders 24 valid YAML documents;
- web image validates as non-root with a read-only root filesystem and all Linux capabilities dropped;
- isolated PostgreSQL restore reached `0008_phase6`; 9/9 object hashes round-tripped;
- 500 health/readiness requests at concurrency 10: 500 HTTP 200, 0 transport failures, p95 286.84 ms;
- stress observation at concurrency 25: 500 HTTP 200, 0 transport failures, p95 1095.90 ms. This is
  above the provisional 750 ms SLO for a single local process and must be retested against the
  three-replica Kubernetes release before production approval.

## Pending production gates

- rotate the disclosed development SuperDocs key;
- connect real OIDC, domains, registry digests, TLS and managed-service secrets;
- enforce NetworkPolicy with a compatible CNI and restrict egress to actual destination CIDRs;
- run image CVE scan/SBOM/signature policy in the target registry;
- perform real-cluster load/failover and backup/PITR tests;
- approve RPO/RTO, monitoring routes, alert thresholds, privacy retention and incident ownership;
- external penetration test and threat-model sign-off.
