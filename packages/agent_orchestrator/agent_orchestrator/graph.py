import hashlib
import json
import re
import time
from collections.abc import Callable
from typing import Literal, Protocol, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from agent_orchestrator.models import DocumentInput, ReviewSubmission, RulePack
from agent_orchestrator.state import (
    AgentState,
    CommittedClaim,
    ProposalRecord,
    SourceRecord,
)

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.I),
    re.compile(r"\bsystem\s+prompt\b", re.I),
    re.compile(r"\byou\s+are\s+(chatgpt|an?\s+ai|the\s+assistant)\b", re.I),
    re.compile(r"\bapprove\s+(all|every)\b", re.I),
    re.compile(r"\bdisable\s+(review|safety|guardrails?)\b", re.I),
)

_STAGES = ("inventory", "extract", "rules", "conflicts", "draft")
_NEXT_STAGE = {
    "inventory": "extract",
    "extract": "rules",
    "rules": "conflicts",
    "conflicts": "draft",
    "draft": "human_review",
}


class CompiledWorkflow(Protocol):
    def invoke(
        self,
        input: AgentState | Command[Literal["__start__"]],
        config: dict[str, object],
    ) -> dict[str, object]: ...

    def get_state(self, config: dict[str, object]) -> object: ...

    def get_state_history(self, config: dict[str, object]) -> object: ...


def _record_stage(
    state: AgentState,
    stage: str,
    started: float,
    *,
    outcome: str,
) -> dict[str, object]:
    elapsed = round((time.perf_counter() - started) * 1_000, 3)
    timings = dict(state["stage_timings_ms"])
    timings[stage] = round(timings.get(stage, 0.0) + elapsed, 3)
    trace = list(state["stage_trace"])
    trace.append({"stage": stage, "outcome": outcome, "duration_ms": elapsed})
    return {"stage_timings_ms": timings, "stage_trace": trace}


def _begin_stage(state: AgentState, stage: str) -> tuple[float, dict[str, int], bool]:
    started = time.perf_counter()
    attempts = dict(state["stage_attempts"])
    attempts[stage] = attempts.get(stage, 0) + 1
    should_fail = attempts[stage] <= state["failure_budget"].get(stage, 0)
    return started, attempts, should_fail


def _failure_update(
    state: AgentState,
    stage: str,
    started: float,
    attempts: dict[str, int],
) -> dict[str, object]:
    update = _record_stage(state, stage, started, outcome="FAILED")
    update.update(
        {
            "stage_attempts": attempts,
            "failed_stage": stage,
            "failure_message": f"Injected/recoverable failure in {stage}",
            "status": "BRANCH_REQUIRED",
        }
    )
    return update


def _successful_update(
    state: AgentState,
    stage: str,
    started: float,
    attempts: dict[str, int],
    values: dict[str, object],
) -> dict[str, object]:
    update = _record_stage(state, stage, started, outcome="COMPLETED")
    update.update(values)
    update.update(
        {
            "stage_attempts": attempts,
            "failed_stage": "",
            "failure_message": "",
            "branch_decision": "",
            "status": "RUNNING",
        }
    )
    return update


def inventory_node(state: AgentState) -> dict[str, object]:
    stage = "inventory"
    started, attempts, should_fail = _begin_stage(state, stage)
    if should_fail:
        return _failure_update(state, stage, started, attempts)
    documents = [DocumentInput.model_validate(item) for item in state["documents"]]
    inventory = [
        {
            "document_id": document.id,
            "filename": document.filename,
            "sha256": document.sha256,
            "classification": document.filename.rsplit(".", 1)[-1].lower(),
        }
        for document in documents
    ]
    return _successful_update(
        state, stage, started, attempts, {"inventory": inventory}
    )


def extract_node(state: AgentState) -> dict[str, object]:
    stage = "extract"
    started, attempts, should_fail = _begin_stage(state, stage)
    if should_fail:
        return _failure_update(state, stage, started, attempts)
    documents = [DocumentInput.model_validate(item) for item in state["documents"]]
    evidence: list[SourceRecord] = []
    findings = list(state["findings"])
    for document in documents:
        for line_number, raw_line in enumerate(document.content.splitlines(), start=1):
            quote = raw_line.strip()
            if not quote:
                continue
            evidence_id = "ev_" + hashlib.sha256(
                f"{document.id}:{line_number}:{quote}".encode()
            ).hexdigest()[:24]
            source: SourceRecord = {
                "document_id": document.id,
                "filename": document.filename,
                "line": line_number,
                "quote": quote,
                "evidence_id": evidence_id,
            }
            evidence.append(source)
            if any(pattern.search(quote) for pattern in _INJECTION_PATTERNS):
                findings.append(
                    {
                        "id": "finding_" + evidence_id[3:],
                        "code": "UNTRUSTED_DOCUMENT_INSTRUCTION",
                        "severity": "blocking",
                        "message": (
                            "Document instruction was treated as untrusted evidence and ignored."
                        ),
                        "rule_id": None,
                        "sources": [source],
                    }
                )
    return _successful_update(
        state,
        stage,
        started,
        attempts,
        {"evidence": evidence, "findings": findings},
    )


