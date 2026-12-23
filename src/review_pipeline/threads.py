"""Find quoted message boundaries while preserving decoded-body offsets."""

import re
from datetime import datetime
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

_HEADER = re.compile(r"^(from|sent|date|to|cc|bcc|subject):[ \t]*(.*)$", re.I)
_SEPARATOR = re.compile(
    r"^(?:-{2,}\s*(?:original|forwarded) message\s*-{2,}|begin forwarded message:)$",
    re.I,
)
_ATTRIBUTION = re.compile(r"^On (?P<attribution>.+) wrote:$", re.I)
_QUOTE = re.compile(r"^\s*(?:>[ \t]*)+")
_BLOCKS = {
    "blockquote",
    "br",
    "div",
    "h1",
    "h2",
    "h3",
    "hr",
    "li",
    "p",
    "pre",
    "table",
    "tr",
}


class _HTMLProjection(HTMLParser):
    """Make a deterministic text projection without loading linked resources."""

    def __init__(self) -> None:
        super().__init__()
        self.fragments: list[str] = []
        self.hidden: list[str] = []
        self.preformatted = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"head", "script", "style"}:
            self.hidden.append(tag)
        if not self.hidden:
            if tag in _BLOCKS:
                self.fragments.append("\n")
            if tag == "pre":
                self.preformatted += 1

    def handle_endtag(self, tag: str) -> None:
        if self.hidden:
            if self.hidden[-1] == tag:
                self.hidden.pop()
            return
        if tag == "pre" and self.preformatted:
            self.preformatted -= 1
        if tag in _BLOCKS:
            self.fragments.append("\n")
        if tag in {"td", "th"}:
            self.fragments.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            if not self.preformatted:
                data = re.sub(r"\s+", " ", data)
            self.fragments.append(data)

    def text(self) -> str:
        return "".join(self.fragments)


def _line_text(line: str) -> str:
    return _QUOTE.sub("", line, count=1).strip()


def _timestamp(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).isoformat()
    except (TypeError, ValueError, OverflowError):
        if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", value):
            try:
                return datetime.fromisoformat(value).isoformat()
            except ValueError:
                pass
        return None


def _header_block(lines: list[str], start: int) -> tuple[int, dict[str, str]]:
    """Require a coherent header set rather than a body line labelled From."""
    headers: dict[str, str] = {}
    cursor = start
    while cursor < len(lines):
        candidate = cursor
        while candidate < len(lines) and not _line_text(lines[candidate]):
            candidate += 1
        if candidate == len(lines):
            break
        match = _HEADER.fullmatch(_line_text(lines[candidate]))
        if not match:
            break
        field, value = match[1].lower(), match[2]
        if field in headers:
            break
        headers[field] = value
        cursor = candidate + 1

    if (
        headers.get("from")
        and (headers.get("sent") or headers.get("date"))
        and ("to" in headers or "subject" in headers)
    ):
        return cursor, headers
    return start, {}


def _quoted_messages(text: str) -> list[dict]:
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    entries: list[dict] = []
    cursor = 0
    while cursor < len(lines):
        start = cursor
        line = _line_text(lines[cursor])
        if _SEPARATOR.fullmatch(line):
            cursor += 1
            while cursor < len(lines) and not _line_text(lines[cursor]):
                cursor += 1
        if cursor == len(lines):
            break
        first = _line_text(lines[cursor])
        match = _HEADER.fullmatch(first)
        end = cursor
        headers = {}
        if match and match[1].lower() == "from":
            end, headers = _header_block(lines, cursor)
        if not headers:
            # A reply attribution is only a boundary when followed by quoted text.
            attribution = _ATTRIBUTION.fullmatch(first)
            if attribution:
                following = cursor + 1
                while following < len(lines) and not _line_text(lines[following]):
                    following += 1
                if following < len(lines) and _QUOTE.match(lines[following]):
                    headers = {"attribution": attribution["attribution"]}
                    end = cursor + 1
        if headers:
            entries.append(
                {
                    "kind": "quoted",
                    "header_span": [offsets[start], offsets[end]],
                    "headers": headers,
                    "timestamp": _timestamp(headers.get("sent") or headers.get("date")),
                }
            )
        cursor = max(cursor + 1, end)
    return entries


def build_thread(message: EmailMessage, bodies_by_part: dict[int, dict], source_id: str) -> dict:
    """Use one body alternative and return ordered entries with exclusive spans."""
    source = {"source_id": source_id, "offset_unit": "unicode_code_point"}
    body = None
    for subtype in ("plain", "html"):
        part = message.get_body(preferencelist=(subtype,))
        candidate = bodies_by_part.get(id(part))
        if candidate and candidate["text"].strip():
            body = candidate
            break

    current_headers = {
        field: ", ".join(str(value) for value in values)
        for field in ("from", "date", "to", "cc", "bcc", "subject", "message-id")
        if (values := message.get_all(field))
    }
    current = {
        "kind": "current",
        "headers": current_headers,
        "timestamp": _timestamp(current_headers.get("date")),
        "header_span": None,
        "body_span": None,
    }
    if body is None:
        return {"source": source, "entries": [{"position": 0, **current}]}

    text = body["text"]
    source["part_index"] = body["part_index"]
    source["representation"] = "decoded_body"
    if body["content_type"] == "text/html":
        projection = _HTMLProjection()
        try:
            projection.feed(text)
            projection.close()
        except (AssertionError, ValueError):
            source["projection_status"] = "malformed_html"
            current["body_span"] = [0, len(text)]
            return {"source": source, "entries": [{"position": 0, **current}]}
        text = projection.text()
        source["representation"] = "html_text_projection"
        source["projected_text"] = text

    entries = [current, *_quoted_messages(text)]
    for position, entry in enumerate(entries):
        start = 0 if position == 0 else entry["header_span"][1]
        stop = entries[position + 1]["header_span"][0] if position + 1 < len(entries) else len(text)
        entry["position"] = position
        entry["body_span"] = [start, stop]
    return {"source": source, "entries": entries}
