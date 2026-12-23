import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from review_pipeline.audit import RECOVERY_CHECKS, _independent_gates, _recovery_gate, audit
from review_pipeline.pipeline import run_pipeline
from review_pipeline.storage import digest_bytes, json_bytes

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic.eml"


class AuditTests(unittest.TestCase):
    def test_actual_held_pipeline_is_incomplete_with_diagnostic(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("review_pipeline.scanning.shutil.which", return_value=None),
        ):
            root = Path(directory)
            held = run_pipeline(root, FIXTURE, [])
            report = audit(root, held["run_id"], expected_pages=254, expected_questions=9)
            self.assertEqual(report["status"], "incomplete")
            self.assertEqual(report["gates"]["A01"]["diagnostics"], ["scanner_unavailable"])
            self.assertEqual(report["gates"]["A02"]["status"], "unproven")
            saved = root / "runs" / f"{report['run_id']}.json"
            self.assertEqual(json.loads(saved.read_bytes()), report)

    def test_declared_question_count_remains_independent(self):
        extraction, questions = _independent_gates(
            {
                "document": {"status": "passed", "pages": [{"page": 1}]},
                "expected_question_count": 1,
                "passed": 1,
                "total": 1,
            },
            2,
            9,
        )
        self.assertEqual(extraction["status"], "unproven")
        self.assertEqual(questions["status"], "failed")

    def test_runtime_proof_rejects_changed_local_report(self):
        settings = {"extractor": "test", "pymupdf": "1", "qpdf": "1", "tesseract": "1"}
        document = {"extraction": {"settings": settings}}
        scan = {"engine_version": "1"}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "synthetic-control.txt"
            report.write_bytes(b"synthetic run proof")
            proof = root / "proof.json"
            check = {
                "status": "passed",
                "artifact": report.name,
                "sha256": digest_bytes(report.read_bytes()),
            }
            proof.write_bytes(
                json_bytes(
                    {
                        "runtime": {**settings, "scanner_version": "1"},
                        "checks": dict.fromkeys(RECOVERY_CHECKS, check),
                    }
                )
            )
            self.assertEqual(_recovery_gate(proof, document, scan)["status"], "passed")
            report.write_bytes(b"changed")
            self.assertEqual(_recovery_gate(proof, document, scan)["status"], "failed")
