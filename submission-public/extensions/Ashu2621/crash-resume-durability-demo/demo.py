"""Kill an async worker at review, then resume its exact SQLite checkpoint."""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from typing import Any

RUN_ID = "synthetic-promotion-review"
PROPOSALS = [
    {"id": "proposal-impact", "text": "Reduced incidents by 42 percent."},
    {"id": "proposal-recovery", "text": "Improved recovery time by 31 percent."},
]


def connect(database: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(database, timeout=10, isolation_level=None)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS workflow (
            run_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            version INTEGER NOT NULL,
            pending_json TEXT NOT NULL,
            decisions_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS effect_outbox (
            idempotency_key TEXT PRIMARY KEY,
            effect_type TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        """
    )
    return connection


def worker(database: Path, ready: Path) -> int:
    with closing(connect(database)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT OR IGNORE INTO workflow
            (run_id, status, version, pending_json, decisions_json)
            VALUES (?, 'AWAITING_REVIEW', 1, ?, '[]')
            """,
            (RUN_ID, json.dumps(PROPOSALS, sort_keys=True)),
        )
        connection.commit()
    ready.write_text("checkpoint-committed", encoding="utf-8")
    time.sleep(300)
    return 0


def resume(database: Path) -> dict[str, Any]:
    decisions = [
        {"proposal_id": "proposal-impact", "approved": True},
        {
            "proposal_id": "proposal-recovery",
            "approved": False,
            "feedback": "Use the supported incident result only.",
        },
    ]
    with closing(connect(database)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT status, version, pending_json FROM workflow WHERE run_id = ?",
            (RUN_ID,),
        ).fetchone()
        if row is None:
            raise RuntimeError("checkpoint missing")
        status, version, pending_json = row
        pending = json.loads(pending_json)
        if status != "COMPLETE":
            if {item["id"] for item in pending} != {
                decision["proposal_id"] for decision in decisions
            }:
                raise RuntimeError("pending work changed across restart")
            connection.execute(
                """
                INSERT OR IGNORE INTO effect_outbox
                (idempotency_key, effect_type, payload_json) VALUES (?, ?, ?)
                """,
                (
                    f"{RUN_ID}:review-v{version}",
                    "SUBMIT_DECISIONS",
                    json.dumps(decisions, sort_keys=True),
                ),
            )
            connection.execute(
                """
                UPDATE workflow
                SET status = 'COMPLETE', version = version + 1, decisions_json = ?
                WHERE run_id = ? AND version = ?
                """,
                (json.dumps(decisions, sort_keys=True), RUN_ID, version),
            )
        connection.commit()
        state = connection.execute(
            "SELECT status, version, pending_json, decisions_json FROM workflow WHERE run_id = ?",
            (RUN_ID,),
        ).fetchone()
        effect_count = connection.execute("SELECT COUNT(*) FROM effect_outbox").fetchone()[0]
    return {
        "status": state[0],
        "version": state[1],
        "pending": json.loads(state[2]),
        "decisions": json.loads(state[3]),
        "logical_effect_count": effect_count,
    }


def run_demo() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="superdocs-crash-resume-") as temporary:
        root = Path(temporary)
        database = root / "workflow.sqlite3"
        ready = root / "ready"
        child = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--worker", str(database), str(ready)]
        )
        deadline = time.monotonic() + 20
        while not ready.exists() and time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError("worker exited before checkpoint")
            time.sleep(0.05)
        if not ready.exists():
            child.kill()
            raise TimeoutError("worker never committed review checkpoint")
        child.kill()
        child.wait(timeout=10)
        started = time.perf_counter()
        first = resume(database)
        second = resume(database)
        latency_ms = round((time.perf_counter() - started) * 1_000, 3)
        return {
            "process_was_killed": child.returncode is not None,
            "pending_work_preserved": len(first["pending"]),
            "mixed_decisions_preserved": first["decisions"] == second["decisions"],
            "resumed_status": second["status"],
            "duplicate_logical_effects": second["logical_effect_count"] - 1,
            "resume_and_replay_latency_ms": latency_ms,
        }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("database", type=Path, nargs="?")
    parser.add_argument("ready", type=Path, nargs="?")
    args = parser.parse_args()
    if args.worker:
        if args.database is None or args.ready is None:
            parser.error("worker mode requires database and ready paths")
        return worker(args.database, args.ready)
    proof = run_demo()
    print(json.dumps(proof, indent=2, sort_keys=True))
    return 0 if proof["resumed_status"] == "COMPLETE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
