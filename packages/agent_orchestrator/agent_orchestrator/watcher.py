import hashlib
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from agent_orchestrator.models import DocumentInput

_SUPPORTED = {".txt", ".md", ".csv", ".html", ".htm"}


class CorpusDelta(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    added: tuple[DocumentInput, ...]
    changed: tuple[DocumentInput, ...]
    deleted_ids: tuple[str, ...]
    manifest: dict[str, str]


def scan_watched_location(root: Path, previous: dict[str, str] | None = None) -> CorpusDelta:
    resolved = root.resolve(strict=True)
    if not resolved.is_dir():
        raise ValueError("Watched location must be a directory")
    prior = dict(previous or {})
    manifest: dict[str, str] = {}
    added: list[DocumentInput] = []
    changed: list[DocumentInput] = []
    for path in sorted(resolved.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in _SUPPORTED:
            continue
        relative = path.relative_to(resolved).as_posix()
        content = path.read_text(encoding="utf-8")
        digest = hashlib.sha256(content.encode()).hexdigest()
        document_id = "doc_" + hashlib.sha256(relative.encode()).hexdigest()[:20]
        manifest[document_id] = digest
        document = DocumentInput(
            id=document_id,
            filename=relative,
            content=content,
            sha256=digest,
        )
        if document_id not in prior:
            added.append(document)
        elif prior[document_id] != digest:
            changed.append(document)
    deleted = tuple(sorted(set(prior) - set(manifest)))
    return CorpusDelta(
        added=tuple(added),
        changed=tuple(changed),
        deleted_ids=deleted,
        manifest=manifest,
    )

