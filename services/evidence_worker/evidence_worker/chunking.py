import hashlib
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from evidence_worker.models import ChunkDraft, SourceUnit


def _locator(units: list[SourceUnit]) -> dict[str, Any]:
    first = units[0].locator
    last = units[-1].locator
    locator: dict[str, Any] = {"kind": first.get("kind", "unknown")}
    for key, value in first.items():
        if key.endswith("_start") or key in {"page", "table"}:
            locator[key] = value
    for key, value in last.items():
        if key.endswith("_end") or key in {"page", "table"}:
            locator[key] = value
    if len(units) == 1:
        locator.update(first)
    text_line = 1
    segments: list[dict[str, Any]] = []
    for unit in units:
        line_count = max(1, len(unit.text.splitlines()))
        segments.append(
            {
                "text_line_start": text_line,
                "text_line_end": text_line + line_count - 1,
                **unit.locator,
            }
        )
        text_line += line_count
    locator["segments"] = segments
    return locator


def _split_oversized(unit: SourceUnit, maximum_chars: int) -> list[SourceUnit]:
    if len(unit.text) <= maximum_chars:
        return [unit]
    return [
        SourceUnit(
            text=unit.text[offset : offset + maximum_chars],
            locator={**unit.locator, "character_offset": offset},
        )
        for offset in range(0, len(unit.text), maximum_chars)
    ]


def chunk_units(
    units: list[SourceUnit],
    *,
    maximum_chars: int,
    artifact_version_public_id: str,
) -> list[ChunkDraft]:
    expanded = [part for unit in units for part in _split_oversized(unit, maximum_chars)]
    grouped: list[list[SourceUnit]] = []
    current: list[SourceUnit] = []
    current_size = 0
    for unit in expanded:
        separator_size = 1 if current else 0
        if current and current_size + separator_size + len(unit.text) > maximum_chars:
            grouped.append(current)
            current = []
            current_size = 0
        current.append(unit)
        current_size += (1 if current_size else 0) + len(unit.text)
    if current:
        grouped.append(current)

    chunks: list[ChunkDraft] = []
    for ordinal, group in enumerate(grouped):
        content = "\n".join(unit.text for unit in group)
        point_id = uuid5(NAMESPACE_URL, f"{artifact_version_public_id}:{ordinal}")
        chunks.append(
            ChunkDraft(
                id=uuid4(),
                public_id=f"chk_{uuid4().hex}",
                qdrant_point_id=point_id,
                ordinal=ordinal,
                content=content,
                content_sha256=hashlib.sha256(content.encode("utf-8")).digest(),
                source_locator=_locator(group),
            )
        )
    return chunks
