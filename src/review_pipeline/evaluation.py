"""Compare answer outputs with an independent reference manifest."""

import json
from pathlib import Path
from uuid import uuid4

from review_pipeline.answering import ask
from review_pipeline.catalog import connect
from review_pipeline.storage import digest_bytes, json_bytes, publish_bytes


def _matches(expected: dict, actual: dict) -> bool:
    checks = {"kind", "text", "normalized_value", "unit"}
    selected = checks & expected.keys()
    if (
        "kind" not in selected
        or not {"text", "normalized_value"} & selected
        or any(actual.get(key) != expected[key] for key in selected)
    ):
        return False
    rows = expected.get("citations")
    if not isinstance(rows, list) or not rows:
        return False
    return all(
        isinstance(required, dict)
        and required
        and any(
            all(citation.get(key) == value for key, value in required.items())
            for citation in actual.get("citations", [])
        )
        for required in rows
    )


def _document_score(source_id: str, pages: list[dict], revision: str | None = None) -> dict:
    """Compare independent page and unit references with the published revision."""
    with connect() as connection:
        published = connection.execute(
            """SELECT revision FROM review_revision WHERE source_id=%s
               AND revision=COALESCE(%s,(SELECT revision FROM review_active WHERE source_id=%s))""",
            (source_id, revision, source_id),
        ).fetchone()
        if published is None:
            raise ValueError("source has no published revision")
        revision = published[0]
        actual_pages = {
            row[0]
            for row in connection.execute(
                "SELECT number FROM review_page WHERE revision=%s", (revision,)
            )
        }
        by_page = {}
        for page, kind, text, details in connection.execute(
            """SELECT page,kind,text_content,details FROM review_unit
               WHERE revision=%s AND page IS NOT NULL""",
            (revision,),
        ):
            by_page.setdefault(page, []).append(
                {"kind": kind, "text": text, "bbox": details["citation"]["bbox"]}
            )
    numbers = {page["page"] for page in pages}
    if not numbers or len(numbers) != len(pages):
        raise ValueError("document reference contains no pages or duplicate page IDs")
    rows = []
    for record in pages:
        expected = record["units"]
        page = record["page"]
        remaining = list(by_page.get(page, []))
        matching = 0
        for item in expected:
            if (
                "text" not in item
                or "kind" not in item
                or not set(item) <= {"text", "kind", "bbox"}
            ):
                raise ValueError("invalid independent evidence unit")
            hit = next(
                (
                    i
                    for i, actual in enumerate(remaining)
                    if all(actual[key] == value for key, value in item.items())
                ),
                None,
            )
            if hit is not None:
                remaining.pop(hit)
                matching += 1
        rows.append(
            {
                "page": page,
                "required": len(expected),
                "matched": matching,
                "unexpected": len(remaining),
            }
        )
    required = sum(row["required"] for row in rows)
    matched = sum(row["matched"] for row in rows)
    unexpected = sum(row["unexpected"] for row in rows) + sum(
        len(by_page.get(page, [])) for page in actual_pages - numbers
    )
    passed = actual_pages == numbers and required == matched and unexpected == 0
    return {
        "status": "passed" if passed else "failed",
        "required": required,
        "matched": matched,
        "unexpected": unexpected,
        "precision": matched / (matched + unexpected) if matched + unexpected else None,
        "recall": matched / required if required else None,
        "f1": 2 * matched / (required + matched + unexpected)
        if required + matched + unexpected
        else None,
        "missing_pages": sorted(numbers - actual_pages),
        "unexpected_pages": sorted(actual_pages - numbers),
        "pages": rows,
    }


def evaluate(
    root: Path,
    source_id: str,
    reference: Path,
    *,
    revision: str | None = None,
    existing_answers: list[dict] | None = None,
) -> dict:
    raw = reference.read_bytes()
    data = json.loads(raw)
    cases = data["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError("reference cases are missing")
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("duplicate reference case identifiers")

    reports = []
    answers = {
        answer["question"]: answer
        for answer in (existing_answers or [])
        if answer["source_id"] == source_id and answer["revision"] == revision
    }
    for case in cases:
        expected = case["claims"]
        if not isinstance(expected, list):
            raise ValueError("reference claims must be a list")
        if not expected and case.get("status") != "abstained":
            raise ValueError("empty reference claims require expected abstention")
        question = case["question"].strip()
        answer = answers.get(question) or ask(root, source_id, question, revision=revision)
        revision = answer["revision"]
        answers[question] = answer
        remaining = list(answer["claims"])
        matched = 0
        for item in expected:
            hit = next(
                (index for index, actual in enumerate(remaining) if _matches(item, actual)), None
            )
            if hit is not None:
                matched += 1
                remaining.pop(hit)
        expected_status = case.get("status", "verified")
        reports.append(
            {
                "id": case["id"],
                "answer_run": answer["run_id"],
                "required": len(expected),
                "matched": matched,
                "unexpected": len(remaining),
                "status": answer["status"],
                "passed": matched == len(expected)
                and not remaining
                and answer["status"] == expected_status,
            }
        )
    passed = sum(item["passed"] for item in reports)
    document = (
        _document_score(source_id, data["pages"], revision)
        if "pages" in data
        else {"status": "unproven"}
    )
    report = {
        "kind": "evaluation",
        "run_id": uuid4().hex,
        "source_id": source_id,
        "reference_sha256": digest_bytes(raw),
        "cases": reports,
        "passed": passed,
        "total": len(reports),
        "document": document,
        "status": "passed"
        if passed == len(reports) and document["status"] != "failed"
        else "failed",
    }
    publish_bytes(root / "runs" / f"{report['run_id']}.json", json_bytes(report))
    return report
