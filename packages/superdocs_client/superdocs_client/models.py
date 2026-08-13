from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

JsonObject = dict[str, JsonValue]


class ApprovalMode(StrEnum):
    ASK_EVERY_TIME = "ask_every_time"
    APPROVE_ALL = "approve_all"


class ResponseMode(StrEnum):
    COMPACT = "compact"
    FULL = "full"


class ModelTier(StrEnum):
    CORE = "core"
    TURBO = "turbo"
    PRO = "pro"
    MAX = "max"


class ThinkingDepth(StrEnum):
    FAST = "fast"
    BALANCED = "balanced"
    DEEP = "deep"


class ExportFormat(StrEnum):
    DOC = "doc"
    DOCX = "docx"
    PDF = "pdf"


class AsyncEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")
    message: str = Field(min_length=1, max_length=8_000)
    document_id: str | None = None
    document_html: str | None = Field(default=None, max_length=15_000_000)
    approval_mode: ApprovalMode = ApprovalMode.ASK_EVERY_TIME
    response_mode: ResponseMode = ResponseMode.COMPACT
    cross_session_memory: bool = False
    cross_session_search: bool = False
    model_tier: ModelTier = ModelTier.CORE
    thinking_depth: ThinkingDepth = ThinkingDepth.BALANCED

    @model_validator(mode="after")
    def require_document(self) -> "AsyncEditRequest":
        if self.document_id is None and self.document_html is None:
            raise ValueError("document_id or document_html is required")
        return self


class ApprovalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change_id: str = Field(min_length=1, max_length=200)
    approved: bool
    feedback: str | None = Field(default=None, max_length=2_000)


class AsyncJob(BaseModel):
    model_config = ConfigDict(extra="allow")

    job_id: str
    status: str | None = None
    metadata: JsonObject = Field(default_factory=dict)
    pending_changes: list[JsonObject] = Field(default_factory=list)
    result: JsonObject | None = None


class McpToolResult(BaseModel):
    """Normalized result returned by a SuperDocs MCP ``tools/call`` request."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    content: list[JsonObject] = Field(default_factory=list)
    structured_content: JsonObject | None = Field(default=None, alias="structuredContent")
    is_error: bool = Field(default=False, alias="isError")


@dataclass(frozen=True, slots=True)
class ExportedDocument:
    content: bytes
    content_type: str
    filename: str | None
    warnings: tuple[JsonObject, ...]
