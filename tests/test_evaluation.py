import unittest

from review_pipeline.evaluation import _compare_pages, _matches


class EvaluationTests(unittest.TestCase):
    def test_grade_table_relationships_and_prior_page_header_citation(self):
        unit = {
            "kind": "table_row_candidate",
            "text": "Synthetic liabilities | 2026: GBP80 | 2025: GBP70",
            "unit": {
                "table_id": "1",
                "cells": [
                    {"header": "2026", "value": "80", "bbox": [2, 3, 4, 5]},
                    {"header": "2025", "value": "70", "bbox": [4, 3, 6, 5]},
                ],
            },
            "citation": {
                "physical_page": 2,
                "header_context": {
                    "physical_page": 1,
                    "render_sha256": "synthetic",
                },
            },
        }
        reference = [
            {"page": 1, "units": []},
            {
                "page": 2,
                "units": [
                    {
                        "kind": unit["kind"],
                        "text": unit["text"],
                        "unit": {
                            "table_id": "1",
                            "cells": [
                                {"header": "2026", "value": "80"},
                                {"header": "2025", "value": "70"},
                            ],
                        },
                        "citation": {"header_context": {"physical_page": 1}},
                    }
                ],
            },
        ]
        score = _compare_pages(reference, {1, 2}, {2: [unit]})
        self.assertEqual(score["status"], "passed")
        reference[1]["units"][0]["unit"]["cells"][1]["header"] = "2024"
        score = _compare_pages(reference, {1, 2}, {2: [unit]})
        self.assertEqual(score["status"], "failed")
        self.assertEqual(score["matched"], 0)
        self.assertEqual(score["unexpected"], 1)

    def test_calculation_and_nested_citation_are_independently_checkable(self):
        actual = {
            "kind": "calculation",
            "normalized_value": "10",
            "unit": "GBP",
            "calculation": {
                "operation": "difference",
                "operands": [
                    {"raw": "£80", "normalized": "80"},
                    {"raw": "£70", "normalized": "70"},
                ],
            },
            "citations": [{"physical_page": 2, "header_context": {"physical_page": 1}}],
        }
        expected = {
            "kind": "calculation",
            "normalized_value": "10",
            "unit": "GBP",
            "calculation": {"operation": "difference"},
            "citations": [{"physical_page": 2, "header_context": {"physical_page": 1}}],
        }
        self.assertTrue(_matches(expected, actual))
        expected["calculation"]["operation"] = "sum"
        self.assertFalse(_matches(expected, actual))
