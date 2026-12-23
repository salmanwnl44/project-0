import unittest

from review_pipeline.layout import reconstruct_layout


def word(text, left, top, width=None):
    width = width or len(text) * 5
    layout = [left, top, left + width, top + 10]
    return {"text": text, "bbox": layout, "layout_bbox": layout, "source": "ocr"}


class LayoutTests(unittest.TestCase):
    def test_table_candidates_keep_headers_regions_and_signed_amounts(self):
        words = [
            word("2026", 150, 10),
            word("2025", 250, 10),
            word("Net", 10, 29),
            word("assets", 31, 29),
            word("£125k", 145, 29),
            word("(£30k)", 240, 29),
            word("Notes:", 10, 48),
            word("restated", 50, 48),
        ]
        units, flags = reconstruct_layout(words)
        row, note = units
        self.assertEqual(row["label"], "Net assets")
        self.assertEqual(row["header_bbox"], [150, 10, 270, 20])
        self.assertEqual(
            [(cell["header"], cell["value"], cell["unit"]) for cell in row["cells"]],
            [("2026", "125000", "GBP"), ("2025", "-30000", "GBP")],
        )
        self.assertEqual(note["kind"], "footnote_candidate")
        self.assertIn("table_context_requires_review", flags)

    def test_figure_captions_are_evidence_but_values_stay_unproven(self):
        words = [
            word("Figure", 10, 5),
            word("1", 48, 5),
            word("Spending", 60, 5),
            word("Budget", 10, 30),
            word("series", 50, 30),
            word("GBP10", 95, 30),
        ]
        (caption, label), flags = reconstruct_layout(words)
        self.assertEqual(caption["kind"], "figure_caption")
        self.assertEqual(caption["id"], "1")
        self.assertEqual(label["figure_id"], "1")
        self.assertEqual(label["caption_bbox"], caption["bbox"])
        self.assertEqual(label["candidate_value"], {"value": "10", "unit": "GBP"})
        self.assertIn("figure_series_and_values_require_review", flags)

    def test_prose_with_years_does_not_create_table(self):
        words = [
            word("From", 10, 20),
            word("2026", 35, 20),
            word("to", 63, 20),
            word("2025", 75, 20),
            word("figures", 100, 20),
        ]
        self.assertEqual(reconstruct_layout(words), ([], []))
