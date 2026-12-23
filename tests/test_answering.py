import unittest

from review_pipeline.answering import _fallback, verify_claims
from review_pipeline.models import embed_texts


def unit(identifier, text, page=1):
    return {
        "id": identifier,
        "text": text,
        "kind": "line",
        "citation": {"physical_page": page, "bbox": [1, 2, 3, 4]},
    }


class AnswerTests(unittest.TestCase):
    def test_source_quote_is_exact_and_cited(self):
        sources = [unit("p1:0", "Net revenue was £125.")]
        question = "What was net revenue?"
        claims, rejected = verify_claims(question, sources, _fallback(question, sources))
        self.assertEqual(rejected, 0)
        self.assertEqual(claims[0]["text"], "Net revenue was £125.")
        self.assertEqual(claims[0]["citations"][0]["physical_page"], 1)

    def test_duplicate_or_unrelated_evidence_does_not_invent_answer(self):
        sources = [unit("p1:0", "Net revenue £125"), unit("p1:1", "Net revenue £180")]
        self.assertEqual(_fallback("Net revenue", sources), [])
        claims, rejected = verify_claims(
            "Net revenue",
            sources,
            [
                {"kind": "quote", "source_id": "p9:0", "quote": "Net revenue £125"},
                {"kind": "quote", "source_id": "p1:0", "quote": "Net revenue £225"},
            ],
        )
        self.assertEqual(claims, [])
        self.assertEqual(rejected, 2)

    def test_calculation_uses_signed_and_scaled_source_amounts(self):
        sources = [unit("p1:0", "Net revenue £1.25m"), unit("p2:0", "Net revenue (£0.25m)", 2)]
        proposed = [
            {
                "kind": "calculation",
                "operation": "difference",
                "operands": [
                    {"source_id": "p1:0", "value": "£1.25m"},
                    {"source_id": "p2:0", "value": "(£0.25m)"},
                ],
            }
        ]
        claims, rejected = verify_claims("Net revenue difference", sources, proposed)
        self.assertEqual(rejected, 0)
        self.assertEqual(claims[0]["normalized_value"], "1500000")
        self.assertEqual(claims[0]["unit"], "GBP")

    def test_financial_verifier_rejects_substrings_and_zero_base(self):
        sources = [unit("p1:0", "Net revenue £125"), unit("p2:0", "Net revenue £0", 2)]
        claim = {
            "kind": "calculation",
            "operation": "percent_change",
            "operands": [
                {"source_id": "p1:0", "value": "£12"},
                {"source_id": "p2:0", "value": "£0"},
            ],
        }
        self.assertEqual(verify_claims("Net revenue change", sources, [claim]), ([], 1))
        claim["operands"][0]["value"] = "£125"
        self.assertEqual(verify_claims("Net revenue change", sources, [claim]), ([], 1))

    def test_local_vectors_are_deterministic_and_dimensioned(self):
        first, second = embed_texts(["Group revenue", "Group revenue"], "lexical-feature-hash-v1")
        self.assertEqual(first, second)
        self.assertEqual(len(first.strip("[]").split(",")), 384)

    def test_assessment_prompt_is_never_answer_evidence(self):
        prompt = {**unit("e0:3", "1. Net revenue"), "kind": "email_question"}
        content = unit("p1:0", "Net revenue £125")
        candidates = [prompt, content]
        question = "Net revenue"
        assertions = _fallback(question, candidates)
        self.assertEqual(assertions[0]["source_id"], "p1:0")
        self.assertEqual(_fallback(question, [prompt]), [])
        rejected = [{"kind": "quote", "source_id": "e0:3", "quote": "1. Net revenue"}]
        self.assertEqual(verify_claims(question, candidates, rejected), ([], 1))

    def test_unverified_figure_association_is_never_a_verified_claim(self):
        figure = {**unit("p1:0", "Forecast | GBP11"), "kind": "figure_value_candidate"}
        self.assertEqual(_fallback("Forecast", [figure]), [])
        claim = {"kind": "quote", "source_id": "p1:0", "quote": figure["text"]}
        self.assertEqual(verify_claims("Forecast", [figure], [claim]), ([], 1))
