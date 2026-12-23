"""Derive inspectable structured candidates from positioned words."""

import re
from statistics import median

from review_pipeline.financial import parse_amount, render_decimal

_PERIOD = re.compile(r"^(?:19|20)\d{2}(?:\s*[-–/]\s*\d{2,4})?$")
_COLUMN = re.compile(
    r"^(?:actual|budget|estimate|outturn|variance|saving(?:/excess)?|excess)$", re.I
)
_CAPTION = re.compile(r"^(?P<kind>figure|chart|graph|table)\s+(?P<id>[\w.\-]+)\b", re.I)
_CONTINUED = re.compile(r"\b(?:continued\b|cont\.)", re.I)
_FIGURE_ROLE = re.compile(r"\b(legend|series|x.axis|y.axis|source)\b", re.I)
_FOOTNOTE = re.compile(r"^(?:notes?:|\*{1,3}\s|\[(?:\d+|[a-z])\]\s)", re.I)


def _union(boxes: list[list[float]]) -> list[float]:
    return [
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    ]


def _groups(words: list[dict]) -> list[list[dict]]:
    bands = []
    for word in sorted(words, key=lambda item: (item["layout_bbox"][1], item["layout_bbox"][0])):
        _, top, _, bottom = word["layout_bbox"]
        middle = (top + bottom) / 2
        height = max(bottom - top, 1)
        if not bands or abs(middle - bands[-1][0]) > max(height, bands[-1][1]) * 0.48:
            bands.append((middle, height, [word]))
        else:
            bands[-1][2].append(word)
    return [row for _, _, row in bands]


def _cells(words: list[dict]) -> list[dict]:
    height = median(max(1, word["layout_bbox"][3] - word["layout_bbox"][1]) for word in words)
    cells = []
    for word in sorted(words, key=lambda item: item["layout_bbox"][0]):
        if not cells or word["layout_bbox"][0] - cells[-1][-1]["layout_bbox"][2] >= max(
            11, height * 1.2
        ):
            cells.append([word])
        else:
            cells[-1].append(word)
    return [
        {
            "text": " ".join(word["text"] for word in cell),
            "bbox": _union([word["bbox"] for word in cell]),
            "layout_bbox": _union([word["layout_bbox"] for word in cell]),
        }
        for cell in cells
    ]


def _amount(text: str) -> dict | None:
    try:
        value, unit = parse_amount(text)
    except ValueError:
        return None
    return {"value": render_decimal(value), "unit": unit}


def _header(text: str) -> bool:
    return bool(_PERIOD.fullmatch(text) or _COLUMN.fullmatch(text))


def _fit_columns(row: list[dict], headings: list[dict]) -> list[dict] | None:
    if len(row) < 3:
        return None
    output = []
    occupied = set()
    for cell in row[1:]:
        parsed = _amount(cell["text"])
        if parsed is None:
            continue
        right = cell["layout_bbox"][2]
        center = sum(cell["layout_bbox"][::2]) / 2
        distances = []
        for heading in headings:
            left, _, end, _ = heading["layout_bbox"]
            distances.append(min(abs(right - end), abs(center - (left + end) / 2)))
        column = min(range(len(distances)), key=distances.__getitem__)
        if distances[column] > 25 or column in occupied:
            return None
        occupied.add(column)
        output.append({**cell, "header": headings[column]["text"], **parsed})
    return output if len(output) >= 2 else None


