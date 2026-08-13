"""Verify that the standalone submission returns a structurally valid DOCX."""

from __future__ import annotations

import argparse
import io
import json
import zipfile

import httpx


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("session_id")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    args = parser.parse_args()
    response = httpx.post(
        f"{args.base_url.rstrip('/')}/api/export",
        json={"session_id": args.session_id, "format": "docx"},
        timeout=90,
    )
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        entries = set(archive.namelist())
        document_xml = archive.read("word/document.xml")
    required = {"[Content_Types].xml", "word/document.xml"}
    if not required.issubset(entries) or b"Promotion Evidence" not in document_xml:
        raise SystemExit("export verification failed")
    print(
        json.dumps(
            {
                "verified": True,
                "format": "docx",
                "bytes": len(response.content),
                "required_entries": sorted(required),
                "promotion_evidence_present": True,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
