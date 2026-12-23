"""Verify source-bound quotations and deterministic financial calculations."""

import json
import re
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from uuid import uuid4

from review_pipeline.catalog import connect, retrieve
from review_pipeline.models import propose, tokens
from review_pipeline.storage import json_bytes, publish_bytes

_STOP = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "did",
    "do",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "many",
    "much",
    "of",
    "on",
    "or",
    "report",
    "show",
    "tell",
    "that",
    "the",
    "to",
    "was",
    "were",
    "what",
    "when",
    "where",
    "which",
    "who",
    "with",
    "you",
}
_CALC_WORDS = {"difference", "subtract", "sum", "ratio", "calculate", "change", "compare"}
_CURRENCY = {"£": "GBP", "$": "USD", "€": "EUR", "₹": "INR"}
_SCALES = {
    "k": Decimal("1e3"),
    "thousand": Decimal("1e3"),
    "m": Decimal("1e6"),
    "million": Decimal("1e6"),
    "bn": Decimal("1e9"),
    "billion": Decimal("1e9"),
}
_AMOUNT = re.compile(
    r"(?<![\w.,])(?P<open>\()?(?P<sign>[+\-−])?[ \t]*"
    r"(?P<currency>GBP|USD|INR|EUR|[$£€₹])?[ \t]*"
    r"(?P<number>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
    r"(?:[ \t]*(?P<scale>thousand|million|billion|k|m|bn|%))?"
    r"(?P<close>\))?(?!\w|[.,]\d)",
    re.IGNORECASE,
)


def _terms(text: str) -> set[str]:
    return {word for word in tokens(text) if word not in _STOP}


def _amount(value: str) -> tuple[Decimal, str]:
    value = value.strip()
    match = _AMOUNT.fullmatch(value)
    if not match or bool(match["open"]) != bool(match["close"]):
        raise ValueError("unsupported financial amount")
    literal = match["number"].replace(",", "")
    if len(literal) > 30 or (match["open"] and match["sign"]):
        raise ValueError("unsupported financial precision or sign")
    number = Decimal(literal)
    if match["sign"] in {"-", "−"} or match["open"]:
        number = -number
    currency = (match["currency"] or "").upper()
    unit = _CURRENCY.get(currency, currency) or "number"
    scale = (match["scale"] or "").lower()
    if scale == "%":
        if currency:
            raise ValueError("percentage has a currency")
        unit = "percent"
    else:
        number *= _SCALES.get(scale, Decimal(1))
    return number, unit


def _source_has_amount(text: str, raw: str) -> bool:
    return any(match[0].strip() == raw.strip() for match in _AMOUNT.finditer(text))


def _format(value: Decimal) -> str:
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _citation(unit: dict) -> dict:
    return {"evidence_id": unit["id"], **unit["citation"]}


