"""Immutable email intake and quarantine. This module never opens a PDF."""

from datetime import UTC, datetime
from email import policy
from email.parser import BytesParser
from pathlib import Path
from uuid import uuid4

from review_pipeline.storage import digest_bytes, json_bytes, publish_bytes, store_blob
from review_pipeline.threads import build_thread

MAX_EMAIL_BYTES = 128 * 1024 * 1024


def ingest(email_path: Path, root: Path) -> dict:
    """Store the source and quarantine attachments, then publish a delivery receipt."""
    with email_path.open("rb") as source:
        raw = source.read(MAX_EMAIL_BYTES + 1)
    if not raw or len(raw) > MAX_EMAIL_BYTES:
        raise ValueError("email is empty or exceeds the intake size limit")

    source_id = digest_bytes(raw)
    store_blob(root / "sources" / f"{source_id}.eml", raw, source_id)
    message = BytesParser(policy=policy.default).parsebytes(raw)
    if not message.keys():
        raise ValueError("email has no message headers")

    attachments = []
    bodies = {}
    for index, part in enumerate(message.walk()):
        if part.is_multipart():
            continue
        content_type = part.get_content_type()
        filename = part.get_filename()
        disposition = part.get_content_disposition()
        is_pdf = content_type == "application/pdf" or bool(
            filename and filename.lower().endswith(".pdf")
        )
        if is_pdf:
            content = part.get_payload(decode=True)
            if not content or part.defects:
                raise ValueError("PDF MIME part is empty or malformed")
            attachment_id = digest_bytes(content)
            store_blob(root / "quarantine" / f"{attachment_id}.bin", content, attachment_id)
            attachments.append(
                {
                    "part_index": index,
                    "attachment_id": attachment_id,
                    "bytes": len(content),
                    "filename": filename,
                    "content_type": content_type,
                    "state": "quarantined",
                }
            )
        elif disposition != "attachment" and content_type in {"text/plain", "text/html"}:
            bodies[id(part)] = {
                "part_index": index,
                "content_type": content_type,
                "text": part.get_content(),
            }

    delivery_id = uuid4().hex
    receipt = {
        "delivery_id": delivery_id,
        "source_id": source_id,
        "received_at": datetime.now(UTC).isoformat(),
        "attachment_count": len(attachments),
        "status": "quarantined" if attachments else "no_pdf",
    }
    metadata = {
        **receipt,
        "source_bytes": len(raw),
        "headers": [{"name": name, "value": str(value)} for name, value in message.items()],
        "bodies": list(bodies.values()),
        "thread": build_thread(message, bodies, source_id),
        "attachments": attachments,
    }
    publish_bytes(root / "deliveries" / f"{delivery_id}.json", json_bytes(metadata))
    return receipt
