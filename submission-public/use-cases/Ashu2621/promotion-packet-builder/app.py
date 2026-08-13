import base64
import json
import os
import re
import secrets
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

MCP_URL = os.getenv("SUPERDOCS_MCP_URL", "https://api.superdocs.app/mcp")
ALLOWED_EXTENSIONS = {".docx", ".pdf", ".md", ".markdown", ".txt", ".csv", ".html"}
MAX_FILE_BYTES = 10 * 1024 * 1024
SESSION_PATTERN = re.compile(r"^promotion_[A-Za-z0-9_-]{16,80}$")


class McpClient:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        if not MCP_URL.startswith("https://"):
            raise HTTPException(500, "SUPERDOCS_MCP_URL must use HTTPS")
        key = os.getenv("SUPERDOCS_API_KEY", "").strip()
        if not key:
            raise HTTPException(503, "SUPERDOCS_API_KEY is not configured")
        if key.lower().startswith("bearer "):
            raise HTTPException(500, "Configure the raw key without the Bearer prefix")
        self._client = httpx.AsyncClient(
            headers={
                "Authorization": f"Bearer {key}",
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            },
            timeout=httpx.Timeout(60, connect=10),
            follow_redirects=False,
            transport=transport,
        )
        self._ids = iter(range(1, 1_000_000))

    async def __aenter__(self) -> "McpClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.aclose()

    async def call(self, name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        if not name.replace("_", "").isalnum():
            raise HTTPException(500, "Invalid MCP tool name")
        try:
            response = await self._client.post(
                MCP_URL,
                json={
                    "jsonrpc": "2.0",
                    "id": next(self._ids),
                    "method": "tools/call",
                    "params": {"name": name, "arguments": dict(arguments)},
                },
            )
            response.raise_for_status()
            envelope = response.json()
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            raise HTTPException(503, "SuperDocs MCP request failed; retry safely") from exc
        result = envelope.get("result")
        if not isinstance(result, dict) or result.get("isError") is True:
            raise HTTPException(502, "SuperDocs MCP tool returned an error")
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        for item in result.get("content", []):
            if isinstance(item, dict) and item.get("type") == "text":
                try:
                    parsed = json.loads(str(item.get("text", "")))
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    return parsed
        raise HTTPException(502, "SuperDocs MCP returned no structured result")


async def provider() -> AsyncIterator[McpClient]:
    async with McpClient() as client:
        yield client


async def download_bytes(url: str) -> bytes:
    async with httpx.AsyncClient(follow_redirects=False, timeout=60) as download:
        response = await download.get(url)
        response.raise_for_status()
        return response.content


class EditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(pattern=SESSION_PATTERN.pattern)
    instruction: str = Field(min_length=10, max_length=2_000)
    model_tier: Literal["core", "turbo", "pro", "max"] = "pro"


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    change_id: str = Field(min_length=1, max_length=200)
    approved: bool
    feedback: str | None = Field(default=None, max_length=1_000)

    @model_validator(mode="after")
    def require_feedback(self) -> "Decision":
        if not self.approved and (self.feedback is None or len(self.feedback.strip()) < 3):
            raise ValueError("rejected changes require feedback")
        return self


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(pattern=SESSION_PATTERN.pattern)
    job_id: str = Field(min_length=1, max_length=200)
    changes: list[Decision] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def require_unique_decisions(self) -> "ReviewRequest":
        ids = [item.change_id for item in self.changes]
        if len(ids) != len(set(ids)):
            raise ValueError("each change must be decided exactly once")
        return self


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(pattern=SESSION_PATTERN.pattern)
    format: Literal["docx", "pdf"] = "docx"


async def read_file(file: UploadFile) -> tuple[str, bytes]:
    filename = Path(file.filename or "").name
    if Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, f"Unsupported file type: {filename}")
    content = await file.read(MAX_FILE_BYTES + 1)
    if not content or len(content) > MAX_FILE_BYTES:
        raise HTTPException(413, f"File must be 1-{MAX_FILE_BYTES} bytes: {filename}")
    return filename, content


