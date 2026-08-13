"""Run the extracted public contribution with the repository's local credentials."""

from __future__ import annotations

import sys
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = (
    ROOT
    / "submission-public"
    / "use-cases"
    / "Ashu2621"
    / "promotion-packet-builder"
)


def main() -> None:
    load_dotenv(ROOT / ".env")
    sys.path.insert(0, str(APP_DIR))
    uvicorn.run("app:app", host="127.0.0.1", port=8080, log_level="info")


if __name__ == "__main__":
    main()