def reconstruct_layout(
    words: list[dict],
    *,
    page: int | None = None,
    preceding: dict[str, dict] | None = None,
) -> tuple[list[dict], list[str]]:
    """Preserve table/figure candidates without guessing unobserved relationships."""
    if not words:
        return [], []
    structured = []
    flags = set()
    headings = []
    header_bbox = None
    header_page = page
    table_id = None
    active_figure = None
    for words_in_row in _groups(words):
        cells = _cells(words_in_row)
        text = " ".join(cell["text"] for cell in cells)
        box = _union([cell["bbox"] for cell in cells])
        layout_box = _union([cell["layout_bbox"] for cell in cells])
        if caption := _CAPTION.match(text):
            kind = caption["kind"].lower()
            structured.append(
                {
                    "kind": f"{'table' if kind == 'table' else 'figure'}_caption",
                    "id": caption["id"],
                    "text": text,
                    "bbox": box,
                    "source": words_in_row[0]["source"],
                }
            )
            if kind != "table":
                flags.add("figure_series_and_values_require_review")
                active_figure = (caption["id"], box, layout_box[3])
            else:
                active_figure = None
            headings = []
            header_bbox = None
            header_page = page
            table_id = caption["id"] if kind == "table" else None
            if table_id and _CONTINUED.search(text[caption.end() :]):
                origin = (preceding or {}).get(table_id.casefold())
                if origin is not None:
                    headings = origin["column_headings"]
                    header_bbox = origin["header_bbox"]
                    header_page = origin["header_page"]
            continue
        if active_figure and layout_box[1] - active_figure[2] > 200:
            active_figure = None
        if active_figure and (role := _FIGURE_ROLE.search(text)):
            last_amount = _amount(cells[-1]["text"])
            if last_amount is None:
                last_amount = _amount(
                    max(words_in_row, key=lambda word: word["layout_bbox"][2])["text"]
                )
            structured.append(
                {
                    "kind": "figure_label_candidate",
                    "figure_id": active_figure[0],
                    "caption_bbox": active_figure[1],
                    "observed_role": role[0].casefold(),
                    "candidate_value": last_amount,
                    "text": text,
                    "bbox": box,
                    "source": words_in_row[0]["source"],
                }
            )
            continue
        if active_figure and len(cells) == 2:
            label, value = cells
            printed = _amount(value["text"])
            if (
                printed
                and _amount(label["text"]) is None
                and any(character.isalpha() for character in label["text"])
            ):
                structured.append(
                    {
                        "kind": "figure_value_candidate",
                        "figure_id": active_figure[0],
                        "caption_bbox": active_figure[1],
                        "text": f"{label['text']} | {value['text']}",
                        "bbox": box,
                        "label_bbox": label["bbox"],
                        "value_bbox": value["bbox"],
                        "raw_value": value["text"],
                        "candidate_value": printed,
                        "source": words_in_row[0]["source"],
                        "association": "positions_on_same_line",
                    }
                )
                continue
        if _FOOTNOTE.match(text):
            structured.append(
                {
                    "kind": "footnote_candidate",
                    "text": text,
                    "bbox": box,
                    "source": words_in_row[0]["source"],
                }
            )
            flags.add("footnote_association_requires_review")
            continue
        names = [cell for cell in cells if _header(cell["text"])]
        if len(names) >= 2:
            headings = names
            header_bbox = box
            header_page = page
            continue
        if not headings:
            continue
        measures = _fit_columns(cells, headings)
        if measures is None:
            headings = []
            continue
        structured.append(
            {
                "kind": "table_row_candidate",
                "label": cells[0]["text"],
                "text": cells[0]["text"]
                + " | "
                + " | ".join(f"{measure['header']}: {measure['text']}" for measure in measures),
                "bbox": box,
                "header_bbox": header_bbox,
                "header_page": header_page,
                "table_id": table_id,
                "column_headings": headings,
                "cells": measures,
                "source": words_in_row[0]["source"],
            }
        )
        flags.add("table_context_requires_review")
    return structured, sorted(flags)


def continued_tables(page_record: dict, preceding: dict[str, dict]) -> tuple[list[dict], dict]:
    """Return new rows for explicit continuations and unambiguous contexts for the next page."""
    number = page_record["page"]
    # Input contexts are rebuilt on each successive page, so a missing page or
    # unidentified table cannot silently lend its headers to a later one.
    recovered = []
    original_rows = [row for row in page_record["units"] if row["kind"] == "table_row_candidate"]
    if preceding:
        visual = [word for word in page_record["words"] if word["source"] == "ocr"]
        candidates, _ = reconstruct_layout(visual, page=number, preceding=preceding)
        original_boxes = {tuple(row["bbox"]) for row in original_rows}
        recovered = [
            row
            for row in candidates
            if row["kind"] == "table_row_candidate"
            and row["header_page"] not in {None, number}
            and tuple(row["bbox"]) not in original_boxes
        ]
    contexts = {}
    ambiguous = set()
    for row in [*original_rows, *recovered]:
        identifier = row.get("table_id")
        if not identifier or not row.get("column_headings") or not row.get("header_page"):
            continue
        key = identifier.casefold()
        context = {field: row[field] for field in ("column_headings", "header_bbox", "header_page")}
        if key in contexts and contexts[key] != context:
            ambiguous.add(key)
        contexts[key] = context
    for key in ambiguous:
        contexts.pop(key, None)
    return recovered, contexts
