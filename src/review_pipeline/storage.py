"""Immutable content and receipt storage."""

import hashlib
import json
import os
import tempfile
from pathlib import Path


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def publish_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staging:
        temp = Path(staging.name)
        try:
            staging.write(data)
            staging.flush()
            os.fsync(staging.fileno())
            staging.close()
            os.link(temp, path)
        finally:
            staging.close()
            temp.unlink(missing_ok=True)


def store_blob(path: Path, data: bytes, digest: str) -> None:
    if not path.exists():
        try:
            publish_bytes(path, data)
        except FileExistsError:
            # Another delivery published the same content-addressed path.
            pass
    with path.open("rb") as stored:
        if hashlib.file_digest(stored, "sha256").hexdigest() != digest:
            raise ValueError("stored source digest mismatch")


def json_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
