# Phase 4 Implementation Status

Status: controlled document review and verified exports running and verified  
Date: 13 August 2026  
Branch: `codex/phase0-bootstrap`

## Outcome

Approved citation-backed claims can now become an immutable controlled document version. Every
claim becomes an exact document proposal with a citation marker. A reviewer must approve every
proposal before the current document can be exported. DOCX and PDF files are reparsed after
generation; every claim, marker and source quote must resolve before the export is stored and made
downloadable.

## Delivered

- Alembic revision `0006_phase4` for document versions, claim snapshots, proposals, decisions,
  exports and verification manifests;
- approved-claim-only document generation with immutable hashes and source packet versions;
- local deterministic mode that needs no external credential;
- backend-only SuperDocs readiness indicator using the existing safe provider adapter;
- reviewer-only, versioned, idempotent proposal decisions;
- append-only document decisions and hash-chained audit facts;
- database gates preventing unapproved documents or proposals from being exported;
- export selection restricted to the packet's current document version;
- private MinIO storage and tenant-authorized, integrity-checked downloads;
- DOCX/PDF generation using the `standard_business_brief` document design;
- reparsing verification of claim text, `[C#]` citation markers and exact source quotes;
- React document workspace for generation, proposal decisions, verified exports and downloads;
- API version `0.4.0`.

## API additions

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/v1/packets/{packet_id}/documents` | Current and historical document state |
| POST | `/api/v1/packets/{packet_id}/documents/generate` | Snapshot approved claims into a draft |
| POST | `/api/v1/packets/{packet_id}/document-proposals/{proposal_id}/decisions` | Reviewer approve/reject |
| POST | `/api/v1/packets/{packet_id}/exports` | Generate and verify DOCX or PDF |
| GET | `/api/v1/packets/{packet_id}/exports/{export_id}/download` | Authorized verified download |

## Live runtime proof

Packet `pkt_-NP4oOJKe4qmd2dmyfhWYA` completed this browser flow:

```text
DOCUMENT_REVIEW -> controlled draft -> proposal approval
                -> verified DOCX + verified PDF -> COMPLETE
```

Both files were downloaded through the authorized API, reparsed, rendered to page images and
visually inspected. Both were one clean page with no clipping, overlap or missing citation marker.

## Verification evidence

- Ruff: clean;
- Mypy strict mode: clean across 54 source files;
- Pytest: 30 passed, including Phase 4 infrastructure integration;
- one external SuperDocs live test intentionally skipped because no key is configured;
- frontend lint, TypeScript, Vitest and all production builds: passed;
- DOCX and PDF content reparsing: passed;
- DOCX visual render through Microsoft Word: passed;
- PDF visual render through Poppler: passed;
- live browser flow: passed;
- API health: HTTP 200, version `0.4.0`.

## Credential boundary

Local Phase 4 requires no new API credential. `SUPERDOCS_API_KEY` remains the only planned
development credential. When present, it is read only by the backend and the existing client
forces `ask_every_time`, compact responses, no cross-session memory and no cross-session search.
The live provider contract test stays opt-in.

## Pending follow-up

- activate and verify real SuperDocs asynchronous proposals after the development key is supplied;
- persist external job/session reconciliation in the document version rows;
- add production deployment and observability acceptance work.
