#!/usr/bin/env python3
"""Run and report the Promotion Evidence engineering lifecycle.

The runner executes only deterministic local gates. Publishing and production
deployment remain explicit external gates because they require an environment,
credentials, and change approval.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shutil
import socket

# Fixed argv subprocesses are the purpose of this local verification runner.
import subprocess  # nosec B404
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "config" / "engineering-lifecycle.json"
EXPECTED_ACTIONS = {
    "implement",
    "fix",
    "configure",
    "analyze",
    "transform",
    "validate",
    "optimize",
    "migrate",
    "refactor",
    "test",
    "debug",
    "build_or_package",
    "deploy_or_operate",
    "recover_or_repair_artifact",
    "generate",
    "compare_or_select",
    "secure_or_harden",
    "automate_workflow",
}
EXPECTED_ARTIFACTS = {
    "codebase",
    "single_script_or_program",
    "test_suite_or_benchmark",
    "build_system_or_package_metadata",
    "configuration_file",
    "shell_environment",
    "service_or_daemon",
    "container_or_virtual_environment",
    "database_or_structured_store",
    "dataset_or_tabular_file",
    "text_or_log_file",
    "document_or_report",
    "archive_or_compressed_artifact",
    "binary_executable_or_library",
    "media_artifact",
    "model_or_checkpoint",
    "hardware_or_firmware_artifact",
    "network_endpoint_or_protocol_artifact",
    "repository_history_or_version_control_state",
    "security_artifact",
    "mathematical_or_scientific_model",
    "generated_output_artifact",
}
VALID_COVERAGE_STATES = {
    "implemented",
    "automated",
    "human_guided",
    "measured_gate",
    "external_gate",
    "not_applicable",
}
DOCKER_NETWORK_RETRY_PATTERNS = (
    "no such host",
    "i/o timeout",
    "tls",
    "connection reset",
    "temporary failure",
    "unexpected eof",
    "429 too many requests",
)


@dataclass(frozen=True)
class Stage:
    name: str
    category: str
    command: tuple[str, ...]
    cwd: Path
    timeout_seconds: int = 900
    max_attempts: int = 1
    retry_on: tuple[str, ...] = ()


@dataclass
class Result:
    name: str
    category: str
    status: str
    duration_seconds: float
    command: list[str]
    cwd: str
    output_tail: str = ""
    reason: str = ""


def _load_manifest(path: Path = MANIFEST) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError("lifecycle manifest must be a JSON object")
    return value


def validate_manifest(manifest: dict[str, Any], root: Path = ROOT) -> list[str]:
    """Return deterministic lifecycle-manifest findings."""
    findings: list[str] = []
    if manifest.get("schema_version") != 1:
        findings.append("schema_version must be 1")
    for field, expected in (
        ("actions", EXPECTED_ACTIONS),
        ("artifact_types", EXPECTED_ARTIFACTS),
    ):
        rows = manifest.get(field)
        if not isinstance(rows, list):
            findings.append(f"{field} must be a list")
            continue
        identifiers = {
            identifier
            for row in rows
            if isinstance(row, dict)
            if isinstance((identifier := row.get("id")), str)
        }
        if identifiers != expected:
            findings.append(
                f"{field} coverage mismatch: missing={sorted(expected - identifiers)}, "
                f"extra={sorted(identifiers - expected)}"
            )
        for row in rows:
            if not isinstance(row, dict):
                findings.append(f"{field} entries must be objects")
                continue
            item_id = row.get("id", "<missing>")
            status = row.get("status")
            if status not in VALID_COVERAGE_STATES:
                findings.append(f"{field}.{item_id} has invalid status {status!r}")
            evidence = row.get("evidence", [])
            if status == "not_applicable":
                if not row.get("reason"):
                    findings.append(f"{field}.{item_id} needs an N/A reason")
            elif not evidence:
                findings.append(f"{field}.{item_id} needs evidence")
            for relative in evidence:
                if not (root / relative).exists():
                    findings.append(f"{field}.{item_id} evidence does not exist: {relative}")
    return findings


def _command(name: str) -> str:
    if os.name == "nt" and name == "npm":
        return shutil.which("npm.cmd") or "npm.cmd"
    return shutil.which(name) or name


def _base_stages() -> list[Stage]:
    py = sys.executable
    npm = _command("npm")
    docker = _command("docker")
    kubectl = _command("kubectl")
    return [
        Stage(
            "python-compile",
            "validate",
            (py, "-m", "compileall", "-q", "services", "packages", "tests", "scripts"),
            ROOT,
        ),
        Stage("ruff", "analyze", (py, "-m", "ruff", "check", "."), ROOT),
        Stage("mypy", "analyze", (py, "-m", "mypy", "services", "packages", "tests"), ROOT),
        Stage(
            "bandit",
            "secure",
            (
                py,
                "-m",
                "bandit",
                "-c",
                "pyproject.toml",
                "-r",
                "services",
                "packages",
                "scripts",
                "-q",
            ),
            ROOT,
        ),
        Stage("python-dependency-audit", "secure", (py, "scripts/audit_dependencies.py"), ROOT),
        Stage("python-dependency-consistency", "validate", (py, "-m", "pip", "check"), ROOT),
        Stage("secret-scan", "secure", (py, "scripts/check_secrets.py"), ROOT),
        Stage(
            "python-tests",
            "test",
            (py, "-m", "pytest", "-m", "not integration and not live", "-W", "error"),
            ROOT,
            1200,
        ),
        Stage("monorepo-lint", "analyze", (npm, "run", "lint"), ROOT),
        Stage("monorepo-typecheck", "validate", (npm, "run", "typecheck"), ROOT),
        Stage("monorepo-tests", "test", (npm, "test"), ROOT),
        Stage("monorepo-build", "build", (npm, "run", "build"), ROOT, 1200),
        Stage("monorepo-dependency-audit", "secure", (npm, "audit", "--audit-level=high"), ROOT),
        Stage(
            "compose-render",
            "configure",
            (
                docker,
                "compose",
                "--env-file",
                ".env",
                "-f",
                "infrastructure/compose/docker-compose.yml",
                "config",
                "--quiet",
            ),
            ROOT,
        ),
        Stage(
            "kubernetes-render",
            "configure",
            (kubectl, "kustomize", "infrastructure/kubernetes/base"),
            ROOT,
        ),
        Stage("monorepo-whitespace", "repository", (_command("git"), "diff", "--check"), ROOT),
    ]


def _full_stages() -> list[Stage]:
    py = sys.executable
    docker = _command("docker")
    compose = (
        docker,
        "compose",
        "--env-file",
        ".env",
        "-f",
        "infrastructure/compose/docker-compose.yml",
    )
    images = [
        ("promotion-api:lifecycle", ROOT, ROOT / "services" / "api_gateway" / "Dockerfile"),
        ("promotion-worker:lifecycle", ROOT, ROOT / "services" / "evidence_worker" / "Dockerfile"),
        ("promotion-web:lifecycle", ROOT, ROOT / "apps" / "web" / "Dockerfile"),
    ]
    stages = [
        Stage("compose-start", "operate", (*compose, "up", "-d", "--wait"), ROOT, 600),
        Stage("database-migrate", "migrate", (py, "scripts/bootstrap_database.py"), ROOT, 600),
        Stage(
            "integration-tests",
            "test",
            (py, "-m", "pytest", "-m", "integration and not live", "-W", "error"),
            ROOT,
            1200,
        ),
    ]
    for tag, context, dockerfile in images:
        relative_file = str(dockerfile.relative_to(context))
        stages.append(
            Stage(
                f"build-{tag.split(':')[0]}",
                "build",
                (docker, "build", "--file", relative_file, "--tag", tag, "."),
                context,
                2400,
                max_attempts=3,
                retry_on=DOCKER_NETWORK_RETRY_PATTERNS,
            )
        )
        stages.append(
            Stage(
                f"scan-{tag.split(':')[0]}",
                "secure",
                (
                    docker,
                    "scout",
                    "cves",
                    "--only-fixed",
                    "--only-severity",
                    "critical,high",
                    "--exit-code",
                    tag,
                ),
                context,
                600,
                max_attempts=3,
                retry_on=DOCKER_NETWORK_RETRY_PATTERNS,
            )
        )
    return stages


def _tail(text: str, lines: int = 40) -> str:
    cleaned = text.replace(str(ROOT), "<repo>")
    return "\n".join(cleaned.splitlines()[-lines:])


def run_stage(stage: Stage, dry_run: bool) -> Result:
    command = list(stage.command)
    if dry_run:
        return Result(stage.name, stage.category, "planned", 0.0, command, str(stage.cwd))
    started = time.perf_counter()
    output_parts: list[str] = []
    status, reason = "failed", "stage did not run"
    for attempt in range(1, stage.max_attempts + 1):
        try:
            # Stage argv is selected from fixed definitions, never from task content.
            completed = subprocess.run(  # nosec B603
                command,
                cwd=stage.cwd,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=stage.timeout_seconds,
            )
            attempt_output = "\n".join(
                part for part in (completed.stdout, completed.stderr) if part
            )
            output_parts.append(f"attempt {attempt}/{stage.max_attempts}\n{attempt_output}")
            status = "passed" if completed.returncode == 0 else "failed"
            reason = "" if completed.returncode == 0 else f"exit code {completed.returncode}"
            if status == "passed" and stage.name == "kubernetes-render":
                document_count = len(re.findall(r"(?m)^---\s*$", completed.stdout)) + 1
                if not completed.stdout.strip() or document_count != 25:
                    status = "failed"
                    reason = f"expected 25 rendered documents, found {document_count}"
            if status == "passed":
                break
            retryable = any(
                pattern in attempt_output.lower() for pattern in stage.retry_on
            )
            if not retryable or attempt == stage.max_attempts:
                break
            time.sleep(min(2**attempt, 8))
        except FileNotFoundError as error:
            status, reason = "failed", f"tool unavailable: {error.filename}"
            break
        except subprocess.TimeoutExpired as error:
            attempt_output = "\n".join(
                part.decode(errors="replace") if isinstance(part, bytes) else part or ""
                for part in (error.stdout, error.stderr)
            )
            output_parts.append(f"attempt {attempt}/{stage.max_attempts}\n{attempt_output}")
            status, reason = "failed", f"timeout after {stage.timeout_seconds}s"
            if attempt == stage.max_attempts:
                break
    output = "\n".join(output_parts)
    duration = time.perf_counter() - started
    return Result(
        stage.name,
        stage.category,
        status,
        round(duration, 3),
        command,
        str(stage.cwd),
        _tail(output),
        reason,
    )


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def run_runtime_benchmark(dry_run: bool, output_directory: Path) -> Result:
    name = "authenticated-runtime-benchmark"
    if dry_run:
        return Result(name, "optimize", "planned", 0.0, [], str(ROOT))
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}/api/v1"
    server_command = [
        sys.executable,
        "-m",
        "uvicorn",
        "promotion_gateway.app:create_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--no-server-header",
    ]
    report = output_directory / "api-load.json"
    started = time.perf_counter()
    # The interpreter, module, bind host, and switches are fixed locally.
    process = subprocess.Popen(  # nosec B603
        server_command,
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    reason = ""
    output = ""
    try:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"API exited with code {process.returncode}")
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                connection.request("GET", "/api/v1/health")
                response = connection.getresponse()
                if response.status == 200:
                    break
            except (OSError, TimeoutError):
                time.sleep(0.4)
            finally:
                connection.close()
        else:
            raise RuntimeError("API did not become healthy within 45 seconds")
        command = [
            sys.executable,
            "scripts/smoke_load.py",
            "--base-url",
            base_url,
            "--requests",
            "500",
            "--concurrency",
            "25",
            "--p95-limit-ms",
            "750",
            "--path",
            "/packets",
            "--persona",
            "employee",
            "--output",
            str(report),
        ]
        # Benchmark argv is built only from fixed local values.
        completed = subprocess.run(  # nosec B603
            command, cwd=ROOT, capture_output=True, text=True, timeout=300, check=False
        )
        output = "\n".join((completed.stdout, completed.stderr))
        status = "passed" if completed.returncode == 0 else "failed"
        if completed.returncode != 0:
            reason = f"load gate exited with code {completed.returncode}"
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        status, reason = "failed", str(error)
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    return Result(
        name,
        "optimize",
        status,
        round(time.perf_counter() - started, 3),
        server_command,
        str(ROOT),
        _tail(output),
        reason,
    )


def run_recovery_drill(dry_run: bool) -> Result:
    name = "backup-and-isolated-restore"
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if dry_run:
        return Result(name, "recover", "planned", 0.0, [], str(ROOT))
    if not powershell:
        return Result(
            name, "recover", "skipped", 0.0, [], str(ROOT), reason="PowerShell is unavailable"
        )
    started = time.perf_counter()
    backup_command = [
        powershell,
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        "scripts/backup_local.ps1",
    ]
    # The script path and PowerShell argv are fixed.
    backup = subprocess.run(  # nosec B603
        backup_command, cwd=ROOT, capture_output=True, text=True, timeout=900, check=False
    )
    output = "\n".join((backup.stdout, backup.stderr))
    if backup.returncode != 0:
        return Result(
            name,
            "recover",
            "failed",
            round(time.perf_counter() - started, 3),
            backup_command,
            str(ROOT),
            _tail(output),
            f"backup exited with code {backup.returncode}",
        )
    match = re.search(r"Backup complete:\s*(.+)", backup.stdout)
    if not match:
        return Result(
            name,
            "recover",
            "failed",
            round(time.perf_counter() - started, 3),
            backup_command,
            str(ROOT),
            _tail(output),
            "backup path was not reported",
        )
    backup_path = Path(match.group(1).strip()).resolve()
    safe_root = (ROOT / ".data" / "backups").resolve()
    if safe_root not in backup_path.parents:
        return Result(
            name,
            "recover",
            "failed",
            round(time.perf_counter() - started, 3),
            backup_command,
            str(ROOT),
            _tail(output),
            "backup path escaped .data/backups",
        )
    restore_command = [
        powershell,
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        "scripts/restore_drill_local.ps1",
        "-BackupDirectory",
        str(backup_path),
    ]
    # The only dynamic argv is already confined below .data/backups.
    restore = subprocess.run(  # nosec B603
        restore_command, cwd=ROOT, capture_output=True, text=True, timeout=900, check=False
    )
    output += "\n" + "\n".join((restore.stdout, restore.stderr))
    status = "passed" if restore.returncode == 0 else "failed"
    reason = "" if restore.returncode == 0 else f"restore exited with code {restore.returncode}"
    return Result(
        name,
        "recover",
        status,
        round(time.perf_counter() - started, 3),
        restore_command,
        str(ROOT),
        _tail(output),
        reason,
    )


def _render_report(
    manifest: dict[str, Any],
    profile: str,
    results: list[Result],
    manifest_findings: list[str],
) -> str:
    failed = [result for result in results if result.status == "failed"]
    lines = [
        "# Engineering lifecycle report",
        "",
        f"- Generated: {datetime.now(UTC).isoformat()}",
        f"- Profile: `{profile}`",
        f"- Result: **{'FAIL' if failed or manifest_findings else 'PASS'}**",
        f"- Executed/planned gates: {len(results)}",
        f"- Failed gates: {len(failed)}",
        "",
        "## Gate results",
        "",
        "| Gate | Category | Status | Seconds |",
        "|---|---|---:|---:|",
    ]
    lines.extend(
        f"| {item.name} | {item.category} | {item.status} | {item.duration_seconds:.3f} |"
        for item in results
    )
    lines.extend(["", "## Capability coverage", "", "| Capability | Status |", "|---|---|"])
    lines.extend(f"| `{row['id']}` | {row['status']} |" for row in manifest["actions"])
    lines.extend(["", "## Artifact coverage", "", "| Artifact | Status |", "|---|---|"])
    lines.extend(f"| `{row['id']}` | {row['status']} |" for row in manifest["artifact_types"])
    if manifest_findings:
        lines.extend(["", "## Manifest findings", ""])
        lines.extend(f"- {finding}" for finding in manifest_findings)
    lines.extend(["", "## External release gates", ""])
    lines.extend(f"- {gate}" for gate in manifest["external_release_gates"])
    if failed:
        lines.extend(["", "## Failure details", ""])
        for item in failed:
            lines.extend(
                [
                    f"### {item.name}",
                    "",
                    f"Reason: {item.reason}",
                    "",
                    "```text",
                    item.output_tail or "(no output)",
                    "```",
                    "",
                ]
            )
    return "\n".join(lines).rstrip() + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--profile", choices=("inventory", "quick", "full-local"), default="quick")
    parser.add_argument("--report-dir", type=Path, default=ROOT / "runtime" / "lifecycle")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--fail-fast", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    manifest = _load_manifest()
    manifest_findings = validate_manifest(manifest)
    report_directory = args.report_dir.resolve()
    report_directory.mkdir(parents=True, exist_ok=True)
    results: list[Result] = []
    stages = [] if args.profile == "inventory" else _base_stages()
    if args.profile == "full-local":
        stages.extend(_full_stages())
    for stage in stages:
        print(f"[{stage.category}] {stage.name}", flush=True)
        result = run_stage(stage, args.dry_run)
        results.append(result)
        print(f"  -> {result.status} ({result.duration_seconds:.3f}s)", flush=True)
        if result.status == "failed" and args.fail_fast:
            break
    if args.profile == "full-local" and not (
        args.fail_fast and any(item.status == "failed" for item in results)
    ):
        print("[resilience] authenticated-runtime-benchmark", flush=True)
        benchmark_result = run_runtime_benchmark(args.dry_run, report_directory)
        results.append(benchmark_result)
        print(
            f"  -> {benchmark_result.status} "
            f"({benchmark_result.duration_seconds:.3f}s)",
            flush=True,
        )
        if not (benchmark_result.status == "failed" and args.fail_fast):
            print("[resilience] backup-and-isolated-restore", flush=True)
            recovery_result = run_recovery_drill(args.dry_run)
            results.append(recovery_result)
            print(
                f"  -> {recovery_result.status} "
                f"({recovery_result.duration_seconds:.3f}s)",
                flush=True,
            )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "profile": args.profile,
        "dry_run": args.dry_run,
        "manifest_findings": manifest_findings,
        "results": [asdict(item) for item in results],
    }
    json_path = report_directory / f"engineering-lifecycle-{stamp}.json"
    markdown_path = report_directory / f"engineering-lifecycle-{stamp}.md"
    json_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    markdown_path.write_text(
        _render_report(manifest, args.profile, results, manifest_findings),
        encoding="utf-8",
    )
    print(f"JSON report: {json_path}")
    print(f"Markdown report: {markdown_path}")
    failed = any(item.status == "failed" for item in results)
    return 1 if failed or manifest_findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