app = FastAPI(title="Promotion Packet Builder", version="1.0.0")
STATIC = Path(__file__).parent / "static"


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "provider": "backend-only MCP"}


@app.post("/api/upload")
async def upload_corpus(
    primary: Annotated[UploadFile, File()],
    evidence: Annotated[list[UploadFile], File()],
    client: Annotated[McpClient, Depends(provider)],
    save_template: Annotated[bool, Form()] = False,
) -> dict[str, Any]:
    if len(evidence) > 20:
        raise HTTPException(413, "At most 20 evidence attachments are allowed")
    session_id = "promotion_" + secrets.token_urlsafe(18).replace("-", "_")
    primary_name, primary_content = await read_file(primary)
    await client.call(
        "upload_document_base64",
        {
            "filename": primary_name,
            "file_base64": base64.b64encode(primary_content).decode("ascii"),
            "session_id": session_id,
            "return_html": False,
        },
    )
    if save_template:
        await client.call(
            "upload_template_base64",
            {
                "filename": primary_name,
                "file_base64": base64.b64encode(primary_content).decode("ascii"),
            },
        )
    attachments = []
    for file in evidence:
        filename, content = await read_file(file)
        attachments.append(
            await client.call(
                "upload_attachment_base64",
                {
                    "filename": filename,
                    "file_base64": base64.b64encode(content).decode("ascii"),
                    "session_id": session_id,
                    "return_html": False,
                },
            )
        )
    return {
        "session_id": session_id,
        "primary_filename": primary_name,
        "attachment_count": len(attachments),
        "template_saved": save_template,
    }


@app.post("/api/edit")
async def edit(
    request: EditRequest,
    client: Annotated[McpClient, Depends(provider)],
) -> dict[str, Any]:
    instruction = (
        "Use only facts supported by the supplied evidence attachments. Preserve source/citation "
        "references, surface gaps or conflicts instead of inventing facts, and make targeted "
        "edits.\n\n"
        + request.instruction
    )
    return await client.call(
        "chat_async",
        {
            "session_id": request.session_id,
            "message": instruction,
            "approval_mode": "ask_every_time",
            "response_mode": "compact",
            "model_tier": request.model_tier,
            "thinking_depth": "balanced",
            "cross_session_memory": False,
            "cross_session_search": False,
        },
    )


@app.get("/api/jobs/{job_id}")
async def job(job_id: str, client: Annotated[McpClient, Depends(provider)]) -> dict[str, Any]:
    return await client.call("get_job", {"job_id": job_id, "compact": False})


@app.post("/api/review")
async def review(
    request: ReviewRequest,
    client: Annotated[McpClient, Depends(provider)],
) -> dict[str, Any]:
    return await client.call(
        "approve_change",
        {
            "session_id": request.session_id,
            "job_id": request.job_id,
            "approved": any(item.approved for item in request.changes),
            "changes": [item.model_dump(exclude_none=True) for item in request.changes],
        },
    )


@app.post("/api/export")
async def export(
    request: ExportRequest,
    client: Annotated[McpClient, Depends(provider)],
) -> StreamingResponse:
    result = await client.call(
        "export_document",
        {
            "session_id": request.session_id,
            "format": request.format,
            "options": {"filename": "promotion-packet", "fidelity": "strict"},
        },
    )
    url = result.get("download_url")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise HTTPException(502, "SuperDocs returned no secure export URL")
    content = await download_bytes(url)
    media = "application/pdf" if request.format == "pdf" else (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    return StreamingResponse(
        iter([content]),
        media_type=media,
        headers={
            "Content-Disposition": (
                f'attachment; filename="promotion-packet.{request.format}"'
            )
        },
    )


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> Response:
    return Response(status_code=204)
