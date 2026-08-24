from typing import NotRequired, TypedDict


class SourceRecord(TypedDict):
    document_id: str
    filename: str
    chunk_id: str | None
    line: int
    source_locator: dict[str, object]
    quote: str
    evidence_id: str


class FindingRecord(TypedDict):
    id: str
    code: str
    severity: str
    message: str
    rule_id: str | None
    sources: list[SourceRecord]


class ProposalRecord(TypedDict):
    id: str
    text: str
    rule_id: str | None
    citations: list[SourceRecord]


class CommittedClaim(TypedDict):
    id: str
    text: str
    citations: list[SourceRecord]
    sha256: str
    preserved: bool


class AgentState(TypedDict):
    run_id: str
    documents: list[dict[str, object]]
    rule_pack: dict[str, object]
    inventory: list[dict[str, object]]
    evidence: list[SourceRecord]
    findings: list[FindingRecord]
    finding_decisions: list[dict[str, object]]
    committed_findings: list[FindingRecord]
    proposals: list[ProposalRecord]
    decisions: list[dict[str, object]]
    committed_claims: list[CommittedClaim]
    preserved_claims: list[CommittedClaim]
    superseded_claims: list[CommittedClaim]
    changed_document_ids: list[str]
    execution_plan: list[str]
    planning_reason: str
    stage_trace: list[dict[str, object]]
    stage_timings_ms: dict[str, float]
    stage_attempts: dict[str, int]
    failure_budget: dict[str, int]
    failed_stage: str
    failure_message: str
    branch_decision: str
    status: str
    zero_findings: bool
    estimated_cost_usd: float
    result_hash: str
    unchanged_claim_hashes: dict[str, str]
    change_manifest: dict[str, object]
    review_payload: NotRequired[dict[str, object]]
