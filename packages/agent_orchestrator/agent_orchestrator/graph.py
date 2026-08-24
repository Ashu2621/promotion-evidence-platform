import hashlib
import json
import re
import time
from collections.abc import Callable
from typing import Any, Literal, Protocol, cast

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

_STAGES = ("inventory", "extract", "rules", "conflicts", "draft", "validate")
_REGEX_INPUT_LIMIT = 20_000
_MAX_PROPOSALS = 500
_FACT_LINE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9 _./-]{1,80}?)\s*(?::|=|\bis\b|\bwas\b)\s*(.{1,240})\s*$",
    re.I,
)
_CLAIM_SIGNAL = re.compile(
    r"\b(achieved|built|completed|decreased|delivered|designed|grew|improved|"
    r"implemented|increased|launched|led|migrated|prevented|reduced|resolved|saved)\b",
    re.I,
)
_SCALAR_SIGNAL = re.compile(
    r"(?:\b\d+(?:\.\d+)?(?:\s*%|\s+percent)?\b|[$€£]\s*\d|"
    r"\b\d{4}-\d{2}-\d{2}\b)",
    re.I,
)


def _search(pattern: re.Pattern[str], value: str) -> re.Match[str] | None:
    """Search bounded text after RuleSpec has rejected unsafe regex constructs."""

    return pattern.search(value[:_REGEX_INPUT_LIMIT])


