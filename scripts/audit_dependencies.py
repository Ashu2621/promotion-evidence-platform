import json

# Invocation below uses this exact interpreter and module with generated paths, never a shell.
import subprocess  # nosec B404
import sys
import tempfile
from importlib.metadata import distributions
from pathlib import Path

_LOCAL_PACKAGE = "promotion-evidence-platform"


def main() -> None:
    requirements = sorted(
        {
            f"{distribution.metadata['Name']}=={distribution.version}"
            for distribution in distributions()
            if distribution.metadata.get("Name")
            and distribution.metadata["Name"].lower() != _LOCAL_PACKAGE
        },
        key=str.casefold,
    )
    with tempfile.TemporaryDirectory(prefix="promotion-audit-") as temporary:
        requirements_path = Path(temporary) / "requirements.txt"
        report_path = Path(temporary) / "audit.json"
        requirements_path.write_text("\n".join(requirements) + "\n", encoding="utf-8")
        # Every argv element is constant or a path inside the generated temporary directory.
        completed = subprocess.run(  # nosec B603
            [
                sys.executable,
                "-m",
                "pip_audit",
                "--strict",
                "--no-deps",
                "--disable-pip",
                "--format=json",
                f"--requirement={requirements_path}",
                f"--output={report_path}",
            ],
            check=False,
        )
        report = json.loads(report_path.read_text(encoding="utf-8"))
        vulnerabilities = sum(len(item.get("vulns", [])) for item in report["dependencies"])
        print(
            f"Audited {len(report['dependencies'])} installed third-party distributions; "
            f"vulnerabilities={vulnerabilities}."
        )
        if completed.returncode != 0 or vulnerabilities:
            raise SystemExit(completed.returncode or 1)


if __name__ == "__main__":
    main()
