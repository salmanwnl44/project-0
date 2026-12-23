"""Run the document workflow and the synthetic demonstration."""

from email.message import EmailMessage
from pathlib import Path
from tempfile import TemporaryDirectory

from review_pipeline.answering import ask
from review_pipeline.catalog import reconcile
from review_pipeline.evaluation import evaluate
from review_pipeline.extraction import process_pdf
from review_pipeline.intake import ingest
from review_pipeline.scanning import scan_delivery
from review_pipeline.storage import json_bytes


def run_pipeline(root: Path, email: Path, questions: list[str], dpi: int = 200) -> dict:
    delivery = ingest(email, root)
    scan = scan_delivery(delivery["delivery_id"], root)
    if scan["status"] != "clean":
        return {"status": "held", "stage": "scan", "result": scan}
    documents = []
    for attempt in scan["attempts"]:
        extraction = process_pdf(attempt["scan_id"], root, dpi=dpi)
        if extraction["status"] != "complete":
            return {
                "status": "partial",
                "stage": "extraction",
                "result": extraction,
                "documents": documents,
            }
        published = reconcile(root, extraction["run_id"])
        documents.append(
            {
                "extraction": extraction,
                "published": published,
                "answers": [ask(root, extraction["source_id"], question) for question in questions],
            }
        )
    return {
        "status": "complete",
        "delivery_id": delivery["delivery_id"],
        "documents": documents,
        "acceptance": "unproven",
    }


def demo(root: Path) -> dict:
    try:
        import pymupdf
    except ImportError as error:
        raise RuntimeError("pymupdf_unavailable") from error

    with TemporaryDirectory() as directory:
        folder = Path(directory)
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((40, 64), "Ledger revenue £125", fontsize=20)
            page = pdf.new_page()
            page.insert_text((50, 80), "Synthetic review material", fontsize=18)
            image = page.get_pixmap(dpi=180).tobytes("png")
            pdf.delete_page(1)
            raster = pdf.new_page()
            raster.insert_image(raster.rect, stream=image)
            doc = pdf.tobytes()

        mail = EmailMessage()
        mail["From"] = "fixture@example.test"
        mail["To"] = "reviewer@example.test"
        mail["Subject"] = "Synthetic review"
        mail.set_content("This email is a generated demonstration fixture.")
        mail.add_attachment(doc, maintype="application", subtype="pdf", filename="demo.pdf")
        email_path = folder / "synthetic.eml"
        email_path.write_bytes(mail.as_bytes())
        result = run_pipeline(root, email_path, [], dpi=160)
        if result["status"] != "complete":
            return result

        source = result["documents"][0]["extraction"]["source_id"]
        reference = folder / "synthetic-reference.json"
        reference.write_bytes(
            json_bytes(
                {
                    "cases": [
                        {
                            "id": "ledger-lookup",
                            "question": "Ledger revenue",
                            "claims": [
                                {
                                    "kind": "quote",
                                    "text": "Ledger revenue £125",
                                    "citations": [{"physical_page": 1}],
                                },
                            ],
                        },
                        {
                            "id": "insufficient",
                            "question": "Unrecorded fisheries subsidy",
                            "status": "abstained",
                            "claims": [],
                        },
                    ],
                    "pages": [
                        {"page": 1, "units": [{"kind": "line", "text": "Ledger revenue £125"}]},
                        {
                            "page": 2,
                            "units": [{"kind": "line", "text": "Synthetic review material"}],
                        },
                    ],
                }
            )
        )
        report = evaluate(root, source, reference)
        return {**result, "status": report["status"], "synthetic_evaluation": report}