def _document_profile(document: DocumentInput) -> dict[str, object]:
    lines = [line.strip() for line in document.content.splitlines() if line.strip()]
    sampled = lines[:500]
    key_value_lines = sum(
        _FACT_LINE.match(line[:_REGEX_INPUT_LIMIT]) is not None for line in sampled
    )
    delimiter_lines = sum(line.count(",") >= 2 or line.count("\t") >= 2 for line in sampled)
    instruction_lines = sum(
        any(pattern.search(line[:_REGEX_INPUT_LIMIT]) for pattern in _INJECTION_PATTERNS)
        for line in sampled
    )
    if delimiter_lines >= max(2, len(sampled) // 3):
        document_kind = "tabular"
    elif key_value_lines >= max(2, len(sampled) // 4):
        document_kind = "structured_facts"
    else:
        document_kind = "narrative"
    return {
        "document_id": document.id,
        "filename": document.filename,
        "sha256": document.sha256,
        "media_format": document.filename.rsplit(".", 1)[-1].lower(),
        "classification": document_kind,
        "non_empty_lines": len(lines),
        "fact_like_lines": key_value_lines,
        "untrusted_instruction_lines": instruction_lines,
    }


def _claim_score(value: str) -> int:
    text = value.strip()
    if len(text) < 12 or len(text) > 2_000 or text.endswith(":"):
        return 0
    if re.search(r"\b(no|not|never|without|missing|unknown|unsupported)\b", text, re.I):
        return 0
    score = 0
    if _SCALAR_SIGNAL.search(text):
        score += 2
    if _CLAIM_SIGNAL.search(text):
        score += 2
    if _FACT_LINE.match(text):
        score += 1
    if text.endswith((".", "!")):
        score += 1
    return score


def _exact_locator(source_locator: dict[str, object], relative_line: int) -> dict[str, object]:
    """Resolve a line in a canonical chunk back to the extractor's exact source unit."""

    raw_segments = source_locator.get("segments")
    if isinstance(raw_segments, list):
        for raw in raw_segments:
            if not isinstance(raw, dict):
                continue
            start = raw.get("text_line_start")
            end = raw.get("text_line_end")
            if not isinstance(start, int) or not isinstance(end, int):
                continue
            if start <= relative_line <= end:
                resolved = {
                    str(key): value
                    for key, value in raw.items()
                    if key not in {"text_line_start", "text_line_end"}
                }
                offset = relative_line - start
                for prefix in ("line", "row", "block"):
                    key_start = f"{prefix}_start"
                    key_end = f"{prefix}_end"
                    value = resolved.get(key_start)
                    if isinstance(value, int) and resolved.get(key_end) != value:
                        resolved[key_start] = value + offset
                        resolved[key_end] = value + offset
                return resolved
    return {
        str(key): value
        for key, value in source_locator.items()
        if key != "segments"
    }


def _document_lines(
    document: DocumentInput,
) -> list[tuple[str | None, int, dict[str, object], str]]:
    lines: list[tuple[str | None, int, dict[str, object], str]] = []
    absolute_line = 0
    if document.source_segments:
        for segment in document.source_segments:
            for relative_line, raw_line in enumerate(segment.content.splitlines(), start=1):
                absolute_line += 1
                lines.append(
                    (
                        segment.chunk_id,
                        absolute_line,
                        _exact_locator(segment.source_locator, relative_line),
                        raw_line,
                    )
                )
        return lines
    for absolute_line, raw_line in enumerate(document.content.splitlines(), start=1):
        lines.append(
            (
                None,
                absolute_line,
                {"kind": "text", "line_start": absolute_line, "line_end": absolute_line},
                raw_line,
            )
        )
    return lines


def source_records(document: DocumentInput) -> list[SourceRecord]:
    """Return deterministic citations with canonical chunk and source locators."""

    records: list[SourceRecord] = []
    for chunk_id, line_number, source_locator, raw_line in _document_lines(document):
        quote = raw_line.strip()
        if not quote:
            continue
        evidence_id = "ev_" + hashlib.sha256(
            json.dumps(
                [document.id, chunk_id, source_locator, quote],
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()[:24]
        records.append(
            {
                "document_id": document.id,
                "filename": document.filename,
                "chunk_id": chunk_id,
                "line": line_number,
                "source_locator": source_locator,
                "quote": quote,
                "evidence_id": evidence_id,
            }
        )
    return records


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


def _guard_stage(
    stage: str, node: Callable[[AgentState], dict[str, object]]
) -> Callable[[AgentState], dict[str, Any]]:
    """Convert a real recoverable stage exception into the same explicit branch gate."""

    def guarded(state: AgentState) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            return node(state)
        except (OSError, RuntimeError, ValueError) as error:
            attempts = dict(state["stage_attempts"])
            attempts[stage] = attempts.get(stage, 0) + 1
            update = _record_stage(state, stage, started, outcome="FAILED")
            detail = str(error).strip() or type(error).__name__
            update.update(
                {
                    "stage_attempts": attempts,
                    "failed_stage": stage,
                    "failure_message": f"{type(error).__name__}: {detail[:200]}",
                    "status": "BRANCH_REQUIRED",
                }
            )
            return update

    return guarded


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
    inventory = [_document_profile(document) for document in documents]
    return _successful_update(
        state, stage, started, attempts, {"inventory": inventory}
    )


def planner_node(state: AgentState) -> dict[str, object]:
    """Choose only the stages justified by this corpus and its configured rules."""

    started = time.perf_counter()
    pack = RulePack.model_validate(state["rule_pack"])
    plan = ["extract"]
    reasons = ["source text must be extracted"]
    if pack.rules or pack.style_guide:
        plan.append("rules")
        reasons.append("a configured rule/style pack must be examined")
    if any(rule.kind == "agreement_regex" for rule in pack.rules) or len(state["inventory"]) > 1:
        plan.append("conflicts")
        reasons.append("multiple sources or agreement rules require conflict analysis")
    plan.append("draft")
    reasons.append("a grounded proposal set is required")
    plan.append("validate")
    reasons.append("the proposed deliverable must be checked before human review")
    trace = list(state["stage_trace"])
    trace.append(
        {
            "stage": "planner",
            "outcome": " -> ".join(plan),
            "duration_ms": round((time.perf_counter() - started) * 1_000, 3),
        }
    )
    return {
        "execution_plan": plan,
        "planning_reason": "; ".join(reasons),
        "stage_trace": trace,
    }


def extract_node(state: AgentState) -> dict[str, object]:
    stage = "extract"
    started, attempts, should_fail = _begin_stage(state, stage)
    if should_fail:
        return _failure_update(state, stage, started, attempts)
    documents = [DocumentInput.model_validate(item) for item in state["documents"]]
    evidence: list[SourceRecord] = []
    findings = list(state["findings"])
    for document in documents:
        for source in source_records(document):
            quote = source["quote"]
            evidence_id = source["evidence_id"]
            evidence.append(source)
            if any(_search(pattern, quote) for pattern in _INJECTION_PATTERNS):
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
        matches = [source for source in evidence if _search(pattern, source["quote"])]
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
            match = _search(pattern, source["quote"])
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
    # Content-driven fallback: compare generic key/value facts across documents
    # even when a user did not predict the exact field with an agreement regex.
    generic_values: dict[str, dict[str, list[SourceRecord]]] = {}
    for source in state["evidence"]:
        match = _FACT_LINE.match(source["quote"][:_REGEX_INPUT_LIMIT])
        if match is None:
            continue
        key = re.sub(r"\s+", " ", match.group(1).strip().casefold())
        value = re.sub(r"\s+", " ", match.group(2).strip().casefold())
        generic_values.setdefault(key, {}).setdefault(value, []).append(source)
    configured_conflict_sources = {
        source["evidence_id"]
        for finding in findings
        if finding["code"] == "CROSS_DOCUMENT_CONFLICT"
        for source in finding["sources"]
    }
    for key, values in generic_values.items():
        documents = {
            source["document_id"]
            for grouped in values.values()
            for source in grouped
        }
        sources = [source for grouped in values.values() for source in grouped]
        if len(values) <= 1 or len(documents) <= 1:
            continue
        if all(source["evidence_id"] in configured_conflict_sources for source in sources):
            continue
        digest = hashlib.sha256(key.encode()).hexdigest()[:20]
        findings.append(
            {
                "id": f"finding_auto_conflict_{digest}",
                "code": "CROSS_DOCUMENT_CONFLICT",
                "severity": "blocking",
                "message": f"Sources disagree about '{key}'.",
                "rule_id": None,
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
    findings = list(state["findings"])
    for source in state["evidence"]:
        if source["evidence_id"] in blocked_evidence:
            continue
        if _claim_score(source["quote"]) < 2:
            continue
        if len(proposals) >= _MAX_PROPOSALS:
            if not any(item["code"] == "PROPOSAL_LIMIT_REACHED" for item in findings):
                findings.append(
                    {
                        "id": "finding_proposal_limit_reached",
                        "code": "PROPOSAL_LIMIT_REACHED",
                        "severity": "warning",
                        "message": (
                            f"The corpus produced more than {_MAX_PROPOSALS} candidate claims; "
                            "split the corpus or narrow the run before review."
                        ),
                        "rule_id": None,
                        "sources": [source],
                    }
                )
            break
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
            "findings": findings,
            "zero_findings": len(findings) == 0,
        },
    )


def validate_node(state: AgentState) -> dict[str, object]:
    """Validate the proposed deliverable and make unsupported style directives explicit."""

    stage = "validate"
    started, attempts, should_fail = _begin_stage(state, stage)
    if should_fail:
        return _failure_update(state, stage, started, attempts)
    pack = RulePack.model_validate(state["rule_pack"])
    proposals = state["proposals"]
    findings = list(state["findings"])
    for rule in pack.rules:
        pattern = re.compile(rule.pattern, re.I)
        matched = [proposal for proposal in proposals if _search(pattern, proposal["text"])]
        if rule.kind == "required_term" and not matched:
            findings.append(
                {
                    "id": f"finding_deliverable_{rule.id}_missing",
                    "code": "DELIVERABLE_REQUIRED_CONTENT_MISSING",
                    "severity": rule.severity,
                    "message": f"Generated deliverable does not satisfy: {rule.title}",
                    "rule_id": rule.id,
                    "sources": [],
                }
            )
        elif rule.kind in {"forbidden_term", "style_regex"}:
            for proposal in matched:
                findings.append(
                    {
                        "id": f"finding_deliverable_{rule.id}_{proposal['id']}",
                        "code": "DELIVERABLE_RULE_VIOLATION",
                        "severity": rule.severity,
                        "message": f"Generated deliverable violates: {rule.title}",
                        "rule_id": rule.id,
                        "sources": proposal["citations"],
                    }
                )

    directives = [
        value.strip()
        for value in re.split(r"[,;\n]+", pack.style_guide)
        if value.strip()
    ][:20]
    for index, directive in enumerate(directives):
        normalized = directive.casefold()
        sources: list[SourceRecord] = []
        message = ""
        if "source-grounded" in normalized or "grounded" in normalized:
            invalid = [proposal for proposal in proposals if not proposal["citations"]]
            sources = [source for proposal in invalid for source in proposal["citations"]]
            if invalid:
                message = "The style guide requires every deliverable claim to be source-grounded."
        elif "preserve exact source" in normalized or "exact source language" in normalized:
            invalid = [
                proposal
                for proposal in proposals
                if not any(proposal["text"] == source["quote"] for source in proposal["citations"])
            ]
            sources = [source for proposal in invalid for source in proposal["citations"]]
            if invalid:
                message = "The style guide requires exact source language in generated claims."
        elif "concise" in normalized:
            invalid = [proposal for proposal in proposals if len(proposal["text"].split()) > 60]
            sources = [source for proposal in invalid for source in proposal["citations"]]
            if invalid:
                message = "The style guide requires concise claims of at most 60 words."
        elif "surface conflict" in normalized or "explicit review" in normalized:
            # These constraints are enforced structurally by conflicts_node and
            # the mandatory interrupt-based human gate.
            continue
        else:
            message = f"Style directive requires explicit human interpretation: {directive}"
        if message:
            digest = hashlib.sha256(f"{index}:{directive}".encode()).hexdigest()[:20]
            findings.append(
                {
                    "id": f"finding_style_{digest}",
                    "code": (
                        "STYLE_GUIDE_VIOLATION"
                        if sources
                        else "STYLE_GUIDE_REQUIRES_HUMAN_REVIEW"
                    ),
                    "severity": "warning",
                    "message": message,
                    "rule_id": None,
                    "sources": sources,
                }
            )
    return _successful_update(
        state,
        stage,
        started,
        attempts,
        {"findings": findings, "zero_findings": len(findings) == 0},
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
            "required": (
                "Every proposal and every finding needs an explicit approved=true/false decision."
            ),
        }
    )
    review = ReviewSubmission.model_validate(submission)
    expected = {proposal["id"] for proposal in state["proposals"]}
    received = {decision.proposal_id for decision in review.decisions}
    if received != expected or len(received) != len(review.decisions):
        raise ValueError("Review must decide every proposal exactly once")
    if state["findings"] and not review.acknowledged_findings:
        raise ValueError("Findings must be acknowledged before commit")
    expected_findings = {finding["id"] for finding in state["findings"]}
    received_findings = {decision.finding_id for decision in review.finding_decisions}
    if received_findings != expected_findings or len(received_findings) != len(
        review.finding_decisions
    ):
        raise ValueError("Review must decide every finding exactly once")
    return {
        "decisions": [decision.model_dump(mode="json") for decision in review.decisions],
        "finding_decisions": [
            decision.model_dump(mode="json") for decision in review.finding_decisions
        ],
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
    finding_map = {
        str(decision["finding_id"]): bool(decision["approved"])
        for decision in state["finding_decisions"]
    }
    committed_findings = [
        finding for finding in state["findings"] if finding_map.get(finding["id"], False)
    ]
    inserted = [claim for claim in committed if not claim.get("preserved", False)]
    changed_sources = sorted(
        {
            citation["document_id"]
            for claim in inserted
            for citation in claim["citations"]
        }
    )
    change_manifest = {
        "inserted_claim_ids": [claim["id"] for claim in inserted],
        "removed_claim_ids": [claim["id"] for claim in state["superseded_claims"]],
        "unchanged_claim_hashes": unchanged,
        "changed_document_ids": list(state["changed_document_ids"]),
        "causal_source_document_ids": changed_sources,
    }
    trace = list(state["stage_trace"])
    trace.append({"stage": "commit", "outcome": "COMPLETED", "duration_ms": 0.0})
    return {
        "committed_claims": committed,
        "committed_findings": committed_findings,
        "result_hash": hashlib.sha256(canonical.encode()).hexdigest(),
        "unchanged_claim_hashes": unchanged,
        "change_manifest": change_manifest,
        "stage_trace": trace,
        "status": "COMPLETE",
    }


def escalated_node(state: AgentState) -> dict[str, object]:
    return {
        "status": "ESCALATED",
        "result_hash": "",
        "committed_claims": list(state["preserved_claims"]),
    }


def _next_planned_stage(state: AgentState, stage: str) -> str:
    if stage == "inventory":
        return "planner"
    plan = state["execution_plan"]
    try:
        position = plan.index(stage)
    except ValueError:
        return "human_review"
    return plan[position + 1] if position + 1 < len(plan) else "human_review"


def _route_after(stage: str) -> Callable[[AgentState], str]:
    def route(state: AgentState) -> str:
        return (
            "branch_gate"
            if state["failed_stage"] == stage
            else _next_planned_stage(state, stage)
        )

    return route


def _route_branch(state: AgentState) -> str:
    decision = state["branch_decision"]
    failed = state["failed_stage"]
    if decision == "retry":
        return failed
    if decision == "skip":
        return _next_planned_stage(state, failed)
    return "escalated"


def build_graph(checkpointer: BaseCheckpointSaver[str]) -> CompiledWorkflow:
    builder = StateGraph(AgentState)
    builder.add_node("inventory", cast(Any, _guard_stage("inventory", inventory_node)))
    builder.add_node("planner", planner_node)
    builder.add_node("extract", cast(Any, _guard_stage("extract", extract_node)))
    builder.add_node("rules", cast(Any, _guard_stage("rules", rules_node)))
    builder.add_node("conflicts", cast(Any, _guard_stage("conflicts", conflicts_node)))
    builder.add_node("draft", cast(Any, _guard_stage("draft", draft_node)))
    builder.add_node("validate", cast(Any, _guard_stage("validate", validate_node)))
    builder.add_node("branch_gate", branch_gate_node)
    builder.add_node("human_review", human_review_node)
    builder.add_node("commit", commit_node)
    builder.add_node("escalated", escalated_node)
    builder.add_edge(START, "inventory")
    for stage in _STAGES:
        builder.add_conditional_edges(stage, _route_after(stage))
    builder.add_conditional_edges("planner", lambda state: state["execution_plan"][0])
    builder.add_conditional_edges("branch_gate", _route_branch)
    builder.add_edge("human_review", "commit")
    builder.add_edge("commit", END)
    builder.add_edge("escalated", END)
    return cast(CompiledWorkflow, builder.compile(checkpointer=checkpointer))
