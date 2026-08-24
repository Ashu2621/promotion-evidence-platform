from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from agent_orchestrator.graph import CompiledWorkflow, build_graph
from agent_orchestrator.models import DocumentInput, RulePack
from agent_orchestrator.state import AgentState, CommittedClaim


class AgentWorkflow:
    def __init__(self, checkpointer: BaseCheckpointSaver[str] | None = None) -> None:
        self._graph: CompiledWorkflow = build_graph(checkpointer or InMemorySaver())

    @staticmethod
    def _config(run_id: str) -> dict[str, object]:
        return {"configurable": {"thread_id": run_id}}

    def start(
        self,
        *,
        run_id: str,
        documents: list[DocumentInput],
        rule_pack: RulePack,
        failure_budget: Mapping[str, int] | None = None,
        changed_document_ids: list[str] | None = None,
        preserved_claims: list[CommittedClaim] | None = None,
        superseded_claims: list[CommittedClaim] | None = None,
    ) -> dict[str, Any]:
        state: AgentState = {
            "run_id": run_id,
            "documents": [document.model_dump(mode="json") for document in documents],
            "rule_pack": rule_pack.model_dump(mode="json"),
            "inventory": [],
            "evidence": [],
            "findings": [],
            "finding_decisions": [],
            "committed_findings": [],
            "proposals": [],
            "decisions": [],
            "committed_claims": [],
            "preserved_claims": list(preserved_claims or []),
            "superseded_claims": list(superseded_claims or []),
            "changed_document_ids": list(changed_document_ids or [d.id for d in documents]),
            "execution_plan": [],
            "planning_reason": "",
            "stage_trace": [],
            "stage_timings_ms": {},
            "stage_attempts": {},
            "failure_budget": dict(failure_budget or {}),
            "failed_stage": "",
            "failure_message": "",
            "branch_decision": "",
            "status": "RUNNING",
            "zero_findings": False,
            "estimated_cost_usd": 0.0,
            "result_hash": "",
            "unchanged_claim_hashes": {},
            "change_manifest": {},
        }
        return self._graph.invoke(state, self._config(run_id))

    def resume(self, *, run_id: str, decision: object) -> dict[str, Any]:
        command: Command[Any] = Command(resume=decision)
        return self._graph.invoke(command, self._config(run_id))

    def state(self, run_id: str) -> dict[str, Any]:
        snapshot = self._graph.get_state(self._config(run_id))
        values = getattr(snapshot, "values", {})
        return cast(dict[str, Any], values)

    def history(self, run_id: str) -> list[object]:
        history = self._graph.get_state_history(self._config(run_id))
        return list(cast(Iterator[object], history))


@contextmanager
def sqlite_workflow(path: Path) -> Iterator[AgentWorkflow]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with SqliteSaver.from_conn_string(str(path)) as saver:
        saver.setup()
        yield AgentWorkflow(saver)


@contextmanager
def postgres_workflow(connection_string: str) -> Iterator[AgentWorkflow]:
    with PostgresSaver.from_conn_string(connection_string) as saver:
        yield AgentWorkflow(saver)
