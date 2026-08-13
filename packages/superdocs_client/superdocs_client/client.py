import base64
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import TracebackType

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
)

_JSON_OBJECT = TypeAdapter(JsonObject)
_JSON_ARRAY = TypeAdapter(list[JsonObject])


class SuperDocsClient:
    """Server-side SuperDocs adapter with typed errors and bounded timeouts."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.superdocs.app",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        clean_key = api_key.strip()
        if not clean_key:
            raise ValueError("SuperDocs API key is required")
        if clean_key.lower().startswith("bearer "):
            raise ValueError("Pass the raw SuperDocs key without the Bearer prefix")

        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={
                "Authorization": f"Bearer {clean_key}",
                "Accept": "application/json",
                "User-Agent": "promotion-evidence-platform/0.7.0",
            },
            timeout=httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 10.0)),
            follow_redirects=False,
            transport=transport,
        )

    async def __aenter__(self) -> "SuperDocsClient":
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

    async def list_sessions(self) -> JsonObject:
        response = await self._request("GET", "/v1/sessions")
        return self._json_object(response)

    async def start_async_edit(self, request: AsyncEditRequest) -> AsyncJob:
        response = await self._request(
            "POST",
            "/v1/chat/async",
            json=request.model_dump(mode="json", exclude_none=True),
        )
        return self._parse_job(response)

    async def get_job(self, job_id: str) -> AsyncJob:
        response = await self._request("GET", f"/v1/jobs/{self._path_segment(job_id)}")
        return self._parse_job(response)

    async def submit_decisions(
        self,
        *,
        session_id: str,
        job_id: str,
        decisions: Sequence[ApprovalDecision],
    ) -> JsonObject:
        if not decisions:
            raise ValueError("At least one explicit decision is required")
        top_level_approved = any(decision.approved for decision in decisions)
        payload: JsonObject = {
            "job_id": job_id,
            "approved": top_level_approved,
            "changes": [
                decision.model_dump(mode="json", exclude_none=True) for decision in decisions
            ],
        }
        response = await self._request(
            "POST",
            f"/v1/chat/{self._path_segment(session_id)}/approve",
            json=payload,
        )
        return self._json_object(response)

    async def continue_job(
        self,
        *,
        session_id: str,
        job_id: str,
        should_continue: bool,
        feedback: str | None = None,
    ) -> JsonObject:
        payload: JsonObject = {"job_id": job_id, "continue": should_continue}
        if feedback is not None:
            payload["feedback"] = feedback
        response = await self._request(
            "POST",
            f"/v1/chat/{self._path_segment(session_id)}/continue",
            json=payload,
        )
        return self._json_object(response)

    async def cancel_job(self, job_id: str) -> JsonObject:
        response = await self._request(
            "POST",
            f"/v1/jobs/{self._path_segment(job_id)}/cancel",
        )
        return self._json_object(response)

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
        payload: JsonObject = {"format": export_format.value}
        if session_id is not None:
            payload["session_id"] = session_id
        if html is not None:
            payload["html"] = html
        if filename is not None:
            payload["filename"] = filename

        response = await self._request("POST", "/v1/documents/export", json=payload)
        warnings = self._decode_export_warnings(response.headers.get("x-export-warnings"))
        return ExportedDocument(
            content=response.content,
            content_type=response.headers.get("content-type", "application/octet-stream"),
            filename=self._content_disposition_filename(response.headers.get("content-disposition")),
            warnings=warnings,
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Mapping[str, JsonValue] | None = None,
    ) -> httpx.Response:
        try:
            response = await self._client.request(method, path, json=json)
        except httpx.TimeoutException as exc:
            raise SuperDocsError(
                code="SUPERDOCS_TIMEOUT",
                message="SuperDocs request timed out.",
                retryable=True,
            ) from exc
        except httpx.TransportError as exc:
            raise SuperDocsError(
                code="SUPERDOCS_TRANSPORT_ERROR",
                message="SuperDocs could not be reached.",
                retryable=True,
            ) from exc

        if response.is_success:
            return response

        retry_after = self._parse_retry_after(response.headers.get("retry-after"))
        message = self._safe_error_message(response)
        if response.status_code in {401, 403}:
            code = "SUPERDOCS_AUTH_ERROR"
            retryable = False
        elif response.status_code == 429:
            code = "SUPERDOCS_RATE_LIMITED"
            retryable = True
        elif response.status_code == 404:
            code = "SUPERDOCS_NOT_FOUND"
            retryable = False
        elif response.status_code in {408, 425, 502, 503, 504}:
            code = "SUPERDOCS_TRANSIENT_ERROR"
            retryable = True
        elif response.status_code >= 500:
            code = "SUPERDOCS_PROVIDER_ERROR"
            retryable = True
        else:
            code = "SUPERDOCS_REQUEST_REJECTED"
            retryable = False

        raise SuperDocsError(
            code=code,
            message=message,
            status_code=response.status_code,
            retryable=retryable,
            retry_after_seconds=retry_after,
        )

    @staticmethod
    def _path_segment(value: str) -> str:
        if not value or any(character in value for character in "/?#"):
            raise ValueError("Invalid path identifier")
        return value

    @staticmethod
    def _json_object(response: httpx.Response) -> JsonObject:
        try:
            return _JSON_OBJECT.validate_python(response.json())
        except (json.JSONDecodeError, ValidationError) as exc:
            raise SuperDocsError(
                code="SUPERDOCS_INVALID_RESPONSE",
                message="SuperDocs returned an unexpected response shape.",
                status_code=response.status_code,
                retryable=False,
            ) from exc

    @classmethod
    def _parse_job(cls, response: httpx.Response) -> AsyncJob:
        payload = cls._json_object(response)
        try:
            return AsyncJob.model_validate(payload)
        except ValidationError as exc:
            raise SuperDocsError(
                code="SUPERDOCS_INVALID_JOB",
                message="SuperDocs returned an invalid async-job response.",
                status_code=response.status_code,
                retryable=False,
            ) from exc

    @staticmethod
    def _safe_error_message(response: httpx.Response) -> str:
        try:
            payload = response.json()
            if isinstance(payload, dict):
                for key in ("message", "detail", "error"):
                    value = payload.get(key)
                    if isinstance(value, str) and value.strip():
                        return value.strip()[:500]
        except json.JSONDecodeError:
            pass
        return f"SuperDocs request failed with HTTP {response.status_code}."

    @staticmethod
    def _parse_retry_after(value: str | None) -> float | None:
        if value is None:
            return None
        try:
            seconds = float(value)
        except ValueError:
            return None
        return max(0.0, seconds)

    @staticmethod
    def _decode_export_warnings(value: str | None) -> tuple[JsonObject, ...]:
        if not value:
            return ()
        try:
            decoded = base64.b64decode(value, validate=True)
            parsed = json.loads(decoded.decode("utf-8"))
            if isinstance(parsed, dict):
                return (_JSON_OBJECT.validate_python(parsed),)
            return tuple(_JSON_ARRAY.validate_python(parsed))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError, ValidationError):
            return ({"code": "UNPARSEABLE_EXPORT_WARNING"},)

    @staticmethod
    def _content_disposition_filename(value: str | None) -> str | None:
        if not value:
            return None
        for part in value.split(";"):
            key, separator, raw_value = part.strip().partition("=")
            if separator and key.lower() == "filename":
                return Path(raw_value.strip().strip('"')).name or None
        return None
