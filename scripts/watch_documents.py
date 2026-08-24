"""Run the durable watched-location document agent from a machine-readable CLI."""

import argparse
import json
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from agent_orchestrator import RulePack, WatchedLocationRunner, sqlite_workflow


def _safe_result(result: dict[str, Any]) -> dict[str, Any]:
    payload = dict(result)
    interrupts = payload.get("__interrupt__")
    if isinstance(interrupts, list):
        payload["interrupt"] = [
            getattr(item, "value", None) for item in interrupts
        ]
        payload.pop("__interrupt__", None)
    return payload


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Text-native corpus directory")
    parser.add_argument("--state-dir", type=Path, default=Path("runtime/watched-location"))
    parser.add_argument(
        "--rules", type=Path, default=Path("config/watched-location-rules.json")
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("scan", help="Process one delta and stop at its explicit gate")
    watch = subparsers.add_parser("watch", help="Poll continuously; never bypass a pending gate")
    watch.add_argument("--interval", type=float, default=5.0)
    state = subparsers.add_parser("state", help="Read a durable run")
    state.add_argument("run_id")
    resume = subparsers.add_parser("resume", help="Submit a branch or item-review decision JSON")
    resume.add_argument("run_id")
    resume.add_argument("--decision-file", type=Path, required=True)
    return parser


def main() -> int:
    args = _parser().parse_args()
    state_dir = args.state_dir.resolve()
    rules = RulePack.model_validate_json(args.rules.read_text(encoding="utf-8"))
    checkpoint = state_dir / "checkpoints.sqlite3"
    journal = state_dir / "journal.json"
    with sqlite_workflow(checkpoint) as workflow:
        runner = WatchedLocationRunner(
            root=args.root,
            journal=journal,
            workflow=workflow,
            rule_pack=rules,
        )
        if args.command == "state":
            result = workflow.state(args.run_id)
        elif args.command == "resume":
            decision = json.loads(args.decision_file.read_text(encoding="utf-8"))
            result = runner.resume(run_id=args.run_id, decision=decision)
        elif args.command == "scan":
            result = runner.poll_once(run_id=f"run_watch_{uuid4().hex}")
        else:
            if args.interval < 1 or args.interval > 300:
                raise ValueError("Watch interval must be between 1 and 300 seconds")
            while True:
                result = runner.poll_once(run_id=f"run_watch_{uuid4().hex}")
                print(json.dumps(_safe_result(result), sort_keys=True), flush=True)
                time.sleep(args.interval)
    print(json.dumps(_safe_result(result), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
