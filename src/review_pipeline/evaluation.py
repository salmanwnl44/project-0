"""Compare answer outputs with an independent reference manifest."""

import json
from pathlib import Path
from uuid import uuid4

from review_pipeline.answering import ask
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


def evaluate(root: Path, source_id: str, reference: Path) -> dict:
    raw = reference.read_bytes()
    data = json.loads(raw)
    cases = data["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError("reference cases are missing")
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("duplicate reference case identifiers")

    reports = []
    for case in cases:
        expected = case["claims"]
        if not isinstance(expected, list):
            raise ValueError("reference claims must be a list")
        if not expected and case.get("status") != "abstained":
            raise ValueError("empty reference claims require expected abstention")
        answer = ask(root, source_id, case["question"])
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
    report = {
        "kind": "evaluation",
        "run_id": uuid4().hex,
        "source_id": source_id,
        "reference_sha256": digest_bytes(raw),
        "cases": reports,
        "passed": passed,
        "total": len(reports),
        "status": "passed" if passed == len(reports) else "failed",
    }
    publish_bytes(root / "runs" / f"{report['run_id']}.json", json_bytes(report))
    return report
