import hashlib
import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from pydantic import BaseModel, ConfigDict

from agent_orchestrator.models import DocumentInput, RulePack
from agent_orchestrator.runtime import AgentWorkflow
from agent_orchestrator.state import CommittedClaim

_SUPPORTED = {".txt", ".md", ".csv", ".html", ".htm"}
_MAX_WATCHED_FILES = 1_000
_MAX_WATCHED_FILE_BYTES = 2_000_000
_STALE_LOCK_SECONDS = 300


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
    candidates = [path for path in sorted(resolved.rglob("*")) if path.is_file()]
    if len(candidates) > _MAX_WATCHED_FILES:
        raise ValueError(f"Watched location exceeds {_MAX_WATCHED_FILES} files")
    for path in candidates:
        if not path.is_file() or path.suffix.lower() not in _SUPPORTED:
            continue
        if path.is_symlink():
            raise ValueError(f"Symbolic links are not accepted: {path.name}")
        if path.stat().st_size > _MAX_WATCHED_FILE_BYTES:
            raise ValueError(f"Watched file exceeds {_MAX_WATCHED_FILE_BYTES} bytes: {path.name}")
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


class WatchedLocationRunner:
    """Turn filesystem deltas into focused, human-gated incremental agent runs."""

    def __init__(
        self,
        *,
        root: Path,
        journal: Path,
        workflow: AgentWorkflow,
        rule_pack: RulePack,
    ) -> None:
        self._root = root
        self._journal_path = journal
        self._workflow = workflow
        self._rule_pack = rule_pack
        self._journal = self._load_journal()
        self._pending = cast(
            dict[str, dict[str, object]], self._journal.get("pending", {})
        )

    def _load_journal(self) -> dict[str, Any]:
        if not self._journal_path.exists():
            return {"manifest": {}, "claims": [], "updates": [], "pending": {}}
        payload = json.loads(self._journal_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Watched-location journal must contain a JSON object")
        return payload

    @contextmanager
    def _exclusive_journal(self) -> Iterator[None]:
        lock_path = self._journal_path.with_suffix(self._journal_path.suffix + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as error:
            age = time.time() - lock_path.stat().st_mtime
            if age > _STALE_LOCK_SECONDS:
                raise RuntimeError(
                    f"Stale watched-location lock requires operator review: {lock_path}"
                ) from error
            raise RuntimeError("Another watched-location runner owns the journal") from error
        try:
            os.write(descriptor, f"pid={os.getpid()}\n".encode())
            os.close(descriptor)
            yield
        finally:
            with suppress(OSError):
                os.close(descriptor)
            lock_path.unlink(missing_ok=True)

    def _reload(self) -> None:
        self._journal = self._load_journal()
        self._pending = cast(
            dict[str, dict[str, object]], self._journal.get("pending", {})
        )

    def _save_journal(self) -> None:
        self._journal_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._journal_path.with_suffix(self._journal_path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self._journal, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self._journal_path)

    def poll_once(self, *, run_id: str) -> dict[str, object]:
        with self._exclusive_journal():
            self._reload()
            if self._pending:
                return {
                    "status": "PENDING_HUMAN_GATE",
                    "pending_run_ids": sorted(self._pending),
                }
            manifest = cast(dict[str, str], self._journal.get("manifest", {}))
            delta = scan_watched_location(self._root, manifest)
            changed_documents = [*delta.added, *delta.changed]
            changed_ids = [document.id for document in changed_documents] + list(
                delta.deleted_ids
            )
            if not changed_ids:
                return {"status": "NO_CHANGES", "run_id": run_id}
            previous = cast(list[CommittedClaim], self._journal.get("claims", []))
            preserved: list[CommittedClaim] = []
            superseded: list[CommittedClaim] = []
            for claim in previous:
                sources = {citation["document_id"] for citation in claim["citations"]}
                if sources.isdisjoint(changed_ids):
                    copy = dict(claim)
                    copy["preserved"] = True
                    preserved.append(cast(CommittedClaim, copy))
                else:
                    superseded.append(claim)
            self._pending[run_id] = {
                "manifest": delta.manifest,
                "changed_document_ids": changed_ids,
            }
            self._journal["pending"] = self._pending
            # Persist the delta before entering the workflow so a process killed at
            # any later checkpoint can finalize the watched-location journal.
            self._save_journal()
        return self._workflow.start(
            run_id=run_id,
            documents=changed_documents,
            rule_pack=self._rule_pack,
            changed_document_ids=changed_ids,
            preserved_claims=preserved,
            superseded_claims=superseded,
        )

    def resume(self, *, run_id: str, decision: object) -> dict[str, object]:
        with self._exclusive_journal():
            self._reload()
            if run_id not in self._pending:
                raise ValueError("No watched-location delta is pending for this run")
            result = self._workflow.resume(run_id=run_id, decision=decision)
            if result.get("status") != "COMPLETE":
                return result
            pending = self._pending.pop(run_id)
            self._journal["pending"] = self._pending
            self._journal["manifest"] = pending["manifest"]
            self._journal["claims"] = result.get("committed_claims", [])
            updates = cast(list[dict[str, object]], self._journal.setdefault("updates", []))
            updates.append(
                {
                    "run_id": run_id,
                    "committed_at": datetime.now(UTC).isoformat(),
                    "result_hash": result.get("result_hash", ""),
                    "change_manifest": result.get("change_manifest", {}),
                }
            )
            self._save_journal()
            return result
