from demo import run_demo


def test_process_kill_resume_is_idempotent() -> None:
    proof = run_demo()
    assert proof["process_was_killed"] is True
    assert proof["pending_work_preserved"] == 2
    assert proof["mixed_decisions_preserved"] is True
    assert proof["resumed_status"] == "COMPLETE"
    assert proof["duplicate_logical_effects"] == 0
