import argparse
import os
import re
from pathlib import Path

_EXCLUDED_PARTS = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "dist",
    "node_modules",
    "output",
    "logs",
    "runtime",
    ".data",
}
_EXCLUDED_NAMES = {".env"}
_TEXT_SUFFIXES = {
    "",
    ".css",
    ".html",
    ".ini",
    ".js",
    ".json",
    ".md",
    ".ps1",
    ".py",
    ".sql",
    ".toml",
    ".ts",
    ".tsx",
    ".xml",
    ".yaml",
    ".yml",
}
_PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "SuperDocs/OpenAI-style key": re.compile(r"\bsk_[A-Za-z0-9_-]{24,}\b"),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "GitHub token": re.compile(r"\bgh(?:p|o|u|s|r)_[A-Za-z0-9]{30,}\b"),
}


def _files(root: Path) -> list[Path]:
    files: list[Path] = []
    for current, directory_names, file_names in os.walk(root, followlinks=False):
        directory_names[:] = sorted(
            name
            for name in directory_names
            if name not in _EXCLUDED_PARTS and not (Path(current) / name).is_symlink()
        )
        for name in file_names:
            path = Path(current) / name
            if (
                name not in _EXCLUDED_NAMES
                and not path.is_symlink()
                and path.suffix.lower() in _TEXT_SUFFIXES
            ):
                files.append(path)
    return sorted(files, key=lambda path: str(path).casefold())


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fail if source-like files contain credential shapes."
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    root = args.root.resolve()
    findings: list[str] = []
    scanned = 0
    for path in _files(root):
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        scanned += 1
        for label, pattern in _PATTERNS.items():
            for match in pattern.finditer(content):
                line = content.count("\n", 0, match.start()) + 1
                findings.append(f"{path.relative_to(root)}:{line}: {label}")
    if findings:
        print("Credential-shaped values found outside ignored secret files:")
        print("\n".join(findings))
        raise SystemExit(1)
    print(f"Secret scan passed across {scanned} source-like files.")


if __name__ == "__main__":
    main()
