"""Live runtime checks using generated synthetic material only."""

import subprocess
import tempfile
from email.message import EmailMessage
from pathlib import Path

import psycopg
import pymupdf

from review_pipeline.answering import ask
from review_pipeline.catalog import reconcile
from review_pipeline.extraction import process_pdf
from review_pipeline.intake import ingest
from review_pipeline.pipeline import demo
from review_pipeline.scanning import read_cleared_attachment, scan_delivery


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((40, 60), "Synthetic runtime sample", fontsize=18)
            page.insert_text((40, 94), "Current ledger margin £125", fontsize=18)
            page.insert_text((40, 128), "Prior ledger margin £100", fontsize=18)
            image = page.get_pixmap(dpi=160).tobytes("png")
            raster = pdf.new_page()
            raster.insert_image(raster.rect, stream=image)
            sample = pdf.tobytes()
            (root / "sample.png").write_bytes(image)
        mail = EmailMessage()
        mail["From"] = "fixture@example.test"
        mail["To"] = "recipient@example.test"
        mail["Subject"] = "Synthetic runtime smoke test"
        mail.set_content("Synthetic smoke test.")
        mail.add_attachment(sample, maintype="application", subtype="pdf", filename="sample.pdf")
        path = root / "fixture.eml"
        path.write_bytes(mail.as_bytes())
        delivery = ingest(path, root)
        result = scan_delivery(delivery["delivery_id"], root)
        assert result["status"] == "clean", result["attempts"]
        (scan,) = result["attempts"]
        assert read_cleared_attachment(scan["scan_id"], root) == sample
        assert scan["signature_revision"]
        pilot = process_pdf(scan["scan_id"], root, pages=[1])
        assert pilot["status"] == "partial" and pilot["processed"] == 1, pilot
        extraction = process_pdf(scan["scan_id"], root)
        assert extraction["status"] == "complete" and extraction["processed"] == 2, extraction
        assert extraction["revision"] == pilot["revision"]
        assert extraction["evidence_units"] >= 2
        catalog = reconcile(root, extraction["run_id"])
        query = ask(
            root,
            catalog["source_id"],
            "Ledger margin difference",
            calculation={
                "kind": "calculation",
                "operation": "difference",
                "operands": [
                    {"source_id": "p1:1", "value": "£125"},
                    {"source_id": "p1:2", "value": "£100"},
                ],
            },
        )
        assert query["status"] == "verified", query
        assert query["claims"][0]["normalized_value"] == "25", query
        replay = reconcile(root, extraction["run_id"])
        assert replay == catalog, replay

        # The industry-standard inert antivirus test string has no executable payload.
        marker = r"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
        mail.add_attachment(marker.encode("ascii"), maintype="application", subtype="pdf")
        path.write_bytes(mail.as_bytes())
        alerts = scan_delivery(ingest(path, root)["delivery_id"], root)
        assert alerts["status"] == "held", alerts["attempts"]
        assert any(entry["diagnostic"] == "scanner_alert" for entry in alerts["attempts"])

        text = subprocess.check_output(
            ["tesseract", str(root / "sample.png"), "stdout", "-l", "eng", "--psm", "6"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
        assert "Synthetic runtime sample" in text, text
        with psycopg.connect(connect_timeout=10) as connection:
            connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
            row = connection.execute("SELECT '[1,0]'::vector <=> '[1,0]'::vector").fetchone()
            assert row == (0.0,), row
        result = demo(root)
        assert result["status"] == "passed", result
        assert result["synthetic_evaluation"]["passed"] == 2
        print("Live scanning, PDF extraction, OCR, durable retrieval, and grading passed.")


if __name__ == "__main__":
    main()
