import base64
import json
from collections.abc import Mapping, Sequence
from itertools import count
from pathlib import Path
from types import TracebackType
from urllib.parse import urlparse

import httpx
from pydantic import JsonValue, TypeAdapter, ValidationError

from superdocs_client.errors import SuperDocsError
from superdocs_client.models import (
    ApprovalDecision,
    AsyncEditRequest,
    AsyncJob,
    ExportedDocument,
    ExportFormat,
    JsonObject,
    McpToolResult,
)

_JSON_OBJECT = TypeAdapter(JsonObject)
_TOOL_LIST = TypeAdapter(list[JsonObject])


class SuperDocsMcpClient:
    """Small typed Streamable-HTTP MCP client for the official SuperDocs server.

    The API key is accepted only as a raw value and is injected into the backend
    Authorization header. Tool arguments never contain credentials.
    """

    def __init__(
        self,
        *,
        api_key: str,
        endpoint: str = "https://api.superdocs.app/mcp/",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        clean_key = api_key.strip()
        if not clean_key:
            raise ValueError("SuperDocs API key is required")
        if clean_key.lower().startswith("bearer "):
            raise ValueError("Pass the raw SuperDocs key without the Bearer prefix")
        if not endpoint.lower().startswith("https://") and transport is None:
            raise ValueError("SuperDocs MCP endpoint must use HTTPS")

        self._endpoint = endpoint.rstrip("/") + "/"
        self._request_ids = count(1)
        self._client = httpx.AsyncClient(
            headers={
                "Authorization": f"Bearer {clean_key}",
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
                "User-Agent": "promotion-evidence-platform/0.7.0",
            },
            timeout=httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 10.0)),
            follow_redirects=False,
            transport=transport,
        )
        self._download_client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 10.0)),
            follow_redirects=False,
            transport=transport,
        )

    async def __aenter__(self) -> "SuperDocsMcpClient":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()
        await self._download_client.aclose()

    async def initialize(self) -> JsonObject:
        return await self._rpc(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {
                    "name": "promotion-evidence-platform",
                    "version": "0.7.0",
                },
            },
        )

    async def list_tools(self) -> list[JsonObject]:
        result = await self._rpc("tools/list", {})
        try:
            return _TOOL_LIST.validate_python(result.get("tools", []))
        except ValidationError as exc:
            raise SuperDocsError(
                code="SUPERDOCS_MCP_INVALID_RESPONSE",
                message="SuperDocs MCP returned an invalid tool catalog.",
                retryable=False,
            ) from exc

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, JsonValue] | None = None,
    ) -> McpToolResult:
        if not name or not name.replace("_", "").isalnum():
            raise ValueError("Invalid MCP tool name")
        result = await self._rpc(
            "tools/call",
            {"name": name, "arguments": dict(arguments or {})},
        )
        try:
            parsed = McpToolResult.model_validate(result)
        except ValidationError as exc:
            raise SuperDocsError(
                code="SUPERDOCS_MCP_INVALID_RESPONSE",
                message="SuperDocs MCP returned an invalid tool result.",
                retryable=False,
            ) from exc
        if parsed.is_error:
            raise SuperDocsError(
                code="SUPERDOCS_MCP_TOOL_ERROR",
                message=self._tool_error_message(parsed),
                retryable=False,
            )
        return parsed

    async def call_tool_json(
        self,
        name: str,
        arguments: Mapping[str, JsonValue] | None = None,
    ) -> JsonObject:
        result = await self.call_tool(name, arguments)
        if result.structured_content is not None:
            return result.structured_content
        for item in result.content:
            if item.get("type") != "text":
                continue
            value = item.get("text")
            if not isinstance(value, str):
                continue
            try:
                return _JSON_OBJECT.validate_python(json.loads(value))
            except (json.JSONDecodeError, ValidationError):
                continue
        raise SuperDocsError(
            code="SUPERDOCS_MCP_INVALID_RESPONSE",
            message="SuperDocs MCP tool did not return structured JSON.",
            retryable=False,
        )

    async def health(self) -> JsonObject:
        return await self.call_tool_json("health")

    async def list_sessions(self) -> JsonObject:
        return await self.call_tool_json("list_sessions")

    async def upload_document_bytes(
        self,
        *,
        filename: str,
        content: bytes,
        session_id: str,
    ) -> JsonObject:
        if not content:
            raise ValueError("Document content is required")
        return await self.call_tool_json(
            "upload_document_base64",
            {
                "filename": Path(filename).name,
                "file_base64": base64.b64encode(content).decode("ascii"),
                "session_id": session_id,
                "return_html": False,
            },
        )

    async def upload_attachment_bytes(
        self,
        *,
        filename: str,
        content: bytes,
        session_id: str,
    ) -> JsonObject:
        if not content:
            raise ValueError("Attachment content is required")
        return await self.call_tool_json(
            "upload_attachment_base64",
            {
                "filename": Path(filename).name,
                "file_base64": base64.b64encode(content).decode("ascii"),
                "session_id": session_id,
                "return_html": False,
            },
        )

    async def start_async_edit(self, request: AsyncEditRequest) -> AsyncJob:
        arguments = request.model_dump(mode="json", exclude_none=True)
        # A document uploaded into the session is already the active target. A
        # local sentinel/document id must never be sent as a provider id.
        if request.document_html is None:
            arguments.pop("document_id", None)
        payload = await self.call_tool_json("chat_async", arguments)
        return self._parse_job(payload)

    async def get_job(self, job_id: str) -> AsyncJob:
        payload = await self.call_tool_json("get_job", {"job_id": job_id})
        return self._parse_job(payload)

    async def submit_decisions(
        self,
        *,
        session_id: str,
        job_id: str,
        decisions: Sequence[ApprovalDecision],
    ) -> JsonObject:
        if not decisions:
            raise ValueError("At least one explicit decision is required")
        return await self.call_tool_json(
            "approve_change",
            {
                "session_id": session_id,
                "job_id": job_id,
                "approved": any(decision.approved for decision in decisions),
                "changes": [
                    decision.model_dump(mode="json", exclude_none=True)
                    for decision in decisions
                ],
            },
        )

    async def continue_job(
        self,
        *,
        session_id: str,
        job_id: str,
        should_continue: bool,
        feedback: str | None = None,
    ) -> JsonObject:
        del feedback  # The MCP continue tool intentionally accepts only the branch decision.
        return await self.call_tool_json(
            "continue_chat",
            {"session_id": session_id, "job_id": job_id, "continue": should_continue},
        )

    async def cancel_job(self, job_id: str) -> JsonObject:
        return await self.call_tool_json("cancel_job", {"job_id": job_id})

    async def export_document(
        self,
        *,
        export_format: ExportFormat,
        session_id: str | None = None,
        html: str | None = None,
        filename: str | None = None,
    ) -> ExportedDocument:
        if (session_id is None) == (html is None):
            raise ValueError("Exactly one of session_id or html is required")
        arguments: JsonObject = {"format": export_format.value}
        if session_id is not None:
            arguments["session_id"] = session_id
        if html is not None:
            arguments["html"] = html
        if filename is not None:
            arguments["options"] = {"filename": filename}
        result = await self.call_tool("export_document", arguments)
        metadata = result.structured_content or {}
        download_url = metadata.get("download_url")
        if not isinstance(download_url, str) or urlparse(download_url).scheme != "https":
            raise SuperDocsError(
                code="SUPERDOCS_MCP_INVALID_EXPORT",
                message="SuperDocs MCP did not return a secure export URL.",
                retryable=False,
            )
        try:
            response = await self._download_client.get(download_url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise SuperDocsError(
                code="SUPERDOCS_MCP_EXPORT_DOWNLOAD_FAILED",
                message="The generated SuperDocs export could not be downloaded.",
                retryable=True,
            ) from exc
        response_filename = metadata.get("filename")
        warnings = metadata.get("warnings", [])
        parsed_warnings = (
            tuple(_TOOL_LIST.validate_python(warnings)) if isinstance(warnings, list) else ()
        )
        return ExportedDocument(
            content=response.content,
            content_type=response.headers.get("content-type", "application/octet-stream"),
            filename=(
                Path(response_filename).name
                if isinstance(response_filename, str) and response_filename
                else None
            ),
            warnings=parsed_warnings,
        )

    async def _rpc(self, method: str, params: Mapping[str, JsonValue]) -> JsonObject:
        request_id = next(self._request_ids)
        try:
            response = await self._client.post(
                self._endpoint,
                json={
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": method,
                    "params": dict(params),
                },
            )
        except httpx.TimeoutException as exc:
            raise SuperDocsError(
                code="SUPERDOCS_MCP_TIMEOUT",
                message="SuperDocs MCP request timed out.",
                retryable=True,
            ) from exc
        except httpx.TransportError as exc:
            raise SuperDocsError(
                code="SUPERDOCS_MCP_TRANSPORT_ERROR",
                message="SuperDocs MCP could not be reached.",
                retryable=True,
            ) from exc

        if not response.is_success:
            raise SuperDocsError(
                code=(
                    "SUPERDOCS_MCP_AUTH_ERROR"
                    if response.status_code in {401, 403}
                    else "SUPERDOCS_MCP_REQUEST_FAILED"
                ),
                message=f"SuperDocs MCP request failed with HTTP {response.status_code}.",
                status_code=response.status_code,
                retryable=response.status_code in {408, 425, 429, 502, 503, 504},
            )

        try:
            envelope = _JSON_OBJECT.validate_python(response.json())
        except (json.JSONDecodeError, ValidationError) as exc:
            raise SuperDocsError(
                code="SUPERDOCS_MCP_INVALID_RESPONSE",
                message="SuperDocs MCP returned invalid JSON.",
                status_code=response.status_code,
                retryable=False,
            ) from exc

        error = envelope.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            raise SuperDocsError(
                code="SUPERDOCS_MCP_RPC_ERROR",
                message=(
                    str(message)[:500]
                    if isinstance(message, str) and message.strip()
                    else "SuperDocs MCP returned a JSON-RPC error."
                ),
                status_code=response.status_code,
                retryable=False,
            )
        result = envelope.get("result")
        try:
            return _JSON_OBJECT.validate_python(result)
        except ValidationError as exc:
            raise SuperDocsError(
                code="SUPERDOCS_MCP_INVALID_RESPONSE",
                message="SuperDocs MCP JSON-RPC result is missing or invalid.",
                status_code=response.status_code,
                retryable=False,
            ) from exc

    @staticmethod
    def _tool_error_message(result: McpToolResult) -> str:
        for item in result.content:
            value = item.get("text")
            if isinstance(value, str) and value.strip():
                return value.strip()[:500]
        return "SuperDocs MCP tool reported an error."

    @staticmethod
    def _parse_job(payload: JsonObject) -> AsyncJob:
        try:
            return AsyncJob.model_validate(payload)
        except ValidationError as exc:
            raise SuperDocsError(
                code="SUPERDOCS_MCP_INVALID_JOB",
                message="SuperDocs MCP returned an invalid async job.",
                retryable=False,
            ) from exc
