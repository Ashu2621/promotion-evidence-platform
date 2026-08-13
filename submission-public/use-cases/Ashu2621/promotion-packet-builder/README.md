# Promotion Packet Builder

![Promotion Packet Builder upload and instruction UI](screenshot.png)

![Live SuperDocs proposal at the explicit review gate](screenshot-live-review.png)

Built by **Ashutosh** for the SuperDocs engineering task.

This local web app assembles a self-review or promotion case from a draft/template and supplied
evidence artifacts. It uses the official SuperDocs MCP server for the complete minimum contract:

1. upload the active document and optional reusable template;
2. upload multiple evidence artifacts as attachments;
3. send an async evidence-grounded edit instruction with `ask_every_time`;
4. poll and show proposed changes (including the nested JSON response shape);
5. require one explicit approve/reject decision per change and support mixed batches;
6. poll revised rounds until complete; and
7. export/download strict-fidelity DOCX or PDF.

The SuperDocs key is read only by the FastAPI backend. It is never sent to browser JavaScript, MCP
arguments, URLs or export-download hosts. Cross-session memory/search is explicitly disabled.

## Run

Requires Python 3.12+ and one development SuperDocs API key.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
$env:SUPERDOCS_API_KEY=(Get-Content .env | Select-String '^SUPERDOCS_API_KEY=').Line.Split('=',2)[1]
.\.venv\Scripts\python -m uvicorn app:app --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080`. Use only synthetic, public or personally owned documents.

## Offline tests

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -q
```

The tests use a fake MCP dependency and verify document/attachment/template routing, backend-only safe
edit flags, mixed batch decisions, required rejection feedback and provider export proxying without a
live key.

## SuperDocs surfaces

- MCP Streamable HTTP
- document upload
- attachments / multi-document grounding and search through the active chat
- reusable templates
- async chat and job polling
- Review/HITL approval
- DOCX/PDF export

## Limitations

This public contribution is a bounded local demo, not a multi-tenant hosted service. It keeps only the
opaque provider session/job identifiers in browser memory, so a reload requires reconnecting. The larger
private agent-system submission adds durable PostgreSQL checkpoints, tenant authorization, audit history,
incremental analysis, crash recovery, rich-text/Word clients and verified export reparsing. The app does
not independently validate whether source facts are true; it verifies that the workflow cites and exposes
their supplied sources for human judgment.

## Demo

Add the final video/deployment link here before opening the pull request. The screenshot is generated from
the running app and must contain no credential or private document.

Measured results and their limitations are in [CASE-STUDY.md](CASE-STUDY.md).
