import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path

from review_pipeline.catalog import read_record
from review_pipeline.intake import ingest
from review_pipeline.questions import numbered_questions, selected_email_body


def capture(root, body):
    mail = EmailMessage()
    mail["From"] = "sender@example.test"
    mail["To"] = "reviewer@example.test"
    mail["Subject"] = "Synthetic assessment request"
    mail.set_content(body)
    mail.add_alternative("<p>1. Duplicate rendering only</p>", subtype="html")
    path = root / "synthetic-question.eml"
    path.write_bytes(mail.as_bytes())
    delivery = ingest(path, root)
    return read_record(root, "deliveries", delivery["delivery_id"])


class EmailQuestionTests(unittest.TestCase):
    def test_collects_current_questions_and_preserves_spans(self):
        text = (
            "Hello.\n\n"
            "1. Describe the synthetic project.\n"
            "   Include the quoted amount.\n\n"
            "2) State the booked amount.\n"
            "3. Identify the reviewer.\n"
            "Regards.\n\n"
            "-----Original Message-----\n"
            "From: initial@example.test\n"
            "Sent: Thu, 05 Nov 2026 12:00:00 +0000\n"
            "To: reviewer@example.test\n"
            "Subject: Old sequence\n\n"
            "1. Ignore this older list.\n2. It is quoted.\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            record = capture(Path(directory), text)
            questions = numbered_questions(record, expected=3)
        self.assertEqual([row["number"] for row in questions], [1, 2, 3])
        self.assertNotIn("Regards", questions[-1]["question"])
        self.assertIn("Include the quoted amount.", questions[0]["question"])
        body = selected_email_body(record)
        for row in questions:
            start, stop = row["citation"]["body_span"]
            self.assertEqual(body[start:stop], row["question"])
        with self.assertRaisesRegex(ValueError, "no complete"):
            numbered_questions(record, expected=9)

    def test_duplicate_numbered_lists_require_a_choice_outside_automation(self):
        with tempfile.TemporaryDirectory() as directory:
            record = capture(
                Path(directory),
                "1. First\n2. Second\n\nSeparate list:\n1. Different first\n2. Different second\n",
            )
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            numbered_questions(record, expected=2)
