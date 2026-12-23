"""Parse and normalize literal financial values without guessing context."""

import re
from decimal import Decimal, localcontext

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


def parse_amount(value: str) -> tuple[Decimal, str]:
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
        with localcontext() as context:
            context.prec = 48
            number *= _SCALES.get(scale, Decimal(1))
    return number, unit


def has_literal_amount(text: str, raw: str) -> bool:
    return any(match[0].strip() == raw.strip() for match in _AMOUNT.finditer(text))


def render_decimal(value: Decimal) -> str:
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


_SCOPE_PATTERN = re.compile(r"\b(core department|departmental group|group)\b", re.I)
_PERIOD_PATTERN = re.compile(r"\b((?:19|20)\d{2}(?:\s*[-–/]\s*\d{2,4})?)\b")


def named_scopes(text: str) -> set[str]:
    return {
        "group" if value.casefold().endswith("group") else "core_department"
        for value in _SCOPE_PATTERN.findall(text)
    }


def named_periods(text: str) -> set[str]:
    return {
        re.sub(r"\s+", "", value).replace("–", "-").replace("/", "-")
        for value in _PERIOD_PATTERN.findall(text)
    }
