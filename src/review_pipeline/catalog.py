"""Publish and query durable, reconciled evidence revisions."""

import hashlib
import json
import os
import re
from importlib.resources import files
from pathlib import Path

from review_pipeline.financial import named_periods, named_scopes, parse_amount
from review_pipeline.layout import continued_tables
from review_pipeline.models import embed_texts, embedding_model, tokens
from review_pipeline.storage import digest_bytes, json_bytes


def read_record(root: Path, group: str, identifier: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{32}", identifier):
        raise ValueError("invalid run identifier")
    return json.loads((root / group / f"{identifier}.json").read_bytes())


def connect():
    try:
        import psycopg
    except ImportError as error:
        raise RuntimeError("psycopg_unavailable") from error
    try:
        return psycopg.connect(os.environ.get("PROJECT0_DATABASE_URL", ""), connect_timeout=10)
    except psycopg.Error as error:
        raise RuntimeError("database_connection_failed") from error


def _digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _evidence(
    root: Path, result: dict, delivery: dict, revision: str, assessment_questions: list[dict]
):
    expected_count = result["expected_pages"]
    units = []
    pages = []
    previous_tables = {}
    render_digests = {}
    for number in range(1, expected_count + 1):
        page = json.loads(
            (root / "extraction" / result["revision"] / f"{number:06}.json").read_bytes()
        )
        if page["page"] != number:
            raise ValueError("page census mismatch")
        digest = page["render_sha256"]
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("invalid render digest")
        if _digest_file(root / "renders" / f"{digest}.png") != digest:
            raise ValueError("page image no longer matches its digest")
        details = {key: value for key, value in page.items() if key not in {"units", "words"}}
        render_digests[number] = digest
        continuations, previous_tables = continued_tables(page, previous_tables)
        if continuations:
            details["cross_page_table_rows"] = len(continuations)
        pages.append((revision, number, digest, json.dumps(details)))
        for ordinal, unit in enumerate([*page["units"], *continuations]):
            text = unit["text"].strip()
            if text:
                citation = {
                    "physical_page": number,
                    "printed_label": page["printed_label"],
                    "bbox": unit["bbox"],
                    "render_sha256": digest,
                }
                header_page = unit.get("header_page")
                if header_page is not None and header_page != number:
                    citation["header_context"] = {
                        "physical_page": header_page,
                        "bbox": unit["header_bbox"],
                        "render_sha256": render_digests[header_page],
                    }
                units.append(
                    (
                        revision,
                        f"p{number}:{ordinal}",
                        unit["kind"],
                        number,
                        text,
                        json.dumps({"citation": citation, "unit": unit}),
                    )
                )

    thread = delivery.get("thread")
    if thread:
        projected = thread["source"].get("projected_text")
        part = next(
            (
                item
                for item in delivery["bodies"]
                if item["part_index"] == thread["source"].get("part_index")
            ),
            None,
        )
        document = projected if projected is not None else part["text"] if part else ""
        for entry in thread["entries"]:
            position = entry["position"]
            citation = {
                "email_id": delivery["source_id"],
                "position": position,
                "headers": entry["headers"],
                "timestamp": entry["timestamp"],
                "part_index": thread["source"].get("part_index"),
                "representation": thread["source"].get("representation"),
            }
            envelope = "\n".join(f"{key}: {value}" for key, value in entry["headers"].items())
            if envelope:
                units.append(
                    (
                        revision,
                        f"e{position}:headers",
                        "email_header",
                        None,
                        envelope,
                        json.dumps({"citation": citation}),
                    )
                )
            if entry["body_span"] is None:
                continue
            start, end = entry["body_span"]
            question_spans = [
                (item["number"], *item["citation"]["body_span"])
                for item in assessment_questions
                if item["citation"]["position"] == position
            ]
            cursor = start
            for index, line in enumerate(document[start:end].splitlines(keepends=True)):
                stop = cursor + len(line)
                if line.strip():
                    question_number = next(
                        (
                            number
                            for number, left, right in question_spans
                            if cursor < right and left < stop
                        ),
                        None,
                    )
                    email_kind = "email_question" if question_number is not None else "email_line"
                    units.append(
                        (
                            revision,
                            f"e{position}:{index}",
                            email_kind,
                            None,
                            line.strip(),
                            json.dumps({"citation": {**citation, "body_span": [cursor, stop]}}),
                        )
                    )
                cursor = stop
    return pages, units


def _typed_facts(units: list[tuple]) -> list[tuple]:
    """Index only values present in structured table cells."""
    facts = []
    for revision, unit_id, kind, _, text, raw in units:
        if kind not in {"table_row", "table_row_candidate"}:
            continue
        unit = json.loads(raw)["unit"]
        scopes = named_scopes(text)
        scope = next(iter(scopes)) if len(scopes) == 1 else None
        for ordinal, cell in enumerate(unit.get("cells", [])):
            original = cell.get("text")
            if not original:
                continue
            header = cell.get("header", "")
            periods = named_periods(header)
            # Column labels repeated as row text are headings, not amounts.
            if original.strip() == header.strip():
                continue
            try:
                value, measure = parse_amount(original)
            except ValueError:
                continue
            period = next(iter(periods)) if len(periods) == 1 else None
            facts.append((revision, unit_id, ordinal, scope, period, value, measure, original))
    return facts


def reconcile(
    root: Path,
    extraction_run: str,
    *,
    assessment_questions: list[dict] | None = None,
) -> dict:
    result = read_record(root, "runs", extraction_run)
    if result["kind"] != "extraction" or result["status"] != "complete":
        raise ValueError("an extraction with complete page coverage is required")
    scan = read_record(root, "scans", result["scan_id"])
    delivery = read_record(root, "deliveries", scan["delivery_id"])
    source_id = result["source_id"]
    email_id = delivery["source_id"]
    if source_id != scan["attachment_id"] or scan["verdict"] != "clean":
        raise ValueError("extraction scan linkage mismatch")
    if _digest_file(root / "sources" / f"{email_id}.eml") != email_id:
        raise ValueError("original email no longer matches its digest")
    assessment_questions = assessment_questions or []
    if any(item["citation"]["email_id"] != email_id for item in assessment_questions):
        raise ValueError("assessment prompt belongs to another email")
    model = embedding_model()
    revision = digest_bytes(
        json_bytes(
            {
                "extract": result["revision"],
                "email": email_id,
                "embedding": model,
                "chunk_version": 4,
                "assessment_spans": [
                    item["citation"]["body_span"] for item in assessment_questions
                ],
            }
        )
    )
    pages, units = _evidence(root, result, delivery, revision, assessment_questions)
    if not units:
        raise ValueError("no readable evidence is available")
    vectors = embed_texts([unit[4] for unit in units], model)
    expected = {unit[1] for unit in units}
    facts = _typed_facts(units)

    with connect() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(81942731)")
        cursor.execute(files("review_pipeline").joinpath("schema.sql").read_text(encoding="utf-8"))
        cursor.execute(
            """
            INSERT INTO review_revision
                (revision,source_id,email_id,extraction_revision,embedding_model,page_count)
                VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
            """,
            (revision, source_id, email_id, result["revision"], model, len(pages)),
        )
        cursor.executemany(
            "INSERT INTO review_page VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING", pages
        )
        cursor.executemany(
            "INSERT INTO review_unit VALUES (%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING",
            units,
        )
        cursor.executemany(
            """
            INSERT INTO review_chunk (revision,id,text_content,embedding)
            VALUES (%s,%s,%s,%s::vector) ON CONFLICT DO NOTHING
            """,
            [
                (revision, unit[1], unit[4], vector)
                for unit, vector in zip(units, vectors, strict=True)
            ],
        )
        if facts:
            cursor.executemany(
                "INSERT INTO review_fact VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                facts,
            )
        fact_ids = set(
            cursor.execute("SELECT unit_id,ordinal FROM review_fact WHERE revision=%s", (revision,))
        )
        if fact_ids != {(item[1], item[2]) for item in facts}:
            raise ValueError("structured facts failed reconciliation")
        unit_ids = {
            row[0]
            for row in cursor.execute("SELECT id FROM review_unit WHERE revision=%s", (revision,))
        }
        chunk_ids = {
            row[0]
            for row in cursor.execute("SELECT id FROM review_chunk WHERE revision=%s", (revision,))
        }
        page_ids = {
            row[0]
            for row in cursor.execute(
                "SELECT number FROM review_page WHERE revision=%s", (revision,)
            )
        }
        if (
            unit_ids != expected
            or chunk_ids != expected
            or page_ids != set(range(1, result["expected_pages"] + 1))
        ):
            raise ValueError("stored evidence, chunks or physical pages failed reconciliation")
        cursor.execute(
            """
            INSERT INTO review_active VALUES (%s,%s)
            ON CONFLICT (source_id) DO UPDATE SET revision=excluded.revision
            """,
            (source_id, revision),
        )
    return {
        "status": "published",
        "source_id": source_id,
        "revision": revision,
        "pages": len(pages),
        "evidence_units": len(expected),
        "structured_facts": len(facts),
        "embedding_model": model,
        "pages_requiring_review": result["pages_requiring_review"],
    }


def retrieve(
    connection,
    source_id: str,
    question: str,
    revision: str | None = None,
) -> tuple[str, list[dict]]:
    active = connection.execute(
        """SELECT r.revision, r.embedding_model FROM review_revision r
           WHERE r.source_id=%s AND r.revision=COALESCE(
               %s,(SELECT revision FROM review_active WHERE source_id=%s)
           )""",
        (source_id, revision, source_id),
    ).fetchone()
    if active is None:
        raise ValueError("source has no matching published revision")
    revision, model = active
    terms = list(dict.fromkeys(tokens(question)))[:64]
    if not terms:
        return revision, []
    (vector,) = embed_texts([question], model)
    lexical = connection.execute(
        """WITH query AS (SELECT to_tsquery('simple', %s) AS q)
           SELECT c.id FROM review_chunk c JOIN review_unit u
           ON (u.revision,u.id)=(c.revision,c.id), query
           WHERE c.revision=%s AND c.terms @@ query.q AND u.kind NOT IN ('email_question','figure_value_candidate')
           ORDER BY ts_rank_cd(c.terms, query.q) DESC,c.id LIMIT 24""",
        (" | ".join(terms), revision),
    ).fetchall()
    neighbors = connection.execute(
        """SELECT c.id FROM review_chunk c JOIN review_unit u
           ON (u.revision,u.id)=(c.revision,c.id)
           WHERE c.revision=%s AND u.kind NOT IN ('email_question','figure_value_candidate')
           ORDER BY c.embedding <=> %s::vector,c.id LIMIT 24""",
        (revision, vector),
    ).fetchall()
    periods = named_periods(question)
    scopes = named_scopes(question)
    typed = []
    if periods or scopes:
        typed = connection.execute(
            """WITH query AS (SELECT to_tsquery('simple', %s) AS q)
               SELECT c.id FROM review_fact f JOIN review_chunk c
               ON (c.revision,c.id)=(f.revision,f.unit_id), query
               WHERE f.revision=%s AND c.terms @@ query.q
                 AND (%s OR f.period=ANY(%s))
                 AND (%s OR f.scope=ANY(%s))
               GROUP BY c.id,c.terms,query.q
               ORDER BY ts_rank_cd(c.terms,query.q) DESC,c.id LIMIT 24""",
            (" | ".join(terms), revision, not periods, list(periods), not scopes, list(scopes)),
        ).fetchall()
    scores = {}
    for ranks in (lexical, neighbors, typed):
        for index, (identifier,) in enumerate(ranks, start=1):
            scores[identifier] = scores.get(identifier, 0) + 1 / (30 + index)
    identifiers = sorted(scores, key=lambda key: (-scores[key], key))[:12]
    rows = connection.execute(
        """SELECT id, kind, text_content, details FROM review_unit
           WHERE revision=%s AND id=ANY(%s)""",
        (revision, identifiers),
    )
    by_id = {row[0]: {"id": row[0], "kind": row[1], "text": row[2], **row[3]} for row in rows}
    return revision, [by_id[key] for key in identifiers if key in by_id]


def locate(source_id: str, evidence_id: str, revision: str | None = None) -> dict:
    """Read a cited canonical unit with its source region and typed facts."""
    if not re.fullmatch(r"[0-9a-f]{64}", source_id) or not re.fullmatch(
        r"(?:p[1-9]\d*:\d+|e\d+:(?:headers|\d+))", evidence_id
    ):
        raise ValueError("invalid source or evidence identifier")
    if revision is not None and not re.fullmatch(r"[0-9a-f]{64}", revision):
        raise ValueError("invalid revision identifier")
    with connect() as connection:
        row = connection.execute(
            """SELECT u.revision,u.kind,u.text_content,u.details FROM review_unit u
               JOIN review_revision r ON r.revision=u.revision
               WHERE r.source_id=%s AND u.id=%s AND u.revision=COALESCE(
                   %s,(SELECT revision FROM review_active WHERE source_id=%s)
               )""",
            (source_id, evidence_id, revision, source_id),
        ).fetchone()
        if row is None:
            raise ValueError("evidence does not exist in the requested revision")
        revision, kind, text, details = row
        facts = connection.execute(
            """SELECT scope,period,value::text,measure,raw FROM review_fact
               WHERE revision=%s AND unit_id=%s ORDER BY ordinal""",
            (revision, evidence_id),
        ).fetchall()
    citation = details["citation"]
    artifact = (
        f"renders/{citation['render_sha256']}.png"
        if "physical_page" in citation
        else f"sources/{citation['email_id']}.eml"
    )
    return {
        "status": "found",
        "source_id": source_id,
        "evidence_id": evidence_id,
        "revision": revision,
        "kind": kind,
        "text": text,
        **details,
        "artifact_relative_path": artifact,
        "facts": [
            dict(zip(("scope", "period", "value", "unit", "raw"), fact, strict=True))
            for fact in facts
        ],
    }
