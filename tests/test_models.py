import io
import json
import os
import unittest
from unittest.mock import patch

from review_pipeline import models


class LocalModelTests(unittest.TestCase):
    def test_compose_transport_targets_only_the_fixed_internal_service(self):
        response = io.BytesIO(b'{"models":[]}')
        with (
            patch.dict(os.environ, {"PROJECT0_MODEL_RUNTIME": "compose"}),
            patch.object(models._LOCAL_OPEN, "open", return_value=response) as connect,
        ):
            self.assertEqual(models._request("tags"), {"models": []})
        self.assertEqual(connect.call_args.args[0].full_url, "http://ollama:11434/api/tags")

    def test_transport_rejects_arbitrary_remote_hosts(self):
        with (
            patch.dict(os.environ, {"PROJECT0_MODEL_RUNTIME": "https://example.test"}),
            patch.object(models._LOCAL_OPEN, "open") as connect,
        ):
            with self.assertRaisesRegex(ValueError, "unknown local model runtime"):
                models._request("tags")
        connect.assert_not_called()

    def test_remote_models_are_rejected_before_any_inference(self):
        inventory = {
            "models": [
                {"name": "test:latest", "digest": "a" * 64, "remote_host": "https://example.test"},
            ]
        }
        with patch.object(models, "_request", return_value=inventory) as request:
            with self.assertRaisesRegex(ValueError, "not installed locally"):
                models._confirm_local("test")
        request.assert_called_once_with("tags")

    def test_proposal_uses_structured_local_response_contract(self):
        inventory = {"models": [{"name": "test:latest", "digest": "a" * 64}]}
        payload = {"claims": [{"kind": "quote", "source_id": "p1:0", "quote": "£5"}]}
        response = {"message": {"content": json.dumps(payload)}}
        with (
            patch.dict(os.environ, {"PROJECT0_ANSWER_MODEL": "test"}),
            patch.object(models, "_request", side_effect=[inventory, response]) as request,
        ):
            self.assertEqual(
                models.propose("What is the value?", [{"id": "p1:0", "text": "£5"}]), payload
            )
        route, args = request.call_args.args
        self.assertEqual(route, "chat")
        self.assertEqual(args["format"]["required"], ["claims"])
