# Extra Work - Evidence Replay / Proof Mode

## Submission-form declaration

I built a locally verified, production-candidate Evidence Replay mode on top of the document workflow.
A reviewer can trace every generated claim to its exact source artefact and chunk, inspect the
proposed before/after change, replay hash-chained approval events, and verify that unaffected claims
remain SHA-256-identical after incremental evidence is added. The console also shows the existing
export reparse result that confirms claims, citation markers and source quotes survived DOCX/PDF
generation.

This is not a SuperDocs clone. It is an audit and reliability surface for controlled document AI.
It reuses durable checkpoints, citations, decisions, unchanged-claim hashes and export manifests;
proof reads do not trigger a new model or paid provider operation.

## Honest scope

- Backend: tenant-authorized, paginated proof and verification APIs.
- Integrity: append-only, per-run SHA-256 event chains with migration-time backfill.
- Frontend: claim selection, exact evidence, before/after diff, explicit review decisions, incremental
  comparison, animated event replay, verification checks and responsive states.
- Validation: automated backend/frontend tests plus local desktop and mobile browser checks.
- Deployment: not deployed and not claimed as deployed; runs locally against the documented API.
