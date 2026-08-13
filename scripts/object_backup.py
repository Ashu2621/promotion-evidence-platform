import argparse
import hashlib
import json
import re
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

from minio import Minio
from promotion_gateway.config import Settings, get_settings

_DRILL_BUCKET = re.compile(r"^promotion-drill-[a-f0-9]{16}$")
_BACKUP_FILE = re.compile(r"^[a-f0-9]{64}\.blob$")


def _client(settings: Settings) -> Minio:
    endpoint = urlparse(settings.minio_endpoint)
    if endpoint.scheme not in {"http", "https"} or not endpoint.netloc:
        raise ValueError("MINIO_ENDPOINT must be an HTTP(S) URL")
    return Minio(
        endpoint.netloc,
        access_key=settings.minio_access_key.get_secret_value(),
        secret_key=settings.minio_secret_key.get_secret_value(),
        secure=endpoint.scheme == "https",
    )


def _backup_path(root: Path, filename: str) -> Path:
    if not _BACKUP_FILE.fullmatch(filename):
        raise ValueError("Backup filename is invalid")
    target = (root / filename).resolve()
    resolved_root = root.resolve()
    if resolved_root not in target.parents:
        raise ValueError("Object name escapes the backup root")
    return target


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def backup(destination: Path) -> None:
    settings = get_settings()
    client = _client(settings)
    object_root = destination.resolve() / "objects"
    object_root.mkdir(parents=True, exist_ok=False)
    entries: list[dict[str, Any]] = []
    for item in client.list_objects(settings.minio_bucket, recursive=True):
        if item.object_name is None:
            continue
        backup_file = f"{hashlib.sha256(item.object_name.encode('utf-8')).hexdigest()}.blob"
        target = _backup_path(object_root, backup_file)
        client.fget_object(settings.minio_bucket, item.object_name, str(target))
        entries.append(
            {
                "object_name": item.object_name,
                "backup_file": backup_file,
                "size": target.stat().st_size,
                "sha256": _digest(target),
            }
        )
    manifest = {
        "schema_version": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "source_bucket": settings.minio_bucket,
        "object_count": len(entries),
        "objects": sorted(entries, key=lambda entry: str(entry["object_name"])),
    }
    (destination / "object-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    print(f"Backed up and hashed {len(entries)} objects.")


def _read_manifest(source: Path) -> dict[str, Any]:
    manifest = json.loads((source / "object-manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("Object backup manifest is invalid")
    typed = cast(dict[str, Any], manifest)
    if typed.get("schema_version") != 1 or not isinstance(typed.get("objects"), list):
        raise ValueError("Object backup manifest is invalid")
    return typed


def verify(source: Path) -> dict[str, Any]:
    manifest = _read_manifest(source)
    objects = manifest["objects"]
    for entry in objects:
        path = _backup_path(source / "objects", str(entry["backup_file"]))
        if not path.is_file() or path.stat().st_size != int(entry["size"]):
            raise ValueError(f"Object backup size mismatch: {entry['object_name']}")
        if _digest(path) != entry["sha256"]:
            raise ValueError(f"Object backup hash mismatch: {entry['object_name']}")
    print(f"Verified {len(objects)} object backup hashes.")
    return manifest


def drill(source: Path) -> None:
    settings = get_settings()
    manifest = verify(source)
    client = _client(settings)
    bucket = f"promotion-drill-{secrets.token_hex(8)}"
    if not _DRILL_BUCKET.fullmatch(bucket):
        raise RuntimeError("Generated drill bucket failed its safety invariant")
    client.make_bucket(bucket)
    uploaded: list[str] = []
    try:
        for entry in manifest["objects"]:
            name = str(entry["object_name"])
            path = _backup_path(source / "objects", str(entry["backup_file"]))
            client.fput_object(bucket, name, str(path))
            uploaded.append(name)
        for entry in manifest["objects"]:
            name = str(entry["object_name"])
            response = client.get_object(bucket, name)
            try:
                digest = hashlib.sha256(response.read()).hexdigest()
            finally:
                response.close()
                response.release_conn()
            if digest != entry["sha256"]:
                raise ValueError(f"Restored object hash mismatch: {name}")
        print(f"Object restore drill passed for {len(uploaded)} objects.")
    finally:
        if not _DRILL_BUCKET.fullmatch(bucket):
            raise RuntimeError("Refusing cleanup outside the generated drill bucket")
        for name in uploaded:
            client.remove_object(bucket, name)
        client.remove_bucket(bucket)


def main() -> None:
    parser = argparse.ArgumentParser(description="Backup and restore-drill private object data.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("backup", "verify", "drill"):
        child = subparsers.add_parser(command)
        child.add_argument("--path", type=Path, required=True)
    args = parser.parse_args()
    path = args.path.resolve()
    if args.command == "backup":
        path.mkdir(parents=True, exist_ok=False)
        backup(path)
    elif args.command == "verify":
        verify(path)
    else:
        drill(path)


if __name__ == "__main__":
    main()
