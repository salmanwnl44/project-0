"""Live runtime checks using generated synthetic material only."""

import json
import subprocess
import tempfile
from email.message import EmailMessage
from pathlib import Path

import psycopg
import pymupdf

from review_pipeline.answering import ask
from review_pipeline.audit import audit
from review_pipeline.catalog import connect, locate, reconcile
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
            raster.set_rotation(90)
            with pymupdf.open() as layouts:
                table = layouts.new_page()
                for text, x, y in (
                    ("Table 1 Financial position", 40, 50),
                    ("2026", 220, 80),
                    ("2025", 360, 80),
                    ("Group assets", 40, 110),
                    ("GBP125", 211, 110),
                    ("GBP100", 351, 110),
                    ("Group revenue", 40, 140),
                    ("GBP200", 211, 140),
                    ("GBP150", 351, 140),
                ):
                    table.insert_text((x, y), text, fontsize=15)
                continuation = layouts.new_page()
                continuation.insert_text((40, 50), "Table 1 (continued)", fontsize=15)
                continuation.insert_text((40, 90), "Group liabilities", fontsize=15)
                continuation.insert_text((211, 90), "GBP80", fontsize=15)
                continuation.insert_text((351, 90), "GBP70", fontsize=15)
                chart = layouts.new_page()
                chart.insert_text((40, 80), "Figure 1 Spending", fontsize=18)
                chart.insert_text((40, 130), "Budget series GBP10", fontsize=16)
                chart.insert_text((40, 175), "Forecast", fontsize=16)
                chart.insert_text((230, 175), "GBP11", fontsize=16)
                chart.draw_rect((100, 220, 190, 260), color=(0.2, 0.4, 0.8), fill=(0.2, 0.4, 0.8))
                for source in layouts:
                    visual = pdf.new_page()
                    visual.insert_image(
                        visual.rect, stream=source.get_pixmap(dpi=200).tobytes("png")
                    )
            final = pdf.new_page()
            final.insert_text((40, 60), "Contact fixture@example.test", fontsize=18)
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
        assert extraction["status"] == "complete" and extraction["processed"] == 6, extraction
        assert extraction["revision"] == pilot["revision"]
        assert extraction["evidence_units"] >= 5
        pages = [
            json.loads(
                (root / "extraction" / extraction["revision"] / f"{number:06}.json").read_bytes()
            )
            for number in range(1, 7)
        ]
        assert pages[1]["rotation"] == 90 and pages[1]["words"], pages[1]["review_flags"]
        assert any(unit["kind"] == "table_row_candidate" for unit in pages[2]["units"]), pages[2][
            "units"
        ]
        assert any(unit["kind"] == "figure_caption" for unit in pages[4]["units"]), pages[4][
            "units"
        ]
        assert any(unit["kind"] == "figure_value_candidate" for unit in pages[4]["units"])
        assert any("fixture@example.test" in unit["text"] for unit in pages[5]["units"])
        print(
            json.dumps(
                {
                    "synthetic_page_benchmark": [
                        {
                            "page": page["page"],
                            "seconds": page["elapsed_seconds"],
                            "words": len(page["words"]),
                            "flags": page["review_flags"],
                        }
                        for page in pages
                    ]
                },
                sort_keys=True,
            )
        )
        catalog = reconcile(root, extraction["run_id"])
        assert catalog["structured_facts"] >= 2, catalog
        with connect() as connection:
            continued = connection.execute(
                """SELECT id,details->'citation'->'header_context' FROM review_unit
                   WHERE revision=%s AND page=4 AND kind='table_row_candidate'""",
                (catalog["revision"],),
            ).fetchone()
            assert continued and continued[1]["physical_page"] == 3, continued
        row_evidence = locate(catalog["source_id"], continued[0], catalog["revision"])
        assert row_evidence["citation"]["physical_page"] == 4, row_evidence
        assert row_evidence["facts"][0]["period"] == "2026", row_evidence
        typed_query = ask(root, catalog["source_id"], "Group assets 2026")
        assert typed_query["retrieved"], typed_query
        citation = locate(catalog["source_id"], "p1:1")
        assert citation["citation"]["physical_page"] == 1, citation
        assert (root / citation["artifact_relative_path"]).is_file()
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

        rejected_extraction = process_pdf(scan["scan_id"], root, dpi=145)
        with connect() as connection:
            connection.execute(
                """CREATE OR REPLACE FUNCTION smoke_reject_unit() RETURNS trigger
                   LANGUAGE plpgsql AS $trigger$ BEGIN RAISE EXCEPTION 'synthetic rollback test'; END; $trigger$"""
            )
            connection.execute(
                """CREATE TRIGGER smoke_reject BEFORE INSERT ON review_unit
                   FOR EACH ROW EXECUTE FUNCTION smoke_reject_unit()"""
            )
        try:
            try:
                reconcile(root, rejected_extraction["run_id"])
            except psycopg.errors.RaiseException as error:
                assert "synthetic rollback test" in str(error)
            else:
                raise AssertionError("transaction failed to roll back")
            with connect() as connection:
                active = connection.execute(
                    "SELECT revision FROM review_active WHERE source_id=%s",
                    (catalog["source_id"],),
                ).fetchone()
                assert active == (catalog["revision"],), active
                rolled_back = connection.execute(
                    "SELECT count(*) FROM review_revision WHERE extraction_revision=%s",
                    (rejected_extraction["revision"],),
                ).fetchone()
                assert rolled_back == (0,), rolled_back
        finally:
            with connect() as connection:
                connection.execute("DROP TRIGGER IF EXISTS smoke_reject ON review_unit")
                connection.execute("DROP FUNCTION IF EXISTS smoke_reject_unit()")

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
        release = audit(root, result["run_id"], expected_pages=2, expected_questions=2)
        assert release["status"] == "incomplete", release
        assert [gate["status"] for gate in release["gates"].values()] == [
            "passed",
            "passed",
            "passed",
            "passed",
            "unproven",
        ], release
        print("Live scanning, PDF extraction, OCR, durable retrieval, and grading passed.")


if __name__ == "__main__":
    main()
