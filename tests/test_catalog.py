import json
import unittest
from decimal import Decimal

from review_pipeline.catalog import _typed_facts
from review_pipeline.financial import named_periods, named_scopes


class FactTests(unittest.TestCase):
    def test_structured_facts_keep_period_unit_and_scope(self):
        metadata = {
            "unit": {
                "cells": [
                    {"text": "Group net assets", "header": "Item"},
                    {"text": "(£125k)", "header": "2025–26"},
                    {"text": "2025", "header": "2025"},
                ]
            }
        }
        input_units = [
            ("revision", "p1:0", "table_row", 1, "Group net assets", json.dumps(metadata)),
            ("revision", "p1:1", "line", 1, "Group net assets", json.dumps(metadata)),
        ]
        self.assertEqual(
            _typed_facts(input_units),
            [("revision", "p1:0", 1, "group", "2025-26", Decimal("-125000"), "GBP", "(£125k)")],
        )

    def test_periods_and_scopes_preserve_distinct_entities(self):
        self.assertEqual(named_periods("Budget 2025/26 and 2024"), {"2025-26", "2024"})
        self.assertEqual(named_scopes("Core Department and Group"), {"core_department", "group"})
