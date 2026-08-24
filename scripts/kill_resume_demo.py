"""Reproducible proof that a killed workflow process resumes at the human gate."""

import argparse
import json
import subprocess  # nosec B404
import sys
import tempfile
import time
from pathlib import Path
from typing import cast

from agent_orchestrator import DocumentInput, RulePack, RuleSpec, sqlite_workflow

# Subprocess is limited to launching this same trusted script with generated temp paths.


def _rules() -> RulePack:
    return RulePack(
        id="rules_kill_resume",
        version=1,
        title="Kill-resume proof",
        rules=(
            RuleSpec(
                id="rule_measured",
                title="Measured impact required",
                kind="required_term",
                pattern=r"\breduced\b",
                severity="blocking",
            ),
        ),
    )


def _child(database: Path, ready: Path) -> int:
    with sqlite_workflow(database) as workflow:
        workflow.start(
            run_id="run-killed-mid-review",
            documents=[
                DocumentInput(
                    id="doc_kill_resume",
                    filename="proof.txt",
                    content="Reduced recovery time by 31 percent.",
                )
            ],
            rule_pack=_rules(),
        )
        ready.write_text("awaiting-review", encoding="utf-8")
        time.sleep(300)
    return 0


def _parent(output: Path | None) -> int:
    with tempfile.TemporaryDirectory(prefix="promotion-kill-resume-") as temporary:
        root = Path(temporary)
        database = root / "workflow.sqlite3"
        ready = root / "ready"
        # Arguments are fixed except for paths created inside this temporary directory.
        child = subprocess.Popen(  # nosec B603
            [sys.executable, str(Path(__file__).resolve()), "--child", str(database), str(ready)]
        )
        # Cold Windows CI runners can spend more than 20 seconds importing LangGraph and
        # initializing SQLite while container scans run in parallel. The readiness file is the
        # deterministic gate; allow startup headroom without weakening the kill/resume assertion.
        deadline = time.monotonic() + 45
        while not ready.exists() and time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError("Checkpoint worker exited before reaching review")
            time.sleep(0.05)
        if not ready.exists():
            child.kill()
            raise TimeoutError("Checkpoint worker did not reach review")
        child.kill()
        child.wait(timeout=10)

        with sqlite_workflow(database) as workflow:
            state = workflow.state("run-killed-mid-review")
            proposals = cast(list[dict[str, object]], state["proposals"])
            proposal_id = str(proposals[0]["id"])
            resume_started = time.perf_counter()
            completed = workflow.resume(
                run_id="run-killed-mid-review",
                decision={
                    "acknowledged_findings": True,
                    "decisions": [{"proposal_id": proposal_id, "approved": True}],
                },
            )
            resume_latency_ms = round((time.perf_counter() - resume_started) * 1_000, 3)
        committed = cast(list[dict[str, object]], completed["committed_claims"])
        unique_claim_ids = {str(claim["id"]) for claim in committed}
        proof = {
            "process_was_killed": child.returncode is not None,
            "pending_proposals_preserved": len(proposals),
            "resumed_status": completed["status"],
            "approved_claims": len(committed),
            "duplicate_logical_effects": len(committed) - len(unique_claim_ids),
            "checkpoint_history_present": bool(completed["stage_trace"]),
            "resume_latency_ms": resume_latency_ms,
        }
        rendered = json.dumps(proof, indent=2, sort_keys=True)
        print(rendered)
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
        return 0 if proof["resumed_status"] == "COMPLETE" else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--child", action="store_true")
    parser.add_argument("database", type=Path, nargs="?")
    parser.add_argument("ready", type=Path, nargs="?")
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    if arguments.child:
        if arguments.database is None or arguments.ready is None:
            parser.error("child mode requires database and ready paths")
        return _child(arguments.database, arguments.ready)
    return _parent(arguments.output)


if __name__ == "__main__":
    raise SystemExit(main())
