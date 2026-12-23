"""Scan quarantined attachment bytes with the local ClamAV executable."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from review_pipeline.storage import digest_bytes, json_bytes, publish_bytes

ATTACHMENT = "attachment.bin"
SCAN_POLICY = "project0-clamscan-v1"
SCAN_LIMITS = {
    "max_file_bytes": 128 * 1024 * 1024,
    "max_expanded_bytes": 512 * 1024 * 1024,
    "max_files": 100_000,
    "max_recursion": 25,
    "max_signature_age_days": 7,
    "timeout_seconds": 180,
}
_VERSION = re.compile(r"ClamAV (\S+)/(\d+)/([^\r\n]{1,100})")
_FOUND = re.compile(r"attachment\.bin: ([\w.-]{1,200}) FOUND", re.ASCII)


@dataclass(frozen=True)
class Result:
    verdict: str
    diagnostic: str
    engine_version: str | None = None
    signature_revision: int | None = None
    signature_date: str | None = None
    return_code: int | None = None
    detection: str | None = None


def _run(command: list[str], directory: Path, timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        cwd=directory,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=timeout,
    )


def _version(command: list[str], directory: Path) -> re.Match | None:
    response = _run([*command, "--version"], directory, 15)
    if response.returncode == 0 and not response.stderr.strip():
        return _VERSION.fullmatch(response.stdout.strip())
    return None


def _clamav(content: bytes, root: Path) -> Result:
    executable = shutil.which("clamscan")
    if not executable:
        return Result("held", "scanner_unavailable")
    command = [str(Path(executable).resolve())]
    if database := os.environ.get("PROJECT0_CLAMAV_DATABASE"):
        command.append(f"--database={Path(database).resolve()}")
    scratch = root / "scanner-scratch"
    scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        snapshot = Path(directory)
        try:
            version = _version(command, snapshot)
            if version is None:
                return Result("held", "scanner_database_unverified")
            publish_bytes(snapshot / ATTACHMENT, content)
            response = _run(
                [
                    *command,
                    "--no-summary",
                    "--stdout",
                    "--scan-pdf=yes",
                    "--alert-exceeds-max=yes",
                    "--alert-encrypted=yes",
                    "--disable-cache",
                    "--max-scantime=0",
                    f"--max-filesize={SCAN_LIMITS['max_file_bytes']}",
                    f"--max-scansize={SCAN_LIMITS['max_expanded_bytes']}",
                    f"--max-files={SCAN_LIMITS['max_files']}",
                    f"--max-recursion={SCAN_LIMITS['max_recursion']}",
                    f"--fail-if-cvd-older-than={SCAN_LIMITS['max_signature_age_days']}",
                    ATTACHMENT,
                ],
                snapshot,
                SCAN_LIMITS["timeout_seconds"],
            )
            meta = {
                "engine_version": version[1],
                "signature_revision": int(version[2]),
                "signature_date": version[3],
                "return_code": response.returncode,
            }
            result = response.stdout.strip()
            detection = _FOUND.fullmatch(result)
            if response.returncode == 1 and detection:
                return Result("held", "scanner_alert", detection=detection[1], **meta)
            if response.returncode != 0:
                return Result("held", "scanner_error", **meta)
            if response.stderr.strip() or result != f"{ATTACHMENT}: OK":
                return Result("held", "scanner_response_unverified", **meta)
            confirmed = _version(command, snapshot)
            if confirmed is None or confirmed.groups() != version.groups():
                return Result("held", "scanner_database_changed", **meta)
            return Result("clean", "scan_completed", **meta)
        except subprocess.TimeoutExpired:
            return Result("held", "scanner_timeout")
        except OSError:
            return Result("held", "scanner_io_error")


def _validate_id(value: str, length: int) -> None:
    if not re.fullmatch(f"[0-9a-f]{{{length}}}", value):
        raise ValueError("invalid record identifier")


def _verified_content(root: Path, attachment_id: str, length: int) -> bytes:
    _validate_id(attachment_id, 64)
    if not 0 < length <= SCAN_LIMITS["max_file_bytes"]:
        raise ValueError("attachment size outside scan limits")
    with (root / "quarantine" / f"{attachment_id}.bin").open("rb") as source:
        content = source.read(length + 1)
    if len(content) != length or digest_bytes(content) != attachment_id:
        raise ValueError("quarantine bytes do not match the receipt")
    return content


def scan_delivery(delivery_id: str, root: Path) -> dict:
    """Record a scan attempt for every attachment in a delivery."""
    _validate_id(delivery_id, 32)
    delivery = json.loads((root / "deliveries" / f"{delivery_id}.json").read_bytes())
    if delivery["delivery_id"] != delivery_id:
        raise ValueError("delivery identity mismatch")
    attempts = []
    # Identical MIME parts share the same quarantine blob and scan attempt.
    for attachment_id, length in {
        part["attachment_id"]: part["bytes"] for part in delivery["attachments"]
    }.items():
        started = datetime.now(UTC).isoformat()
        try:
            content = _verified_content(root, attachment_id, length)
        except (OSError, ValueError):
            result = Result("held", "quarantine_verification_failed")
        else:
            result = _clamav(content, root)
        scan_id = uuid4().hex
        receipt = {
            "scan_id": scan_id,
            "delivery_id": delivery_id,
            "attachment_id": attachment_id,
            "bytes": length,
            "engine": "clamscan",
            "policy": SCAN_POLICY,
            "limits": SCAN_LIMITS,
            "started_at": started,
            "finished_at": datetime.now(UTC).isoformat(),
            **asdict(result),
        }
        publish_bytes(root / "scans" / f"{scan_id}.json", json_bytes(receipt))
        attempts.append(receipt)
    status = "no_pdf"
    if attempts:
        status = "clean" if all(item["verdict"] == "clean" for item in attempts) else "held"
    return {"delivery_id": delivery_id, "status": status, "attempts": attempts}


def read_cleared_attachment(scan_id: str, root: Path) -> bytes:
    """Return the digest-verified bytes for a successful supported scan attempt."""
    _validate_id(scan_id, 32)
    receipt = json.loads((root / "scans" / f"{scan_id}.json").read_bytes())
    if (
        receipt.get("scan_id") != scan_id
        or receipt.get("engine") != "clamscan"
        or receipt.get("policy") != SCAN_POLICY
        or receipt.get("verdict") != "clean"
        or receipt.get("diagnostic") != "scan_completed"
        or receipt.get("return_code") != 0
        or not receipt.get("engine_version")
        or not receipt.get("signature_revision")
    ):
        raise ValueError("attachment has no verified clean scan")
    return _verified_content(root, receipt["attachment_id"], receipt["bytes"])
