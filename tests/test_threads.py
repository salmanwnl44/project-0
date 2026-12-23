import json
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

from review_pipeline.intake import ingest


def message() -> EmailMessage:
    result = EmailMessage()
    result["From"] = "Current Sender <current@example.test>"
    result["To"] = "Current Recipient <target@example.test>"
    result["Subject"] = "Synthetic thread"
    result["Date"] = "Thu, 03 Dec 2026 12:00:00 +0530"
    return result


class ThreadTests(unittest.TestCase):
    def ingest_message(self, item: EmailMessage) -> dict:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            email_path = root / "synthetic-thread.eml"
            email_path.write_bytes(item.as_bytes())
            result = ingest(email_path, root)
            record = root / "deliveries" / f"{result['delivery_id']}.json"
            return json.loads(record.read_bytes())

    def test_plain_outlook_chain_keeps_one_message_per_boundary(self):
        item = message()
        item.set_content(
            "Current text with £.\n\n"
            "-----Original Message-----\n"
            "From: First Sender <first@example.test>\n"
            "Sent: Wed, 02 Dec 2026 12:00:00 +0530\n"
            "To: recipient@example.test\n"
            "Subject: Earlier email\n\n"
            "Earlier text.\n"
            "-----Original Message-----\n"
            "From: Second Sender <second@example.test>\n"
            "Date: 2026-12-01T09:30:00\n"
            "Subject: Older email\n\n"
            "Oldest text.\n"
        )
        item.add_alternative("<p>Alternative view that cannot create another message.</p>", "html")
        record = self.ingest_message(item)
        thread = record["thread"]
        self.assertEqual(len(record["bodies"]), 2)
        current, earlier, oldest = thread["entries"]
        self.assertEqual([entry["position"] for entry in thread["entries"]], [0, 1, 2])
        self.assertEqual(thread["source"]["source_id"], record["source_id"])
        self.assertEqual(thread["source"]["representation"], "decoded_body")
        part = next(
            part
            for part in record["bodies"]
            if part["part_index"] == thread["source"]["part_index"]
        )
        for entry, expected in zip(
            (current, earlier, oldest), ("Current text with £.", "Earlier text.", "Oldest text.")
        ):
            start, end = entry["body_span"]
            self.assertEqual(part["text"][start:end].strip(), expected)
        start, end = earlier["header_span"]
        self.assertTrue(part["text"][start:end].startswith("-----Original Message-----"))
        self.assertEqual(earlier["headers"]["to"], "recipient@example.test")
        self.assertEqual(earlier["timestamp"], "2026-12-02T12:00:00+05:30")
        self.assertEqual(oldest["timestamp"], "2026-12-01T09:30:00")
        self.assertEqual(current["timestamp"], "2026-12-03T12:00:00+05:30")

    def test_html_only_projection_handles_block_headers(self):
        item = message()
        item.set_content(
            "<html><head><style>ignore-hidden</style></head>"
            "<body><p>Current &amp; visible.</p><div id='divRplyFwdMsg'>"
            "<p><b>From:</b> Example Sender</p>"
            "<p><b>Sent:</b> Tue, 01 Dec 2026 09:30:00 +0000</p>"
            "<p><b>Subject:</b> Prior subject</p>"
            "</div><p>Prior visible text.</p></body></html>",
            subtype="html",
        )
        thread = self.ingest_message(item)["thread"]
        source = thread["source"]
        self.assertEqual(source["representation"], "html_text_projection")
        text = source["projected_text"]
        self.assertNotIn("ignore-hidden", text)
        current, quoted = thread["entries"]
        start, end = current["body_span"]
        self.assertEqual(text[start:end].strip(), "Current & visible.")
        start, end = quoted["body_span"]
        self.assertEqual(text[start:end].strip(), "Prior visible text.")
        self.assertEqual(quoted["headers"]["from"], "Example Sender")

    def test_reply_attribution_requires_prefixed_quotation(self):
        item = message()
        item.set_content(
            "On an ordinary day the author wrote:\nNarrative continuation.\n\n"
            "On Tue, Dec 1, 2026, Earlier Sender <prior@example.test> wrote:\n"
            "> Prior text.\n"
        )
        current, quoted = self.ingest_message(item)["thread"]["entries"]
        self.assertEqual(current["kind"], "current")
        self.assertIn("prior@example.test", quoted["headers"]["attribution"])
        self.assertIsNone(quoted["timestamp"])

    def test_lone_from_label_and_attached_email_are_not_a_thread(self):
        item = message()
        item.set_content("From: a label used by the template\nSubject: no sent date\n")
        attached = message()
        attached.set_content("Independent attached message.")
        item.add_attachment(attached)
        record = self.ingest_message(item)
        self.assertEqual(len(record["thread"]["entries"]), 1)
        self.assertNotEqual(
            record["thread"]["source"]["part_index"], record["bodies"][-1]["part_index"]
        )

    def test_malformed_html_retains_body_without_inventing_quotes(self):
        item = message()
        item.set_content("<p>Visible text.</p><![unrecognized]>", subtype="html")
        (entry,) = self.ingest_message(item)["thread"]["entries"]
        self.assertEqual(entry["kind"], "current")

        with patch(
            "review_pipeline.threads._HTMLProjection.feed", side_effect=ValueError("invalid HTML")
        ):
            record = self.ingest_message(item)
        thread = record["thread"]
        (entry,) = thread["entries"]
        self.assertEqual(thread["source"]["representation"], "decoded_body")
        self.assertEqual(thread["source"]["projection_status"], "malformed_html")
        self.assertEqual(entry["body_span"], [0, len(record["bodies"][0]["text"])])

    def test_missing_primary_body_preserves_envelope(self):
        item = message()
        item.add_attachment(b"synthetic bytes", maintype="application", subtype="pdf")
        thread = self.ingest_message(item)["thread"]
        (current,) = thread["entries"]
        self.assertEqual(current["headers"]["subject"], "Synthetic thread")
        self.assertIsNone(current["body_span"])
        self.assertNotIn("part_index", thread["source"])
