"""Command-line entry point for the local pipeline."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from review_pipeline.answering import ask
from review_pipeline.audit import audit
from review_pipeline.catalog import locate, read_record, reconcile
from review_pipeline.evaluation import evaluate
from review_pipeline.extraction import process_pdf
from review_pipeline.intake import ingest
from review_pipeline.pipeline import demo, run_pipeline
from review_pipeline.questions import numbered_questions
from review_pipeline.scanning import scan_delivery

SUPPORTED_PYTHON = (3, 12)
RUNTIME_TOOLS = {
    "docker": ("docker",),
    "scanner": ("clamscan",),
    "postgres_client": ("psql",),
    "pdf_census": ("qpdf",),
    "ocr": ("tesseract",),
}


def _doctor() -> dict:
    """Report local readiness without printing paths or configuration values."""
    python_ok = sys.version_info[:2] >= SUPPORTED_PYTHON
    return {
        "bootstrap_ready": python_ok,
        "python": ".".join(str(part) for part in sys.version_info[:3]),
        "runtime_tools_on_path": {
            name: any(shutil.which(tool) for tool in tools) for name, tools in RUNTIME_TOOLS.items()
        },
        "configuration_present": {
            name: bool(os.environ.get(name))
            for name in (
                "PROJECT0_INPUT_DIR",
                "PROJECT0_WORK_DIR",
                "PROJECT0_DATABASE_URL",
                "PROJECT0_MODEL_DIR",
            )
        },
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="review")
    commands = parser.add_subparsers(dest="command", required=True)

    doctor = commands.add_parser("doctor", help="check the local development environment")
    doctor.add_argument("--json", action="store_true", help="emit JSON")

    intake = commands.add_parser("ingest", help="store an email and quarantine PDF bytes")
    intake.add_argument("email", type=Path)
    scan = commands.add_parser("scan", help="scan quarantine bytes with local ClamAV")
    scan.add_argument("delivery_id")
    process = commands.add_parser("process", help="render and extract a verified PDF")
    process.add_argument("scan_id")
    process.add_argument("--dpi", type=int, default=200)
    process.add_argument("--language", default="eng")
    process.add_argument("--page", type=int, action="append", dest="pages")
    index = commands.add_parser("reconcile", help="publish a complete extraction to PostgreSQL")
    index.add_argument("run_id")
    query = commands.add_parser("ask", help="answer a question with persisted evidence")
    query.add_argument("source_id")
    query.add_argument("question")
    query.add_argument("--revision", help="answer using a specific persisted revision")
    calculation = commands.add_parser("calculate", help="verify a calculation from cited evidence")
    calculation.add_argument("source_id")
    calculation.add_argument("question")
    calculation.add_argument(
        "--operation", required=True, choices=["sum", "difference", "percent_change"]
    )
    calculation.add_argument(
        "--operand",
        action="append",
        required=True,
        help="use evidence-id=literal amount, one argument per operand",
    )
    score = commands.add_parser("evaluate", help="score against a local reference")
    score.add_argument("source_id")
    score.add_argument("reference", type=Path)
    acceptance = commands.add_parser("audit", help="verify acceptance gates for a pipeline run")
    acceptance.add_argument("run_id")
    acceptance.add_argument("--expected-pages", type=int)
    acceptance.add_argument("--expected-questions", type=int)
    acceptance.add_argument("--recovery-proof", type=Path)
    analyze = commands.add_parser("run", help="ingest, scan, extract, index, and optionally answer")
    analyze.add_argument("email", type=Path)
    analyze.add_argument("--dpi", type=int, default=200)
    analyze.add_argument("--question", action="append", default=[])
    analyze.add_argument("--questions-from-email", action="store_true")
    analyze.add_argument("--expected-questions", type=int)
    analyze.add_argument("--reference", type=Path, help="independent local grading reference")
    questions = commands.add_parser("questions", help="show the current email's numbered list")
    questions.add_argument("delivery_id")
    questions.add_argument("--expected", type=int)
    synthetic = commands.add_parser("demo", help="run and evaluate a generated synthetic example")
    source = commands.add_parser("locate", help="inspect one persisted source citation")
    source.add_argument("source_id")
    source.add_argument("evidence_id")
    source.add_argument("--revision", help="pin the revision recorded with an older answer")
    status = commands.add_parser("status", help="display the saved status for a run")
    status.add_argument("run_id")
    export = commands.add_parser(
        "export", help="export the recorded answer, extraction or evaluation"
    )
    export.add_argument("run_id")
    export.add_argument("--format", choices=["json", "markdown"], default="json")
    for command in (
        intake,
        scan,
        process,
        index,
        query,
        calculation,
        score,
        acceptance,
        analyze,
        synthetic,
        questions,
        source,
        status,
        export,
    ):
        command.add_argument("--work-dir", type=Path, default=os.environ.get("PROJECT0_WORK_DIR"))
    return parser


def _markdown(report: dict) -> str:
    label = report["kind"].capitalize()
    if report["kind"] != "answer":
        return f"# {label} report\n\n```json\n{json.dumps(report, indent=2)}\n```"
    lines = ["# Answer report", "", report["question"], "", f"Result: {report['status']}"]
    for claim in report["claims"]:
        statement = claim.get("text")
        if not statement:
            statement = f"{claim['normalized_value']} {claim['unit']}"
        lines.extend(("", statement))
        if trace := claim.get("calculation"):
            lines.append(f"- Operation: {trace['operation']}")
            for operand in trace["operands"]:
                lines.append(
                    f"- {operand['source_id']}: {operand['raw']} → {operand['normalized']}"
                )
        for citation in claim["citations"]:
            if "physical_page" in citation:
                lines.append(f"- PDF page {citation['physical_page']} · region {citation['bbox']}")
            else:
                lines.append(f"- Email thread entry {citation['position']}")
    if report.get("reason"):
        lines.extend(("", f"Reason: {report['reason']}"))
    return "\n".join(lines)


def _execute(args) -> dict:
    root = args.work_dir
    if args.command == "ingest":
        return ingest(args.email, root)
    if args.command == "scan":
        return scan_delivery(args.delivery_id, root)
    if args.command == "process":
        return process_pdf(
            args.scan_id, root, dpi=args.dpi, language=args.language, pages=args.pages
        )
    if args.command == "reconcile":
        return reconcile(root, args.run_id)
    if args.command == "ask":
        return ask(root, args.source_id, args.question, revision=args.revision)
    if args.command == "calculate":
        operands = []
        for argument in args.operand:
            identifier, delimiter, value = argument.partition("=")
            if not identifier or not delimiter or not value:
                raise ValueError("expected evidence-id=literal amount")
            operands.append({"source_id": identifier, "value": value})
        return ask(
            root,
            args.source_id,
            args.question,
            calculation={
                "kind": "calculation",
                "operation": args.operation,
                "operands": operands,
            },
        )
    if args.command == "evaluate":
        return evaluate(root, args.source_id, args.reference)
    if args.command == "audit":
        return audit(
            root,
            args.run_id,
            expected_pages=args.expected_pages,
            expected_questions=args.expected_questions,
            recovery_proof=args.recovery_proof,
        )
    if args.command == "run":
        return run_pipeline(
            root,
            args.email,
            args.question,
            dpi=args.dpi,
            reference=args.reference,
            questions_from_email=args.questions_from_email,
            expected_questions=args.expected_questions,
        )
    if args.command == "questions":
        delivery = read_record(root, "deliveries", args.delivery_id)
        return {
            "status": "found",
            "questions": numbered_questions(delivery, expected=args.expected),
        }
    if args.command == "demo":
        return demo(root)
    if args.command == "locate":
        return locate(args.source_id, args.evidence_id, args.revision)
    record = read_record(root, "runs", args.run_id)
    if args.command == "status":
        return {key: record[key] for key in ("kind", "run_id", "status")}
    return record


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "doctor":
        report = _doctor()
        if args.json:
            print(json.dumps(report, sort_keys=True))
        else:
            print(f"Python: {report['python']}")
            print(f"Bootstrap ready: {report['bootstrap_ready']}")
            for name, available in report["runtime_tools_on_path"].items():
                print(f"{name}: {'on PATH' if available else 'not on PATH'}")
        return 0 if report["bootstrap_ready"] else 1

    if args.work_dir is None:
        parser.error(f"{args.command} requires --work-dir or PROJECT0_WORK_DIR")
    try:
        receipt = _execute(args)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "failed", "error": type(error).__name__}), file=sys.stderr)
        return 1

    if args.command == "export" and args.format == "markdown":
        print(_markdown(receipt))
    else:
        print(json.dumps(receipt, sort_keys=True))
    status = receipt["status"]
    if args.command == "scan":
        return 0 if status == "clean" else 1
    if args.command == "process":
        return 0 if status == "complete" or args.pages is not None else 1
    if args.command in {"run", "evaluate", "demo", "audit"}:
        return 0 if status in {"complete", "passed"} else 1
    return 0
