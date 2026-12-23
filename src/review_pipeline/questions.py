"""Select a numbered assessment list from the current email body."""

import re

_NUMBER = re.compile(
    r"^[ \t]*(?:Q(?:uestion)?[ \t]*)?(?:(?P<plain>\d{1,2})[.):-]|"
    r"\((?P<paren>\d{1,2})\))[ \t]+(?P<text>\S.*)$",
    re.IGNORECASE,
)


def selected_email_body(delivery: dict) -> str:
    source = delivery["thread"]["source"]
    projected = source.get("projected_text")
    if projected is not None:
        return projected
    return next(
        (
            part["text"]
            for part in delivery["bodies"]
            if part["part_index"] == source.get("part_index")
        ),
        "",
    )


def numbered_questions(delivery: dict, *, expected: int | None = None) -> list[dict]:
    """Select one unambiguous sequence; preserve exact text and logical source spans."""
    thread = delivery["thread"]
    current = thread["entries"][0]
    if current["body_span"] is None:
        raise ValueError("no current email body available for question extraction")
    body_start, body_end = current["body_span"]
    body = selected_email_body(delivery)
    if not 0 <= body_start <= body_end <= len(body):
        raise ValueError("invalid current email source span")

    runs = []
    run = []
    position = body_start
    for line in body[body_start:body_end].splitlines(keepends=True):
        match = _NUMBER.fullmatch(line.rstrip("\r\n"))
        if match:
            number = int(match["plain"] or match["paren"])
            if number == 1:
                if run:
                    runs.append(run)
                run = []
            if number == len(run) + 1:
                run.append(
                    {
                        "number": number,
                        "start": position + match.start("text"),
                        "end": position + len(line.rstrip("\r\n")),
                    }
                )
            elif run:
                runs.append(run)
                run = []
        elif run and line.strip() and line.startswith(("  ", "\t")):
            run[-1]["end"] = position + len(line.rstrip("\r\n"))
        elif run and line.strip():
            runs.append(run)
            run = []
        position += len(line)
    if run:
        runs.append(run)
    viable = [entry for entry in runs if len(entry) >= 2]
    if expected is not None:
        viable = [entry for entry in viable if len(entry) == expected]
    if not viable:
        raise ValueError("no complete numbered question list in the current message")
    longest = max(map(len, viable))
    candidates = [entry for entry in viable if len(entry) == longest]
    if len(candidates) != 1:
        raise ValueError("ambiguous numbered question list in the current message")

    source = thread["source"]
    return [
        {
            "number": item["number"],
            "question": body[item["start"] : item["end"]].strip(),
            "citation": {
                "email_id": delivery["source_id"],
                "position": 0,
                "part_index": source["part_index"],
                "representation": source["representation"],
                "body_span": [item["start"], item["end"]],
            },
        }
        for item in candidates[0]
    ]
