"""Run the normal scanner and OCR pipeline on 254 synthetic raster pages."""

import json
import statistics
import tempfile
from email.message import EmailMessage
from pathlib import Path

import pymupdf

from review_pipeline.extraction import process_pdf
from review_pipeline.intake import ingest
from review_pipeline.scanning import scan_delivery

PAGE_COUNT = 254
LABEL = "Synthetic document extraction capacity check for the standard OCR worker"


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        with pymupdf.open() as template, pymupdf.open() as document:
            reference = template.new_page(width=432, height=144)
            reference.insert_text((20, 45), LABEL, fontsize=11)
            reference.insert_text(
                (20, 70), "Independent benchmark image with readable data", fontsize=12
            )
            image = reference.get_pixmap(dpi=175).tobytes("png")
            xref = 0
            for _ in range(PAGE_COUNT):
                page = document.new_page(width=432, height=144)
                xref = page.insert_image(page.rect, stream=image, xref=xref)
            content = document.tobytes(garbage=4, deflate=True)
        mail = EmailMessage()
        mail["From"] = "fixture@example.test"
        mail["To"] = "reviewer@example.test"
        mail["Subject"] = "Synthetic volume verification"
        mail.set_content("Generated synthetic benchmark with repeated raster content.")
        mail.add_attachment(content, maintype="application", subtype="pdf", filename="raster.pdf")
        path = root / "benchmark.eml"
        path.write_bytes(mail.as_bytes())
        verdict = scan_delivery(ingest(path, root)["delivery_id"], root)
        assert verdict["status"] == "clean", verdict
        (scan,) = verdict["attempts"]

        head = process_pdf(scan["scan_id"], root, dpi=145, pages=[1, PAGE_COUNT])
        assert head["processed"] == 2 and head["status"] == "partial", head
        checkpoints = root / "extraction" / head["revision"]
        first_payload = (checkpoints / "000001.json").read_bytes()
        full = process_pdf(scan["scan_id"], root, dpi=145)
        assert full["processed"] == PAGE_COUNT and full["status"] == "complete", full
        assert full["revision"] == head["revision"]
        assert (checkpoints / "000001.json").read_bytes() == first_payload
        pages = [
            json.loads((checkpoints / f"{number:06}.json").read_bytes())
            for number in range(1, PAGE_COUNT + 1)
        ]
        assert [page["page"] for page in pages] == list(range(1, PAGE_COUNT + 1))
        assert all(
            any(LABEL.casefold() in unit["text"].casefold() for unit in page["units"])
            for page in pages
        )
        assert all(
            page["words"] and not any(word["source"] == "native" for word in page["words"])
            for page in pages
        )
        page_seconds = [page["elapsed_seconds"] for page in pages]
        print(
            json.dumps(
                {
                    "fixture": "synthetic_repeated_raster",
                    "pages": PAGE_COUNT,
                    "resumed_batch_seconds": full["elapsed_seconds"],
                    "median_seconds_per_page": round(statistics.median(page_seconds), 3),
                    "slowest_seconds_per_page": max(page_seconds),
                },
                sort_keys=True,
            )
        )


if __name__ == "__main__":
    main()
