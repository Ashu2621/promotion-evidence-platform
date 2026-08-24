import json
import subprocess
import sys
from pathlib import Path


def test_real_process_kill_and_checkpoint_resume() -> None:
    repository = Path(__file__).resolve().parents[1]
    completed = subprocess.run(
        [sys.executable, str(repository / "scripts" / "kill_resume_demo.py")],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
        timeout=90,
    )
    proof = json.loads(completed.stdout.strip())
    assert proof["approved_claims"] == 1
    assert proof["checkpoint_history_present"] is True
    assert proof["process_was_killed"] is True
    assert proof["resumed_status"] == "COMPLETE"
    assert proof["pending_proposals_preserved"] == 1
    assert proof["duplicate_logical_effects"] == 0
    assert proof["resume_latency_ms"] >= 0
