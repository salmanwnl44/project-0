import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from review_pipeline.cli import main
from review_pipeline.intake import ingest
from review_pipeline.scanning import read_cleared_attachment, scan_delivery

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic.eml"
VERSION = "ClamAV 1.5.5/12345/Wed Dec 23 00:00:00 2026\n"


def completed(code, output="", errors=""):
    return subprocess.CompletedProcess([], code, output, errors)


class ScanningTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.delivery = ingest(FIXTURE, self.root)["delivery_id"]

    def scan(self, result, *, final_version=VERSION):
        replies = iter([completed(0, VERSION), result, completed(0, final_version)])

        def run(command, directory, timeout):
            if command[-1] != "--version":
                self.assertEqual(command[-1], "attachment.bin")
                self.assertEqual(
                    (directory / command[-1]).read_bytes(), b"synthetic quarantine fixture\n"
                )
                self.assertIn("--alert-exceeds-max=yes", command)
                self.assertIn("--alert-encrypted=yes", command)
                self.assertIn("--max-scantime=0", command)
                self.assertGreater(timeout, 0)
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply

        with (
            patch("review_pipeline.scanning.shutil.which", return_value="clamscan"),
            patch("review_pipeline.scanning._run", side_effect=run),
        ):
            return scan_delivery(self.delivery, self.root)["attempts"][0]

    def test_clean_receipt_returns_only_matching_bytes(self):
        receipt = self.scan(completed(0, "attachment.bin: OK\n"))
        self.assertEqual(receipt["verdict"], "clean")
        self.assertEqual(receipt["signature_revision"], 12345)
        self.assertEqual(
            read_cleared_attachment(receipt["scan_id"], self.root),
            b"synthetic quarantine fixture\n",
        )
        blob = self.root / "quarantine" / f"{receipt['attachment_id']}.bin"
        blob.write_bytes(b"altered after clean scan")
        with self.assertRaisesRegex(ValueError, "do not match"):
            read_cleared_attachment(receipt["scan_id"], self.root)

    def test_scanner_warnings_and_failures_remain_held(self):
        cases = [
            (completed(0), "scanner_response_unverified"),
            (completed(0, "attachment.bin: OK\n", "warning"), "scanner_response_unverified"),
            (completed(2, "outdated signatures\n"), "scanner_error"),
            (completed(1, "attachment.bin: Fixture.Test FOUND\n"), "scanner_alert"),
            (completed(1, "attachment.bin: Heuristics.Limits.Exceeded FOUND\n"), "scanner_alert"),
            (subprocess.TimeoutExpired(["clamscan"], 180), "scanner_timeout"),
        ]
        for result, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                receipt = self.scan(result)
                self.assertEqual(receipt["verdict"], "held")
                self.assertEqual(receipt["diagnostic"], diagnostic)
                with self.assertRaisesRegex(ValueError, "no verified clean scan"):
                    read_cleared_attachment(receipt["scan_id"], self.root)

    def test_signature_change_remains_held(self):
        receipt = self.scan(
            completed(0, "attachment.bin: OK\n"), final_version=VERSION.replace("12345", "12346")
        )
        self.assertEqual(receipt["verdict"], "held")
        self.assertEqual(receipt["diagnostic"], "scanner_database_changed")

    def test_missing_scanner_publishes_hold_and_nonzero_cli_result(self):
        output = io.StringIO()
        with (
            patch("review_pipeline.scanning.shutil.which", return_value=None),
            contextlib.redirect_stdout(output),
        ):
            status = main(["scan", self.delivery, "--work-dir", str(self.root)])
        self.assertEqual(status, 1)
        result = json.loads(output.getvalue())
        self.assertEqual(result["status"], "held")
        receipt = result["attempts"][0]
        receipt_path = self.root / "scans" / f"{receipt['scan_id']}.json"
        self.assertEqual(json.loads(receipt_path.read_bytes())["diagnostic"], "scanner_unavailable")

    def test_corrupt_quarantine_is_held_before_scanner(self):
        (blob,) = (self.root / "quarantine").iterdir()
        blob.write_bytes(b"altered before scan")
        with patch("review_pipeline.scanning._clamav") as scanner:
            result = scan_delivery(self.delivery, self.root)
        scanner.assert_not_called()
        self.assertEqual(result["attempts"][0]["diagnostic"], "quarantine_verification_failed")
