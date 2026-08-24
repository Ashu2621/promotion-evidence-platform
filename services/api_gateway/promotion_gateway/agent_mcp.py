from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

from promotion_gateway.agent_runs import (
    AgentReviewRequest,
    BranchDecisionRequest,
    StartAgentRunRequest,
    decide_agent_branch,
    get_agent_run,
    get_agent_run_history,
    review_agent_run,
    start_agent_run,
)
from promotion_gateway.auth import AuthContext, get_auth_context
from promotion_gateway.config import Settings, get_settings
from promotion_gateway.database import get_session
from promotion_gateway.errors import ApiError

router = APIRouter(tags=["Agent MCP"])


class McpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jsonrpc: str = Field(pattern=r"^2\.0$")
    id: str | int | None = None
    method: str
    params: dict[str, JsonValue] = Field(default_factory=dict)


_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "start_agent_run",
        "description": "Start a durable grounded document run and return its explicit gate.",
        "inputSchema": {
            "type": "object",
            "required": ["packet_id", "rule_pack", "idempotency_key"],
            "properties": {
                "packet_id": {"type": "string"},
                "rule_pack": {"type": "object"},
                "changed_document_ids": {"type": "array", "items": {"type": "string"}},
                "previous_run_id": {"type": ["string", "null"]},
                "idempotency_key": {"type": "string", "minLength": 16, "maxLength": 128},
            },
        },
    },
    {
        "name": "get_agent_run",
        "description": "Inspect stages, decisions, cost, provenance and current gate.",
        "inputSchema": {
            "type": "object",
            "required": ["packet_id", "run_id"],
            "properties": {
                "packet_id": {"type": "string"},
                "run_id": {"type": "string"},
            },
        },
    },
    {
        "name": "decide_agent_branch",
        "description": "Explicitly retry, skip or escalate a failed stage.",
        "inputSchema": {
            "type": "object",
            "required": ["packet_id", "run_id", "decision", "idempotency_key"],
            "properties": {
                "packet_id": {"type": "string"},
                "run_id": {"type": "string"},
                "decision": {"enum": ["retry", "skip", "escalate"]},
                "idempotency_key": {"type": "string", "minLength": 16, "maxLength": 128},
            },
        },
    },
    {
        "name": "review_agent_items",
        "description": "Approve or reject every proposed claim and finding item explicitly.",
        "inputSchema": {
            "type": "object",
            "required": [
                "packet_id",
                "run_id",
                "acknowledged_findings",
                "decisions",
                "finding_decisions",
                "idempotency_key",
            ],
            "properties": {
                "packet_id": {"type": "string"},
                "run_id": {"type": "string"},
                "acknowledged_findings": {"type": "boolean"},
                "decisions": {"type": "array", "items": {"type": "object"}},
                "finding_decisions": {"type": "array", "items": {"type": "object"}},
                "idempotency_key": {"type": "string", "minLength": 16, "maxLength": 128},
            },
        },
    },
    {
        "name": "get_agent_history",
        "description": "Read the causal audit history for a durable run.",
        "inputSchema": {
            "type": "object",
            "required": ["packet_id", "run_id"],
            "properties": {
                "packet_id": {"type": "string"},
                "run_id": {"type": "string"},
            },
        },
    },
)


def _require(context: AuthContext, *scopes: str) -> None:
    if not set(scopes).issubset(context.scopes):
        raise ApiError(
            status_code=403,
            code="INSUFFICIENT_SCOPE",
            message="The authenticated MCP caller lacks the required permission.",
        )


def _arguments(body: McpRequest) -> dict[str, JsonValue]:
    arguments = body.params.get("arguments", {})
    if not isinstance(arguments, dict):
        raise ApiError(
            status_code=400,
            code="INVALID_MCP_ARGUMENTS",
            message="MCP tool arguments must be an object.",
        )
    return arguments


@router.post("/mcp", include_in_schema=True)
async def agent_mcp(
    body: McpRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    context: Annotated[AuthContext, Depends(get_auth_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, object]:
    result: object
    if body.method == "initialize":
        result = {
            "protocolVersion": "2025-03-26",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "promotion-evidence-agent", "version": "0.7.0"},
        }
    elif body.method == "tools/list":
        result = {"tools": list(_TOOLS)}
    elif body.method == "tools/call":
        name = body.params.get("name")
        arguments = _arguments(body)
        packet_id = str(arguments.pop("packet_id", ""))
        run_id = str(arguments.pop("run_id", ""))
        idempotency_key = str(arguments.pop("idempotency_key", ""))
        response: Any
        if name == "start_agent_run":
            _require(context, "packets:write")
            response = await start_agent_run(
                packet_id,
                StartAgentRunRequest.model_validate(arguments),
                session,
                context,
                settings,
                idempotency_key,
            )
        elif name == "get_agent_run":
            _require(context, "packets:read")
            response = await get_agent_run(packet_id, run_id, session, context, settings)
        elif name == "decide_agent_branch":
            _require(context, "reviews:decide")
            response = await decide_agent_branch(
                packet_id,
                run_id,
                BranchDecisionRequest.model_validate(arguments),
                session,
                context,
                settings,
                idempotency_key,
            )
        elif name == "review_agent_items":
            _require(context, "reviews:decide")
            response = await review_agent_run(
                packet_id,
                run_id,
                AgentReviewRequest.model_validate(arguments),
                session,
                context,
                settings,
                idempotency_key,
            )
        elif name == "get_agent_history":
            _require(context, "packets:read")
            response = await get_agent_run_history(packet_id, run_id, session, context)
        else:
            raise ApiError(
                status_code=404,
                code="MCP_TOOL_NOT_FOUND",
                message="The requested agent MCP tool does not exist.",
            )
        result = {
            "content": [{"type": "text", "text": response.model_dump_json()}],
            "structuredContent": response.model_dump(mode="json"),
            "isError": False,
        }
    else:
        raise ApiError(
            status_code=400,
            code="MCP_METHOD_NOT_SUPPORTED",
            message="Only initialize, tools/list and tools/call are supported.",
        )
    return {"jsonrpc": "2.0", "id": body.id, "result": result}