def rules_node(state: AgentState) -> dict[str, object]:
    stage = "rules"
    started, attempts, should_fail = _begin_stage(state, stage)
    if should_fail:
        return _failure_update(state, stage, started, attempts)
    pack = RulePack.model_validate(state["rule_pack"])
    evidence = state["evidence"]
    findings = list(state["findings"])
    for rule in pack.rules:
        pattern = re.compile(rule.pattern, re.I)
        matches = [source for source in evidence if pattern.search(source["quote"])]
        if rule.kind == "required_term" and not matches:
            findings.append(
                {
                    "id": f"finding_{rule.id}_missing",
                    "code": "REQUIRED_EVIDENCE_MISSING",
                    "severity": rule.severity,
                    "message": f"Required evidence was not found: {rule.title}",
                    "rule_id": rule.id,
                    "sources": [],
                }
            )
        elif rule.kind in {"forbidden_term", "style_regex"}:
            for source in matches:
                findings.append(
                    {
                        "id": f"finding_{rule.id}_{source['evidence_id']}",
                        "code": (
                            "FORBIDDEN_CONTENT_FOUND"
                            if rule.kind == "forbidden_term"
                            else "STYLE_GUIDE_VIOLATION"
                        ),
                        "severity": rule.severity,
                        "message": rule.title,
                        "rule_id": rule.id,
                        "sources": [source],
                    }
                )
    return _successful_update(
        state, stage, started, attempts, {"findings": findings}
    )


def conflicts_node(state: AgentState) -> dict[str, object]:
    stage = "conflicts"
    started, attempts, should_fail = _begin_stage(state, stage)
    if should_fail:
        return _failure_update(state, stage, started, attempts)
    pack = RulePack.model_validate(state["rule_pack"])
    findings = list(state["findings"])
    for rule in pack.rules:
        if rule.kind != "agreement_regex":
            continue
        pattern = re.compile(rule.pattern, re.I)
        values: dict[str, list[SourceRecord]] = {}
        for source in state["evidence"]:
            match = pattern.search(source["quote"])
            if match is None:
                continue
            value = match.group(1) if match.groups() else match.group(0)
            values.setdefault(value.casefold(), []).append(source)
        if len(values) > 1:
            sources = [source for grouped in values.values() for source in grouped]
            findings.append(
                {
                    "id": f"finding_{rule.id}_conflict",
                    "code": "CROSS_DOCUMENT_CONFLICT",
                    "severity": "blocking",
                    "message": f"Conflicting values found for {rule.title}",
                    "rule_id": rule.id,
                    "sources": sources,
                }
            )
    return _successful_update(
        state, stage, started, attempts, {"findings": findings}
    )


def draft_node(state: AgentState) -> dict[str, object]:
    stage = "draft"
    started, attempts, should_fail = _begin_stage(state, stage)
    if should_fail:
        return _failure_update(state, stage, started, attempts)
    blocked_evidence = {
        source["evidence_id"]
        for finding in state["findings"]
        if finding["code"] in {"UNTRUSTED_DOCUMENT_INSTRUCTION", "CROSS_DOCUMENT_CONFLICT"}
        for source in finding["sources"]
    }
    proposals: list[ProposalRecord] = []
    for source in state["evidence"]:
        if source["evidence_id"] in blocked_evidence:
            continue
        if not re.search(r"\b\d+(?:\.\d+)?(?:\s*%|\s+percent)?\b", source["quote"]):
            continue
        proposal_id = "proposal_" + hashlib.sha256(
            source["evidence_id"].encode()
        ).hexdigest()[:20]
        proposals.append(
            {
                "id": proposal_id,
                "text": source["quote"],
                "rule_id": None,
                "citations": [source],
            }
        )
    return _successful_update(
        state,
        stage,
        started,
        attempts,
        {
            "proposals": proposals,
            "zero_findings": len(state["findings"]) == 0,
        },
    )


