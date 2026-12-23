"""Compare answer outputs with an independent reference manifest."""

import json
from pathlib import Path
from uuid import uuid4

from review_pipeline.answering import ask
from review_pipeline.catalog import connect
from review_pipeline.storage import digest_bytes, json_bytes, publish_bytes


def _contains(expected, actual) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _contains(value, actual[key]) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(expected) == len(actual)
            and all(_contains(left, right) for left, right in zip(expected, actual, strict=True))
        )
    return expected == actual


def _matches(expected: dict, actual: dict) -> bool:
    checks = {"kind", "text", "normalized_value", "unit", "calculation"}
    selected = checks & expected.keys()
    if (
        "kind" not in selected
        or not {"text", "normalized_value"} & selected
        or any(not _contains(expected[key], actual.get(key)) for key in selected)
    ):
        return False
    rows = expected.get("citations")
    if not isinstance(rows, list) or not rows:
        return False
    return all(
        isinstance(required, dict)
        and required
        and any(_contains(required, citation) for citation in actual.get("citations", []))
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
                {
                    "kind": kind,
                    "text": text,
                    "bbox": details["citation"]["bbox"],
                    "unit": details.get("unit", {}),
                    "citation": details["citation"],
                }
            )
    return _compare_pages(pages, actual_pages, by_page)


def _compare_pages(pages: list[dict], actual_pages: set[int], by_page: dict) -> dict:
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
                or not set(item) <= {"text", "kind", "bbox", "unit", "citation"}
            ):
                raise ValueError("invalid independent evidence unit")
            hit = next(
                (i for i, actual in enumerate(remaining) if _contains(item, actual)),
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
    extracted_questions: list[dict] | None = None,
) -> dict:
    raw = reference.read_bytes()
    data = json.loads(raw)
    cases = data["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError("reference cases are missing")
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("duplicate reference case identifiers")

    question_count = data.get("expected_question_count")
    if question_count is not None and (
        type(question_count) is not int or question_count <= 0 or len(cases) != question_count
    ):
        raise ValueError("reference question count does not match the declared expectation")
    page_count = data.get("expected_page_count")
    if page_count is not None and (type(page_count) is not int or not 1 <= page_count <= 100_000):
        raise ValueError("invalid reference page count")
    if (
        page_count is not None
        and "pages" in data
        and {row["page"] for row in data["pages"]} != set(range(1, page_count + 1))
    ):
        raise ValueError("private reference does not cover all declared physical pages")

    if extracted_questions:
        observed = [" ".join(item["question"].split()) for item in extracted_questions]
        required = [" ".join(item["question"].split()) for item in cases]
        if observed != required:
            raise ValueError(
                "reference question order or text differs from the extracted email list"
            )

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
    status = "passed"
    if passed != len(reports) or document["status"] == "failed":
        status = "failed"
    elif page_count and document["status"] == "unproven":
        status = "incomplete"
    report = {
        "kind": "evaluation",
        "run_id": uuid4().hex,
        "source_id": source_id,
        "reference_sha256": digest_bytes(raw),
        "cases": reports,
        "passed": passed,
        "total": len(reports),
        "document": document,
        "revision": revision,
        "expected_question_count": question_count,
        "expected_page_count": page_count,
        "status": status,
    }
    publish_bytes(root / "runs" / f"{report['run_id']}.json", json_bytes(report))
    return report
