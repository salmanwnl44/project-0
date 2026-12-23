"""Run the document workflow and the synthetic demonstration."""

from email.message import EmailMessage
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from review_pipeline.answering import ask
from review_pipeline.catalog import read_record, reconcile
from review_pipeline.evaluation import evaluate
from review_pipeline.extraction import process_pdf
from review_pipeline.intake import ingest
from review_pipeline.questions import numbered_questions
from review_pipeline.scanning import scan_delivery
from review_pipeline.storage import json_bytes, publish_bytes


def _record_pipeline(root: Path, result: dict) -> dict:
    run_id = uuid4().hex
    report = {"kind": "pipeline", "run_id": run_id, **result}
    publish_bytes(root / "runs" / f"{run_id}.json", json_bytes(report))
    return report


def run_pipeline(
    root: Path,
    email: Path,
    questions: list[str],
    dpi: int = 200,
    *,
    reference: Path | None = None,
    questions_from_email: bool = False,
    expected_questions: int | None = None,
) -> dict:
    delivery = ingest(email, root)
    scan = scan_delivery(delivery["delivery_id"], root)
    if scan["status"] != "clean":
        return _record_pipeline(root, {"status": "held", "stage": "scan", "result": scan})
    if reference is not None and len(scan["attempts"]) != 1:
        raise ValueError("a grading reference requires exactly one PDF attachment")
    source_questions = []
    if questions_from_email:
        record = read_record(root, "deliveries", delivery["delivery_id"])
        source_questions = numbered_questions(record, expected=expected_questions)
    queries = list(dict.fromkeys([*questions, *(item["question"] for item in source_questions)]))
    documents = []
    for attempt in scan["attempts"]:
        extraction = process_pdf(attempt["scan_id"], root, dpi=dpi)
        if extraction["status"] != "complete":
            return _record_pipeline(
                root,
                {
                    "status": "partial",
                    "stage": "extraction",
                    "result": extraction,
                    "documents": documents,
                },
            )
        published = reconcile(root, extraction["run_id"], assessment_questions=source_questions)
        documents.append(
            {
                "extraction": extraction,
                "published": published,
                "answers": [
                    ask(root, extraction["source_id"], question, revision=published["revision"])
                    for question in queries
                ],
            }
        )
    result = {
        "status": "complete",
        "delivery_id": delivery["delivery_id"],
        "documents": documents,
        "assessment_questions": source_questions,
        "acceptance": "unproven",
    }
    if reference is not None:
        source_id = documents[0]["extraction"]["source_id"]
        document = documents[0]
        grading = evaluate(
            root,
            source_id,
            reference,
            revision=document["published"]["revision"],
            existing_answers=document["answers"],
            extracted_questions=source_questions,
        )
        result["grading"] = grading
        if grading["status"] != "passed":
            result["status"] = grading["status"]
    return _record_pipeline(root, result)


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
        mail.set_content(
            "This email is a generated demonstration fixture.\n\n"
            "1. Ledger revenue\n2. Unrecorded fisheries subsidy\n"
        )
        mail.add_attachment(doc, maintype="application", subtype="pdf", filename="demo.pdf")
        email_path = folder / "synthetic.eml"
        email_path.write_bytes(mail.as_bytes())
        reference = folder / "synthetic-reference.json"
        reference.write_bytes(
            json_bytes(
                {
                    "expected_question_count": 2,
                    "expected_page_count": 2,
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
        result = run_pipeline(
            root,
            email_path,
            [],
            dpi=160,
            reference=reference,
            questions_from_email=True,
            expected_questions=2,
        )
        report = result.get("grading")
        if report is None:
            return result
        return {**result, "status": report["status"], "synthetic_evaluation": report}
