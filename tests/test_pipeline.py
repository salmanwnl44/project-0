import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from review_pipeline.pipeline import run_pipeline

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic.eml"


class PipelineTests(unittest.TestCase):
    def test_held_pipeline_preserves_run_receipt_without_invoking_extraction(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("review_pipeline.scanning.shutil.which", return_value=None),
            patch("review_pipeline.pipeline.process_pdf") as extraction,
        ):
            root = Path(directory)
            result = run_pipeline(root, FIXTURE, [])
            self.assertEqual(result["status"], "held")
            self.assertEqual(result["stage"], "scan")
            path = root / "runs" / f"{result['run_id']}.json"
            self.assertEqual(json.loads(path.read_bytes()), result)
        extraction.assert_not_called()
