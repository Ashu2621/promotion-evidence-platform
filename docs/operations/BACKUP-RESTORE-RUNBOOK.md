# Backup and restore runbook

## Recovery objectives

Provisional targets requiring owner approval: RPO 24 hours, RTO 4 hours. Managed PostgreSQL point-in-
time recovery and object versioning should reduce both; the application-level bundle is the portable
verified fallback.

## Local verified drill

```powershell
.\scripts\backup_local.ps1 -OutputRoot ".data\backups"
.\scripts\restore_drill_local.ps1 -BackupDirectory ".data\backups\YYYYMMDDTHHMMSSZ"
```

The backup uses PostgreSQL custom format, downloads private objects into flat SHA-256-derived names,
records original object-key mappings and hashes every file. A `COMPLETE` marker is written last.
The completion marker is deliberately outside the bundle hash list because it changes from
`INCOMPLETE` to `COMPLETE` only after every immutable payload hash has been recorded.
Restore refuses incomplete bundles or path escapes, restores PostgreSQL into a generated isolated
database, verifies migration `0008_phase6`, uploads objects to a generated temporary bucket, compares
every restored hash, and then cleans up only names matching strict drill prefixes.

## Production adaptation

- Use a PostgreSQL client at least as new as the server and a dedicated backup role.
- Encrypt the bundle with an approved KMS key and copy it to immutable cross-account storage.
- Store the bundle manifest separately; monitor completion and retention.
- Restore to an isolated account/network first. Never overwrite the live database during a drill.
- Stop application writes for a disaster cutover, restore database and objects to the same recovery
  point, run migrations forward, rebuild Qdrant, reconcile the outbox, then open traffic gradually.
- Kafka and Redis are not recovery authorities. Recreate transient state from PostgreSQL.

Record backup ID, start/end, bytes, object count, database migration, hashes, recovery point,
restore duration and operator/automation identity for every drill.
