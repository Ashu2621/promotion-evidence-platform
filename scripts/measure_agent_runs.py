"""Generate the committed raw measurements used by the S1 case study."""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import time
from pathlib import Path
from typing import Any, cast

from agent_orchestrator.state import CommittedClaim

from agent_orchestrator import AgentWorkflow, DocumentInput, RulePack, RuleSpec


def _rules() -> RulePack:
    return RulePack(
        id="rules_measurement",
        version=1,
        title="Measured promotion evidence",
        rules=(
            RuleSpec(
                id="rule_impact",
                title="Measured impact required",
                kind="required_term",
                pattern=r"\b(reduced|improved)\b",
                severity="blocking",
            ),
        ),
    )


def _stats(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    p95_index = max(0, min(len(ordered) - 1, round(len(ordered) * 0.95) - 1))
    return {
        "min": round(min(ordered), 3),
        "median": round(statistics.median(ordered), 3),
        "p95": round(ordered[p95_index], 3),
        "max": round(max(ordered), 3),
        "sample_stdev": round(statistics.stdev(ordered), 3),
    }


def _one_run(index: int) -> dict[str, Any]:
    workflow = AgentWorkflow()
    started = time.perf_counter()
    waiting = workflow.start(
        run_id=f"run-measured-{index}",
        documents=[
            DocumentInput(
                id=f"doc_measure_{index}",
                filename="synthetic-evidence.txt",
                content=(
                    "Reduced production incidents by 42 percent.\n"
                    "Improved recovery time by 31 percent."
                ),
            )
        ],
        rule_pack=_rules(),
    )
    interrupts = waiting.get("__interrupt__")
    if not isinstance(interrupts, list) or not interrupts:
        raise RuntimeError("workflow did not reach the human review gate")
    review = cast(dict[str, Any], interrupts[0].value)
    proposals = cast(list[dict[str, Any]], review["proposals"])
    decisions = [
        {"proposal_id": proposal["id"], "approved": position == 0}
        for position, proposal in enumerate(proposals)
    ]
    completed = workflow.resume(
        run_id=f"run-measured-{index}",
        decision={"acknowledged_findings": True, "decisions": decisions},
    )
    elapsed_ms = (time.perf_counter() - started) * 1_000
    claims = cast(list[dict[str, Any]], completed["committed_claims"])
    cited_claims = sum(bool(claim.get("citations")) for claim in claims)
    if completed["status"] != "COMPLETE" or len(claims) != 1:
        raise RuntimeError("measurement correctness gate failed")
    return {
        "run": index,
        "elapsed_ms": round(elapsed_ms, 3),
        "stage_timings_ms": completed["stage_timings_ms"],
        "proposals": len(proposals),
        "approved": len(claims),
        "rejected": len(proposals) - len(claims),
        "cited_claims": cited_claims,
        "result_hash": completed["result_hash"],
    }


def _unchanged_hash_proof() -> bool:
    initial = AgentWorkflow()
    waiting = initial.start(
        run_id="run-measured-baseline",
        documents=[
            DocumentInput(
                id="doc_measure_old",
                filename="baseline.txt",
                content="Improved availability by 12 percent.",
            )
        ],
        rule_pack=_rules(),
    )
    review = cast(dict[str, Any], waiting["__interrupt__"][0].value)
    proposal = cast(list[dict[str, Any]], review["proposals"])[0]
    completed = initial.resume(
        run_id="run-measured-baseline",
        decision={
            "acknowledged_findings": True,
            "decisions": [{"proposal_id": proposal["id"], "approved": True}],
        },
    )
    preserved = cast(list[CommittedClaim], completed["committed_claims"])
    preserved[0]["preserved"] = True
    incremental = AgentWorkflow()
    waiting = incremental.start(
        run_id="run-measured-incremental",
        documents=[
            DocumentInput(
                id="doc_measure_new",
                filename="incremental.txt",
                content="Reduced support escalations by 20 percent.",
            )
        ],
        rule_pack=_rules(),
        changed_document_ids=["doc_measure_new"],
        preserved_claims=preserved,
    )
    review = cast(dict[str, Any], waiting["__interrupt__"][0].value)
    decisions = [
        {"proposal_id": proposal["id"], "approved": True}
        for proposal in cast(list[dict[str, Any]], review["proposals"])
    ]
    completed = incremental.resume(
        run_id="run-measured-incremental",
        decision={"acknowledged_findings": True, "decisions": decisions},
    )
    expected = {str(preserved[0]["id"]): str(preserved[0]["sha256"])}
    return bool(completed["unchanged_claim_hashes"] == expected)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.runs < 10:
        raise SystemExit("at least 10 runs are required")
    runs = [_one_run(index) for index in range(1, args.runs + 1)]
    total_claims = sum(int(run["approved"]) for run in runs)
    cited_claims = sum(int(run["cited_claims"]) for run in runs)
    report = {
        "method": {
            "sample_size": args.runs,
            "warmup_runs": 0,
            "corpus": "committed synthetic in-memory fixture; 1 text document; 2 claims",
            "decision_pattern": "approve first proposal, reject second proposal",
            "clock": "time.perf_counter",
        },
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "processor": platform.processor() or "not reported by platform API",
        },
        "results": {
            "completed_runs": len(runs),
            "correct_runs": sum(
                run["approved"] == 1 and run["rejected"] == 1 for run in runs
            ),
            "mixed_decisions_respected": all(
                run["approved"] == 1 and run["rejected"] == 1 for run in runs
            ),
            "final_claim_citation_coverage_percent": round(
                100 * cited_claims / total_claims, 2
            ),
            "unchanged_claim_hash_preserved": _unchanged_hash_proof(),
            "elapsed_ms": _stats([float(run["elapsed_ms"]) for run in runs]),
        },
        "runs": runs,
    }
    rendered = json.dumps(report, indent=2, sort_keys=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
