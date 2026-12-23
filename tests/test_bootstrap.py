import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from review_pipeline.cli import main
from review_pipeline.intake import ingest

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic.eml"
SYNTHETIC_ATTACHMENT = b"synthetic quarantine fixture\n"


class BootstrapTests(unittest.TestCase):
    def test_doctor_does_not_echo_database_credentials(self):
        output = io.StringIO()
        with (
            patch.dict(os.environ, {"PROJECT0_DATABASE_URL": "synthetic-test-placeholder"}),
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(main(["doctor", "--json"]), 0)
        report = json.loads(output.getvalue())
        self.assertTrue(report["configuration_present"]["PROJECT0_DATABASE_URL"])
        self.assertNotIn("synthetic-test-placeholder", output.getvalue())

    def test_intake_deduplicates_bytes_but_keeps_delivery_attempts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = ingest(FIXTURE, root)
            second = ingest(FIXTURE, root)
            self.assertNotEqual(first["delivery_id"], second["delivery_id"])
            self.assertEqual(first["source_id"], second["source_id"])
            self.assertEqual(first["status"], "quarantined")
            self.assertEqual(first["attachment_count"], 1)
            sources = list((root / "sources").iterdir())
            self.assertEqual(len(sources), 1)
            self.assertEqual(sources[0].read_bytes(), FIXTURE.read_bytes())
            attachments = list((root / "quarantine").iterdir())
            self.assertEqual(len(attachments), 1)
            self.assertEqual(attachments[0].read_bytes(), SYNTHETIC_ATTACHMENT)
            record = json.loads(
                (root / "deliveries" / f"{first['delivery_id']}.json").read_text(encoding="utf-8")
            )
            self.assertEqual(record["attachments"][0]["state"], "quarantined")
            self.assertEqual(record["attachments"][0]["filename"], "../../synthetic.pdf")
            self.assertTrue(record["bodies"][0]["text"].startswith("This fixture"))

    def test_intake_rejects_existing_blob_with_wrong_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ingest(FIXTURE, root)
            (attachment,) = (root / "quarantine").iterdir()
            attachment.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                ingest(FIXTURE, root)
            self.assertEqual(len(list((root / "deliveries").iterdir())), 1)