def _verify(candidate: dict, by_id: dict, question_terms: set[str]) -> dict:
    if candidate["kind"] == "quote":
        unit = by_id[candidate["source_id"]]
        quote = candidate["quote"].strip()
        if (
            not quote
            or len(quote) > 800
            or quote not in unit["text"]
            or not question_terms.intersection(_terms(quote))
        ):
            raise ValueError("quotation is unsupported or unrelated")
        return {"kind": "quote", "text": quote, "citations": [_citation(unit)]}
    if candidate["kind"] != "calculation":
        raise ValueError("unknown claim format")

    operands = candidate["operands"]
    operation = candidate["operation"]
    if (
        operation not in {"sum", "difference", "percent_change"}
        or not isinstance(operands, list)
        or not 2 <= len(operands) <= 8
        or (operation != "sum" and len(operands) != 2)
    ):
        raise ValueError("invalid amount operation")
    values = []
    citations = []
    trace = []
    source_terms = set()
    for operand in operands:
        unit = by_id[operand["source_id"]]
        raw = operand["value"]
        if not _source_has_amount(unit["text"], raw):
            raise ValueError("operand is absent from the source unit")
        value, measure = _amount(raw)
        values.append((value, measure))
        citations.append(_citation(unit))
        trace.append({"source_id": unit["id"], "raw": raw, "normalized": _format(value)})
        source_terms.update(_terms(unit["text"]))
    if not question_terms.intersection(source_terms):
        raise ValueError("operands are unrelated to the question")
    measures = {measure for _, measure in values}
    if len(measures) != 1 or len({(x["source_id"], x["raw"]) for x in trace}) != len(trace):
        raise ValueError("operands have incompatible units or are duplicates")
    (result_unit,) = measures
    numbers = [number for number, _ in values]
    with localcontext() as context:
        context.prec = 48
        if operation == "sum":
            result = sum(numbers)
        elif operation == "difference":
            result = numbers[0] - numbers[1]
        else:
            if not numbers[1] or result_unit == "percent":
                raise ValueError("percentage change has an invalid denominator or unit")
            result = ((numbers[0] - numbers[1]) / numbers[1] * 100).quantize(Decimal("0.01"))
            result_unit = "percent"
    return {
        "kind": "calculation",
        "normalized_value": _format(result),
        "unit": result_unit,
        "calculation": {"operation": operation, "operands": trace},
        "citations": citations,
    }


def _fallback(question: str, candidates: list[dict]) -> list[dict]:
    terms = _terms(question)
    if not terms or not terms - _CALC_WORDS or terms & _CALC_WORDS:
        return []
    exact = [
        entry
        for entry in candidates
        if terms <= _terms(entry["text"]) and len(entry["text"]) <= 800
    ]
    distinct = {entry["text"].casefold(): entry for entry in exact}
    # When independent excerpts differ, the deterministic fallback cannot resolve them.
    if len(distinct) != 1:
        return []
    (entry,) = distinct.values()
    return [{"kind": "quote", "source_id": entry["id"], "quote": entry["text"]}]


def verify_claims(question: str, candidates: list[dict], proposed: list[dict]) -> tuple:
    sources = {candidate["id"]: candidate for candidate in candidates}
    terms = _terms(question)
    claims = []
    rejected = 0
    for item in proposed[:20]:
        try:
            claim = _verify(item, sources, terms)
        except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation):
            rejected += 1
        else:
            if claim not in claims:
                claims.append(claim)
    return claims, rejected


def ask(root: Path, source_id: str, question: str) -> dict:
    question = question.strip()
    if not question or len(question) > 2000 or not re.fullmatch(r"[0-9a-f]{64}", source_id):
        raise ValueError("invalid source identifier or question")
    run_id = uuid4().hex
    with connect() as connection:
        revision, candidates = retrieve(connection, source_id, question)
        mode = "deterministic"
        try:
            proposal = (
                propose(
                    question,
                    [{key: item[key] for key in ("id", "kind", "text")} for item in candidates],
                )
                if candidates
                else None
            )
            if proposal is None:
                proposed = _fallback(question, candidates)
            else:
                proposed = proposal["claims"]
                if not isinstance(proposed, list):
                    raise ValueError("claims field is not a list")
                mode = "local_model"
        except (KeyError, TypeError, ValueError, OSError):
            proposed = _fallback(question, candidates)
            mode = "deterministic_after_model_error"
        claims, rejected = verify_claims(question, candidates, proposed)
        result = {
            "kind": "answer",
            "run_id": run_id,
            "source_id": source_id,
            "revision": revision,
            "question": question,
            "mode": mode,
            "status": "partial" if claims and rejected else "verified" if claims else "abstained",
            "claims": claims,
            "rejected_claims": rejected,
            "reason": None if claims else "insufficient_unambiguous_verified_evidence",
            "retrieved": [item["id"] for item in candidates],
        }
        connection.execute(
            "INSERT INTO review_answer (id,revision,question,result) VALUES (%s,%s,%s,%s::jsonb)",
            (run_id, revision, question, json.dumps(result)),
        )
    publish_bytes(root / "runs" / f"{run_id}.json", json_bytes(result))
    return result
