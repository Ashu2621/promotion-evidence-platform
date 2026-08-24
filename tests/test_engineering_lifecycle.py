from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from scripts.engineering_lifecycle import (
    MANIFEST,
    Stage,
    run_stage,
    validate_manifest,
)


def _manifest() -> dict[str, Any]:
    with MANIFEST.open(encoding="utf-8") as handle:
        loaded = json.load(handle)
    assert isinstance(loaded, dict)
    return loaded


def test_lifecycle_manifest_has_complete_and_evidenced_coverage() -> None:
    assert validate_manifest(_manifest()) == []


def test_stage_retries_only_matching_transient_failure(tmp_path: Path) -> None:
    marker = tmp_path / "attempted"
    code = (
        "from pathlib import Path; import sys; "
        f"p=Path({str(marker)!r}); "
        "first=not p.exists(); p.write_text('done'); "
        "print('no such host' if first else 'recovered'); sys.exit(1 if first else 0)"
    )
    stage = Stage(
        "transient",
        "test",
        (sys.executable, "-c", code),
        tmp_path,
        max_attempts=2,
        retry_on=("no such host",),
    )
    result = run_stage(stage, dry_run=False)
    assert result.status == "passed"
    assert "attempt 2/2" in result.output_tail
