"""Summarize assessment acceptance gates from saved evidence."""

import json
import re
from pathlib import Path
from uuid import uuid4

from review_pipeline.catalog import connect, read_record
from review_pipeline.scanning import read_cleared_attachment
from review_pipeline.storage import digest_bytes, json_bytes, publish_bytes

RECOVERY_CHECKS = (
    "scanner_hold",
    "resume",
    "duplicate_delivery",
    "failed_publication",
    "restart_readback",
    "unseen_grounded_answer",
    "unseen_abstention",
)


def _gate(status: str, reason: str, **details) -> dict:
    return {"status": status, "reason": reason, **details}


def _not_graded(reason: str) -> dict:
    return _gate("unproven", reason)


def _verify_scan(root: Path, document: dict, expected_pages: int | None) -> tuple:
    extraction = document["extraction"]
    receipt = read_record(root, "scans", extraction["scan_id"])
    if expected_pages is None:
        expected_pages = extraction["expected_pages"]
    try:
        content = read_cleared_attachment(extraction["scan_id"], root)
    except (OSError, ValueError):
        return _gate("failed", "attachment_no_longer_matches_clean_receipt"), receipt
    if (
        digest_bytes(content) != extraction["source_id"]
        or extraction["status"] != "complete"
        or extraction["processed"] != expected_pages
        or extraction["expected_pages"] != expected_pages
    ):
        return _gate("failed", "attachment_or_physical_page_count_mismatch"), receipt
    return (
        _gate("passed", "clean_attachment_and_complete_page_census", pages=expected_pages),
        receipt,
    )


def _verify_index(document: dict) -> dict:
    published = document["published"]
    revision = published["revision"]
    with connect() as connection:
        row = connection.execute(
            """
            SELECT r.source_id,
              (SELECT count(*) FROM review_page WHERE revision=r.revision),
              (SELECT count(*) FROM review_unit WHERE revision=r.revision),
              (SELECT count(*) FROM review_chunk WHERE revision=r.revision),
              (SELECT count(*) FROM review_fact WHERE revision=r.revision),
              (SELECT count(*) FROM review_unit u WHERE u.revision=r.revision
                 AND NOT EXISTS (SELECT 1 FROM review_chunk c
                     WHERE c.revision=u.revision AND c.id=u.id))
            FROM review_revision r WHERE r.revision=%s
            """,
            (revision,),
        ).fetchone()
    expected = (
        published["source_id"],
        published["pages"],
        published["evidence_units"],
        published["evidence_units"],
        published["structured_facts"],
        0,
    )
    if row != expected:
        return _gate("failed", "published_evidence_does_not_reconcile", revision=revision)
    return _gate("passed", "persisted_pages_units_chunks_and_facts_reconcile", revision=revision)


def _independent_gates(
    grading: dict | None,
    expected_pages: int | None,
    expected_questions: int | None,
) -> tuple[dict, dict]:
    if grading is None:
        return (
            _not_graded("independent_document_reference_unavailable"),
            _not_graded("independent_answer_reference_unavailable"),
        )
    document = grading.get("document", {})
    if document.get("status") == "failed":
        extraction = _gate("failed", "independent_document_comparison_failed")
    elif document.get("status") == "passed" and (
        expected_pages is None or len(document.get("pages", [])) == expected_pages
    ):
        extraction = _gate("passed", "independent_document_reference_matches")
    else:
        extraction = _not_graded("independent_document_page_coverage_unproven")
    required = (
        expected_questions
        if expected_questions is not None
        else grading.get("expected_question_count")
    )
    if grading["passed"] != grading["total"] or (
        required is not None and grading["total"] != required
    ):
        answers = _gate("failed", "question_count_or_independent_answer_comparison_failed")
    elif required is None:
        answers = _not_graded("required_question_count_unavailable")
    else:
        answers = _gate("passed", "all_required_independent_answers_match", questions=required)
    return extraction, answers


def _recovery_gate(proof: Path | None, document: dict, scan: dict) -> dict:
    if proof is None:
        return _not_graded("runtime_recovery_artifacts_unavailable")
    data = json.loads(proof.read_bytes())
    tools = document["extraction"]["settings"]
    actual = {name: tools.get(name) for name in ("extractor", "pymupdf", "qpdf", "tesseract")}
    actual["scanner_version"] = scan["engine_version"]
    if data.get("runtime") != actual:
        return _not_graded("recovery_evidence_runtime_does_not_match")
    if not isinstance(data.get("checks"), dict):
        return _not_graded("recovery_check_artifacts_missing")
    root = proof.resolve().parent
    verified = []
    for check in RECOVERY_CHECKS:
        evidence = data["checks"].get(check, {})
        path = evidence.get("artifact")
        digest = evidence.get("sha256")
        if evidence.get("status") == "failed":
            return _gate("failed", "reported_recovery_check_failed", check=check)
        if (
            evidence.get("status") != "passed"
            or not isinstance(path, str)
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
        ):
            return _not_graded("recovery_check_artifacts_missing")
        artifact = (root / path).resolve()
        if not artifact.is_relative_to(root) or not artifact.is_file():
            return _not_graded("recovery_artifact_outside_proof_directory_or_missing")
        if digest_bytes(artifact.read_bytes()) != digest:
            return _gate("failed", "recovery_artifact_digest_mismatch", check=check)
        verified.append(check)
    return _gate("passed", "runtime_recovery_reports_verified", checks=verified)


def audit(
    root: Path,
    pipeline_run: str,
    *,
    expected_pages: int | None = None,
    expected_questions: int | None = None,
    recovery_proof: Path | None = None,
) -> dict:
    if (expected_pages is not None and expected_pages < 1) or (
        expected_questions is not None and expected_questions < 1
    ):
        raise ValueError("expected page and question counts must be positive")
    pipeline = read_record(root, "runs", pipeline_run)
    if pipeline["kind"] != "pipeline":
        raise ValueError("audit requires a pipeline run")
    documents = pipeline.get("documents", [])
    grading = pipeline.get("grading")
    if len(documents) == 1 and pipeline["status"] in {"complete", "failed", "incomplete"}:
        (document,) = documents
        scan_gate, scan = _verify_scan(root, document, expected_pages)
        if scan_gate["status"] == "passed":
            index = _verify_index(document)
            recovery = _recovery_gate(recovery_proof, document, scan)
        else:
            index = _not_graded("source_scan_or_census_failed")
            recovery = _not_graded("source_scan_or_census_failed")
    else:
        scan_gate = _not_graded("no_complete_single_document_pipeline")
        if pipeline.get("stage") == "scan":
            attempts = pipeline.get("result", {}).get("attempts", [])
            diagnostics = sorted({item["diagnostic"] for item in attempts})
            scan_gate = _not_graded("pipeline_held_at_scan")
            scan_gate["diagnostics"] = diagnostics
        index = _not_graded("no_complete_published_revision")
        recovery = _not_graded("no_complete_pipeline_for_recovery_comparison")
    extraction, answers = _independent_gates(grading, expected_pages, expected_questions)
    gates = {"A01": scan_gate, "A02": extraction, "A03": index, "A04": answers, "A05": recovery}
    statuses = {entry["status"] for entry in gates.values()}
    run_id = uuid4().hex
    report = {
        "kind": "acceptance",
        "run_id": run_id,
        "pipeline_run_id": pipeline_run,
        "status": "failed"
        if "failed" in statuses
        else "passed"
        if statuses == {"passed"}
        else "incomplete",
        "gates": gates,
    }
    publish_bytes(root / "runs" / f"{run_id}.json", json_bytes(report))
    return report
