"""Typed, backend-only SuperDocs REST client."""

from superdocs_client.client import SuperDocsClient
from superdocs_client.errors import SuperDocsError
from superdocs_client.mcp import SuperDocsMcpClient
from superdocs_client.models import (
    ApprovalDecision,
    AsyncEditRequest,
    AsyncJob,
    ExportedDocument,
    ExportFormat,
    McpToolResult,
    ModelTier,
    ThinkingDepth,
)

__all__ = [
    "ApprovalDecision",
    "AsyncEditRequest",
    "AsyncJob",
    "ExportFormat",
    "ExportedDocument",
    "McpToolResult",
    "ModelTier",
    "SuperDocsClient",
    "SuperDocsError",
    "SuperDocsMcpClient",
    "ThinkingDepth",
]
