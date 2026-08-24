# Production operations runbook

Status: release-candidate procedure  
Release: `0.7.0`  
Owner: platform on-call

## Production boundary

The application is packaged for Kubernetes, but this repository does not deploy a live cluster.
PostgreSQL, Redis, Kafka, Qdrant and S3-compatible object storage must be managed services reachable
over TLS. PostgreSQL remains canonical. Kafka transports durable outbox events, Redis/Celery carries
recoverable work, Qdrant is rebuildable, and object storage holds private immutable source/export
objects.

## Required external inputs

- public hostname and TLS certificate;
- container registry path and immutable image digests;
- OIDC issuer, public browser client ID, API audience and JWKS URL;
- pre-provisioned tenants and OIDC subject mappings;
- managed-service endpoints and secret-manager references;
- monitoring namespace/identity and the metrics bearer token;
- backup destination, retention policy, RPO and RTO approval.

Do not commit `infrastructure/kubernetes/secret.template.yaml` after replacing placeholders. Create
`promotion-secrets` with a secret-store CSI/External Secrets integration or an equivalent approved
mechanism. The application refuses to start in `APP_ENV=production` if demo auth, plaintext service
connections, loopback hosts, placeholder credentials, unprotected metrics or disabled rate limiting
are detected.

## Release procedure

1. Rotate the development SuperDocs key that was shared during implementation.
2. Run `scripts/verify.ps1` from a clean checkout.
3. Build API, worker and web images; scan them; generate an SBOM and sign their immutable digests.
4. Replace example hosts and zero digests in the Kubernetes overlay, never in `base` secrets.
5. Run the `promotion-migration` Job once and require migration `0013_kafka`.
6. Roll out worker/consumer/beat, API and web in that order.
7. Require startup/readiness probes, three ready API replicas and two ready web replicas.
8. Exercise OIDC sign-in with an employee and reviewer; verify cross-role scope denial.
9. Create one synthetic packet, process evidence, approve claims and verify a DOCX export.
10. Observe error rate, p95 latency, queue age, outbox backlog and restart count for 30 minutes.

The checked-in HPA starts the API at three replicas and can scale it to 30; workers can scale to 30
and the Kafka consumer to 12, matching the 12 topic partitions. CPU/memory scaling is only a safe
baseline. Before go-live, connect Kafka consumer lag and oldest-job age to the target platform's
external-metrics autoscaler, then prove scale-up and scale-down behavior with representative traffic.

Rollback the application image if acceptance fails. Do not downgrade a schema after production data
has been written without a reviewed forward-fix plan and a verified backup.

## Signals and alerts

The API writes one-line JSON request logs with request ID, route template, status and duration; it
does not log bodies, raw paths, query strings, cookies or Authorization headers. `/internal/metrics`
exports Prometheus counters, duration histograms and in-progress requests and requires a bearer
token when configured.

Recommended paging thresholds, to be calibrated with real traffic:

- API availability below 99.9% for 10 minutes;
- 5xx rate above 2% for 5 minutes;
- p95 above 750 ms for 15 minutes at approved load;
- no ready API replicas, failed migration, or crash-looping worker;
- oldest unpublished outbox event above 5 minutes;
- any Kafka dead-letter row, poison-message quarantine spike, or sustained consumer lag;
- queued processing job above 10 minutes or repeated permanent job failures;
- backup missed or restore drill failed.

## Incident response

1. Declare severity and incident commander; preserve request IDs and timestamps.
2. If credential exposure is suspected, revoke/rotate first, then collect sanitized evidence.
3. Stop new writes at the ingress if integrity is uncertain; keep read-only evidence access where
   safe.
4. Compare PostgreSQL audit/outbox state with Kafka inbox/event projections. PostgreSQL wins.
5. Rebuild Qdrant from canonical chunks rather than treating it as recovery source.
6. Restore objects only after bundle and per-object SHA-256 verification.
7. Record timeline, impact, recovery point/time and preventive actions.

## Routine operations

- Daily: automated PostgreSQL and object backup, checksum verification, alert review.
- Weekly: dependency/container scan, restore sample, outbox/queue age review.
- Monthly: isolated full restore drill and access review.
- Quarterly: key rotation, OIDC role mapping review, disaster-recovery exercise.

Never place tokens in shell history, tickets, screenshots, logs or Markdown. Provision identities
with `scripts/provision_oidc_identity.py`; it accepts issuer/subject metadata but no access token or
client secret.