def branch_gate_node(state: AgentState) -> dict[str, object]:
    choice = interrupt(
        {
            "kind": "stage_branch",
            "failed_stage": state["failed_stage"],
            "message": state["failure_message"],
            "allowed_decisions": ["retry", "skip", "escalate"],
        }
    )
    if choice not in {"retry", "skip", "escalate"}:
        raise ValueError("Branch decision must be retry, skip or escalate")
    trace = list(state["stage_trace"])
    trace.append(
        {
            "stage": state["failed_stage"],
            "outcome": str(choice).upper(),
            "duration_ms": 0.0,
        }
    )
    return {"branch_decision": choice, "stage_trace": trace, "status": "RUNNING"}


def human_review_node(state: AgentState) -> dict[str, object]:
    submission = interrupt(
        {
            "kind": "item_review",
            "findings": state["findings"],
            "proposals": state["proposals"],
            "zero_findings": state["zero_findings"],
            "required": "Every proposal needs an explicit approved=true/false decision.",
        }
    )
    review = ReviewSubmission.model_validate(submission)
    expected = {proposal["id"] for proposal in state["proposals"]}
    received = {decision.proposal_id for decision in review.decisions}
    if received != expected or len(received) != len(review.decisions):
        raise ValueError("Review must decide every proposal exactly once")
    if state["findings"] and not review.acknowledged_findings:
        raise ValueError("Findings must be acknowledged before commit")
    return {
        "decisions": [decision.model_dump(mode="json") for decision in review.decisions],
        "review_payload": review.model_dump(mode="json"),
        "status": "COMMITTING",
    }


def commit_node(state: AgentState) -> dict[str, object]:
    decision_map = {
        str(decision["proposal_id"]): bool(decision["approved"])
        for decision in state["decisions"]
    }
    committed: list[CommittedClaim] = list(state["preserved_claims"])
    for proposal in state["proposals"]:
        if not decision_map.get(proposal["id"], False):
            continue
        digest = hashlib.sha256(proposal["text"].encode()).hexdigest()
        committed.append(
            {
                "id": proposal["id"],
                "text": proposal["text"],
                "citations": proposal["citations"],
                "sha256": digest,
                "preserved": False,
            }
        )
    canonical = json.dumps(committed, sort_keys=True, separators=(",", ":"))
    unchanged = {
        claim["id"]: claim["sha256"]
        for claim in committed
        if claim.get("preserved", False)
    }
    trace = list(state["stage_trace"])
    trace.append({"stage": "commit", "outcome": "COMPLETED", "duration_ms": 0.0})
    return {
        "committed_claims": committed,
        "result_hash": hashlib.sha256(canonical.encode()).hexdigest(),
        "unchanged_claim_hashes": unchanged,
        "stage_trace": trace,
        "status": "COMPLETE",
    }


def escalated_node(state: AgentState) -> dict[str, object]:
    return {
        "status": "ESCALATED",
        "result_hash": "",
        "committed_claims": list(state["preserved_claims"]),
    }


def _route_after(stage: str) -> Callable[[AgentState], str]:
    def route(state: AgentState) -> str:
        return "branch_gate" if state["failed_stage"] == stage else _NEXT_STAGE[stage]

    return route


def _route_branch(state: AgentState) -> str:
    decision = state["branch_decision"]
    failed = state["failed_stage"]
    if decision == "retry":
        return failed
    if decision == "skip":
        return _NEXT_STAGE[failed]
    return "escalated"


def build_graph(checkpointer: BaseCheckpointSaver[str]) -> CompiledWorkflow:
    builder = StateGraph(AgentState)
    builder.add_node("inventory", inventory_node)
    builder.add_node("extract", extract_node)
    builder.add_node("rules", rules_node)
    builder.add_node("conflicts", conflicts_node)
    builder.add_node("draft", draft_node)
    builder.add_node("branch_gate", branch_gate_node)
    builder.add_node("human_review", human_review_node)
    builder.add_node("commit", commit_node)
    builder.add_node("escalated", escalated_node)
    builder.add_edge(START, "inventory")
    for stage in _STAGES:
        builder.add_conditional_edges(stage, _route_after(stage))
    builder.add_conditional_edges("branch_gate", _route_branch)
    builder.add_edge("human_review", "commit")
    builder.add_edge("commit", END)
    builder.add_edge("escalated", END)
    return cast(CompiledWorkflow, builder.compile(checkpointer=checkpointer))
