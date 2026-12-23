"""Census, render and extract pages from a cleared PDF."""

import csv
import hashlib
import io
import json
import math
import re
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from review_pipeline.layout import reconstruct_layout
from review_pipeline.scanning import read_cleared_attachment
from review_pipeline.storage import digest_bytes, json_bytes, publish_bytes, store_blob

EXTRACTOR = "project0-pages-v5"
MAX_PIXELS = 30_000_000


def _tool(executable: str) -> str:
    path = shutil.which(executable)
    if not path:
        raise RuntimeError(f"{executable}_unavailable")
    return str(Path(path).resolve())


def _call(args: list[str], *, data: bytes | None = None, timeout: int = 45) -> bytes:
    result = subprocess.run(args, input=data, capture_output=True, check=False, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(f"{Path(args[0]).stem}_failed")
    return result.stdout


def _qpdf_census(qpdf: str, content: bytes) -> int:
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "attachment.pdf"
        path.write_bytes(content)
        count = int(_call([qpdf, "--show-npages", str(path)]).strip())
    if count < 1:
        raise ValueError("PDF page census is empty")
    return count


def _rect(points) -> list[float]:
    return [round(float(value), 3) for value in points]


def _overlap(left: list, right: list) -> float:
    area = max(0, min(left[2], right[2]) - max(left[0], right[0])) * max(
        0, min(left[3], right[3]) - max(left[1], right[1])
    )
    denominator = max(0, (left[2] - left[0]) * (left[3] - left[1]))
    return area / denominator if denominator else 0


def _native_words(page, rect) -> list[dict]:
    return [
        {
            "bbox": _rect(row[:4]),
            "layout_bbox": _rect(rect(row[:4]) * page.rotation_matrix),
            "text": row[4],
            "line": list(row[5:7]),
            "source": "native",
            "confidence": None,
        }
        for row in page.get_text("words", sort=False)
    ]


def _render(page, dpi: int) -> tuple:
    scale = dpi / 72
    if math.ceil(page.rect.width * scale) * math.ceil(page.rect.height * scale) > MAX_PIXELS:
        raise ValueError("page render exceeds configured pixel budget")
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    return pix, pix.tobytes("png")


def _ocr(page, dpi: int, pymupdf, tesseract: str, language: str) -> tuple[list[dict], int]:
    original_rotation = page.rotation
    best = []
    best_score = -1.0
    chosen_rotation = original_rotation
    try:
        for turn in (0, 90, 270, 180):
            page.set_rotation((original_rotation + turn) % 360)
            pix, image = _render(page, dpi)
            raw = _call(
                [tesseract, "stdin", "stdout", "-l", language, "--psm", "11", "tsv"],
                data=image,
                timeout=90,
            )
            rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), delimiter="\t")
            words = []
            scale = 72 / dpi
            for row in rows:
                text = (row.get("text") or "").strip()
                if row.get("level") != "5" or not text:
                    continue
                confidence = float(row["conf"])
                if not 0 <= confidence <= 100:
                    continue
                left = int(row["left"]) + pix.x
                top = int(row["top"]) + pix.y
                right = left + int(row["width"])
                bottom = top + int(row["height"])
                layout_box = pymupdf.Rect(left * scale, top * scale, right * scale, bottom * scale)
                bbox = layout_box * page.derotation_matrix
                words.append(
                    {
                        "bbox": _rect(bbox),
                        "layout_bbox": _rect(layout_box),
                        "text": text,
                        "line": [int(row["block_num"]), int(row["par_num"]), int(row["line_num"])],
                        "source": "ocr",
                        "confidence": confidence,
                    }
                )
            score = sum(max(0, word["confidence"] - 45) for word in words)
            if score > best_score:
                best = words
                best_score = score
                chosen_rotation = page.rotation
            if turn == 0 and len(words) >= 8 and score / len(words) >= 38:
                break
    finally:
        page.set_rotation(original_rotation)
    return best, chosen_rotation


def _lines(words: list[dict]) -> list[dict]:
    groups = {}
    for word in words:
        groups.setdefault((word["source"], *word["line"]), []).append(word)
    records = []
    for group in groups.values():
        boxes = [item["bbox"] for item in group]
        records.append(
            {
                "kind": "line",
                "text": " ".join(item["text"] for item in group),
                "bbox": [
                    min(item[0] for item in boxes),
                    min(item[1] for item in boxes),
                    max(item[2] for item in boxes),
                    max(item[3] for item in boxes),
                ],
                "source": group[0]["source"],
            }
        )
    records.sort(key=lambda item: (item["bbox"][1], item["bbox"][0]))
    return records


def _tables(page) -> tuple[list[dict], bool]:
    rows = []
    try:
        for table in page.find_tables().tables:
            header = [str(name or "") for name in table.header.names]
            for index, (values, row) in enumerate(zip(table.extract(), table.rows, strict=True)):
                cells = [
                    {
                        "column": column,
                        "header": header[column] if column < len(header) else "",
                        "text": value,
                        "bbox": _rect(box) if box is not None else None,
                    }
                    for column, (value, box) in enumerate(zip(values, row.cells, strict=True))
                ]
                rows.append(
                    {
                        "kind": "table_row",
                        "row": index,
                        "text": " | ".join(
                            f"{cell['header']}: {cell['text']}"
                            if cell["header"]
                            else str(cell["text"] or "")
                            for cell in cells
                        ),
                        "cells": cells,
                        "bbox": _rect(row.bbox),
                        "source": "native",
                    }
                )
    except (RuntimeError, ValueError):
        return rows, False
    return rows, True


