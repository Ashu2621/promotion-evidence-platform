# Crash-Resume Durability Demo

Built by **Ashutosh** as the S2 SuperDocs crash-resume durability card.

This tiny, dependency-free proof starts a separate workflow process, commits two pending review items to
SQLite, kills that process, creates a new runtime and submits one approval plus one rejection. It then
replays resume once more and proves the durable outbox still contains exactly one logical side effect.

## Run

```powershell
python demo.py
python -m pytest -q
```

Expected invariants are `resumed_status=COMPLETE`, two preserved proposals and
`duplicate_logical_effects=0`.

## SuperDocs surface

The checkpoint represents an async SuperDocs job paused at explicit proposal review. In an integration,
the single durable `SUBMIT_DECISIONS` outbox record maps to `approve_change` with a stable idempotency
key. The demonstration makes no network calls and needs no credential, so the failure behavior is
repeatable offline.

## Limitations

SQLite is used to keep the example self-contained. Multi-instance production code should use PostgreSQL
with the same unique-key and transactional-outbox invariants, then reconcile any timeout where the
provider may have accepted a side effect.
