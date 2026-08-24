import argparse
import asyncio
import json
import statistics
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx


def _write_report(output: Path, rendered: str) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(rendered + "\n", encoding="utf-8")


async def _request(
    client: httpx.AsyncClient,
    path: str,
    semaphore: asyncio.Semaphore,
) -> tuple[int, float]:
    async with semaphore:
        started = time.perf_counter()
        response = await client.get(path)
        return response.status_code, (time.perf_counter() - started) * 1_000


async def run(
    base_url: str,
    requests: int,
    concurrency: int,
    p95_limit_ms: float,
    path: str | None,
    persona: str | None,
    output: Path | None,
) -> None:
    semaphore = asyncio.Semaphore(concurrency)
    timeout = httpx.Timeout(5.0, connect=2.0)
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(base_url=base_url, timeout=timeout, limits=limits) as client:
        if persona is not None:
            login = await client.post("/auth/demo/session", json={"persona": persona})
            login.raise_for_status()
        for _ in range(10):
            response = await client.get(path or "/health")
            response.raise_for_status()
        started = time.perf_counter()
        results = await asyncio.gather(
            *(
                _request(
                    client,
                    path or ("/readiness" if index % 10 == 0 else "/health"),
                    semaphore,
                )
                for index in range(requests)
            ),
            return_exceptions=True,
        )
        elapsed = time.perf_counter() - started

    failures = [str(result) for result in results if isinstance(result, BaseException)]
    completed = [result for result in results if not isinstance(result, BaseException)]
    statuses = Counter(status for status, _ in completed)
    durations = sorted(duration for _, duration in completed)

    def percentile(percent: float) -> float:
        index = max(0, min(len(durations) - 1, round(len(durations) * percent) - 1))
        return durations[index] if durations else float("inf")

    p95 = percentile(0.95)
    report: dict[str, Any] = {
        "request_path": path or "90% /health, 10% /readiness",
        "authenticated_persona": persona,
        "requests": requests,
        "concurrency": concurrency,
        "status_counts": dict(sorted(statuses.items())),
        "transport_failures": len(failures),
        "duration_seconds": round(elapsed, 3),
        "throughput_rps": round(len(completed) / elapsed, 2),
        "latency_ms": {
            "min": round(min(durations), 2) if durations else None,
            "median": round(statistics.median(durations), 2) if durations else None,
            "mean": round(statistics.fmean(durations), 2) if durations else None,
            "p95": round(p95, 2),
            "p99": round(percentile(0.99), 2),
            "max": round(max(durations), 2) if durations else None,
            "sample_stdev": (
                round(statistics.stdev(durations), 2) if len(durations) > 1 else 0.0
            ),
        },
        "acceptance": {"p95_limit_ms": p95_limit_ms, "passed": False},
    }
    passed = not failures and statuses == {200: requests} and p95 <= p95_limit_ms
    report["acceptance"]["passed"] = passed
    rendered = json.dumps(report, indent=2, sort_keys=True)
    print(rendered)
    if output is not None:
        _write_report(output, rendered)
    if not passed:
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Bounded local health/readiness load acceptance.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--requests", type=int, default=500)
    parser.add_argument("--concurrency", type=int, default=25)
    parser.add_argument("--p95-limit-ms", type=float, default=750)
    parser.add_argument(
        "--path",
        help="GET path relative to --base-url; default mixes health and readiness checks",
    )
    parser.add_argument(
        "--persona",
        choices=("employee", "reviewer"),
        help="Start a local demo session before exercising an authenticated path",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.requests <= 10_000 or not 1 <= args.concurrency <= 200:
        raise SystemExit("requests must be 1-10000 and concurrency must be 1-200")
    asyncio.run(
        run(
            args.base_url.rstrip("/"),
            args.requests,
            args.concurrency,
            args.p95_limit_ms,
            args.path,
            args.persona,
            args.output,
        )
    )


if __name__ == "__main__":
    main()