def _page_record(pdf, number: int, settings: dict, pymupdf, tesseract: str | None, root: Path):
    page = pdf[number - 1]
    started = perf_counter()
    _, image = _render(page, settings["dpi"])
    words = _native_words(page, pymupdf.Rect)
    native_words = list(words)
    image_regions = page.get_image_info()
    rotated = page.rotation
    flags = []
    if not words or image_regions:
        if not tesseract:
            raise RuntimeError("tesseract_unavailable")
        recognized, rotated = _ocr(page, settings["dpi"], pymupdf, tesseract, settings["language"])
        words.extend(
            word
            for word in recognized
            if not any(
                original["source"] == "native" and _overlap(word["bbox"], original["bbox"]) >= 0.5
                for original in native_words
            )
        )
        if not words:
            flags.append("no_readable_words")
        if image_regions:
            flags.append("visual_structure_requires_review")
    units = _lines(words)
    if native_words:
        tables, complete = _tables(page)
        units.extend(tables)
        if not complete:
            flags.append("native_table_detection_incomplete")
    # Keep visual candidates separate from native table rows and raw OCR evidence.
    ocr_words = [word for word in words if word["source"] == "ocr"]
    if ocr_words:
        candidates, layout_flags = reconstruct_layout(ocr_words, page=number)
        units.extend(candidates)
        flags.extend(layout_flags)
    if native_words:
        native_candidates, native_flags = reconstruct_layout(native_words, page=number)
        units.extend(unit for unit in native_candidates if unit["kind"].startswith("figure_"))
        flags.extend(flag for flag in native_flags if flag.startswith("figure_"))
    flags = sorted(set(flags))
    image_digest = digest_bytes(image)
    store_blob(root / "renders" / f"{image_digest}.png", image, image_digest)
    return {
        "page": number,
        "printed_label": page.get_label(),
        "width": round(page.cropbox.width, 3),
        "height": round(page.cropbox.height, 3),
        "rotation": page.rotation,
        "ocr_rotation": rotated,
        "render_sha256": image_digest,
        "words": words,
        "units": units,
        "review_flags": flags,
        "elapsed_seconds": round(perf_counter() - started, 3),
    }


def process_pdf(
    scan_id: str,
    root: Path,
    *,
    dpi: int = 200,
    language: str = "eng",
    pages: list[int] | None = None,
) -> dict:
    """Process cleared bytes only. Partial runs can be resumed by processing again."""
    if not 72 <= dpi <= 400 or not re.fullmatch(r"[a-z][a-z0-9_+]{1,35}", language):
        raise ValueError("invalid DPI or OCR language")
    content = read_cleared_attachment(scan_id, root)
    try:
        import pymupdf
    except ImportError as error:
        raise RuntimeError("pymupdf_unavailable") from error

    started = perf_counter()
    qpdf = _tool("qpdf")
    ocr_tool = str(Path(p).resolve()) if (p := shutil.which("tesseract")) else None
    settings = {
        "extractor": EXTRACTOR,
        "pymupdf": pymupdf.VersionBind,
        "qpdf": _call([qpdf, "--version"]).decode("utf-8").splitlines()[0],
        "tesseract": (
            _call([ocr_tool, "--version"]).decode("utf-8").splitlines()[0] if ocr_tool else None
        ),
        "dpi": dpi,
        "language": language,
    }
    source_id = digest_bytes(content)
    revision = digest_bytes(json_bytes({"source_id": source_id, **settings}))
    expected_count = _qpdf_census(qpdf, content)
    checkpoints = root / "extraction" / revision
    failures = []
    with pymupdf.open(stream=content, filetype="pdf") as pdf:
        if not pdf.is_pdf or pdf.needs_pass or pdf.page_count != expected_count or pdf.is_repaired:
            raise ValueError("PDF census, encryption or integrity check failed")
        selection = sorted(set(pages if pages is not None else range(1, expected_count + 1)))
        if not selection or selection[0] < 1 or selection[-1] > expected_count:
            raise ValueError("requested page is out of range")
        for number in selection:
            checkpoint = checkpoints / f"{number:06}.json"
            if checkpoint.exists():
                continue
            try:
                record = _page_record(pdf, number, settings, pymupdf, ocr_tool, root)
                try:
                    publish_bytes(checkpoint, json_bytes(record))
                except FileExistsError:
                    pass  # A concurrent attempt published a complete page.
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
                failures.append({"page": number, "reason": type(error).__name__})

    counts = {"processed": 0, "pages_requiring_review": 0, "evidence_units": 0}
    for number in range(1, expected_count + 1):
        checkpoint = checkpoints / f"{number:06}.json"
        if not checkpoint.is_file():
            continue
        record = json.loads(checkpoint.read_bytes())
        if record.get("page") != number:
            raise ValueError("page checkpoint identity mismatch")
        with (root / "renders" / f"{record['render_sha256']}.png").open("rb") as render:
            if hashlib.file_digest(render, "sha256").hexdigest() != record["render_sha256"]:
                raise ValueError("page render digest mismatch")
        counts["processed"] += 1
        counts["pages_requiring_review"] += bool(record["review_flags"])
        counts["evidence_units"] += len(record["units"])

    run_id = uuid4().hex
    result = {
        "kind": "extraction",
        "run_id": run_id,
        "scan_id": scan_id,
        "source_id": source_id,
        "revision": revision,
        "status": "complete" if counts["processed"] == expected_count else "partial",
        "expected_pages": expected_count,
        "selected_pages": selection,
        "failed_pages": failures,
        "settings": settings,
        "finished_at": datetime.now(UTC).isoformat(),
        "elapsed_seconds": round(perf_counter() - started, 3),
        **counts,
    }
    publish_bytes(root / "runs" / f"{run_id}.json", json_bytes(result))
    return result
