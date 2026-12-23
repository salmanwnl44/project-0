import unittest

from review_pipeline.layout import continued_tables, reconstruct_layout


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

    def test_explicit_adjacent_continuation_links_original_headers(self):
        header_words = [
            word("Table", 10, 5),
            word("1", 43, 5),
            word("Financial", 55, 5),
            word("2026", 150, 23),
            word("2025", 250, 23),
            word("Assets", 10, 42),
            word("£125k", 145, 42),
            word("£30k", 245, 42),
        ]
        follow_words = [
            word("Table", 10, 5),
            word("1", 43, 5),
            word("(continued)", 55, 5),
            word("Liabilities", 10, 23),
            word("£40k", 145, 23),
            word("£20k", 245, 23),
        ]
        prior_rows, _ = reconstruct_layout(header_words, page=1)
        recovered, known = continued_tables(
            {"page": 1, "units": prior_rows, "words": header_words}, {}
        )
        self.assertEqual(recovered, [])
        follow_rows, _ = reconstruct_layout(follow_words, page=2)
        recovered, known_again = continued_tables(
            {"page": 2, "units": follow_rows, "words": follow_words}, known
        )
        (row,) = recovered
        self.assertEqual(row["table_id"], "1")
        self.assertEqual(row["header_page"], 1)
        self.assertEqual([cell["header"] for cell in row["cells"]], ["2026", "2025"])
        self.assertEqual(known_again["1"], known["1"])
        follow_words[1] = word("2", 43, 5)
        missing, _ = continued_tables({"page": 2, "units": [], "words": follow_words}, known)
        self.assertEqual(missing, [])

    def test_figure_value_candidate_has_separate_printed_regions(self):
        words = [
            word("Figure", 10, 5),
            word("2", 47, 5),
            word("Budget", 63, 5),
            word("Forecast", 10, 35),
            word("GBP11", 150, 35),
        ]
        (caption, value), flags = reconstruct_layout(words)
        self.assertEqual(value["figure_id"], "2")
        self.assertEqual(value["caption_bbox"], caption["bbox"])
        self.assertEqual(value["label_bbox"], [10, 35, 50, 45])
        self.assertEqual(value["value_bbox"], [150, 35, 175, 45])
        self.assertEqual(value["candidate_value"], {"value": "11", "unit": "GBP"})
        self.assertIn("figure_series_and_values_require_review", flags)
