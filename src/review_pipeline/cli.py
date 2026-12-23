"""Command-line entry point for the local pipeline."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from review_pipeline.extraction import process_pdf
from review_pipeline.intake import ingest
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="review")
    subcommands = parser.add_subparsers(dest="command", required=True)

    doctor = subcommands.add_parser("doctor", help="check the local development environment")
    doctor.add_argument("--json", action="store_true", help="emit JSON")

    intake = subcommands.add_parser("ingest", help="store an email and quarantine PDF bytes")
    intake.add_argument("email", type=Path)
    scan = subcommands.add_parser("scan", help="scan quarantine bytes with local ClamAV")
    scan.add_argument("delivery_id")

    process = subcommands.add_parser("process", help="render and extract a verified PDF")
    process.add_argument("scan_id")
    process.add_argument("--dpi", type=int, default=200)
    process.add_argument("--language", default="eng")
    process.add_argument("--page", type=int, action="append", dest="pages")

    for command in (intake, scan, process):
        command.add_argument("--work-dir", type=Path, default=os.environ.get("PROJECT0_WORK_DIR"))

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
        if args.command == "ingest":
            receipt = ingest(args.email, args.work_dir)
        elif args.command == "scan":
            receipt = scan_delivery(args.delivery_id, args.work_dir)
        else:
            receipt = process_pdf(
                args.scan_id, args.work_dir, dpi=args.dpi, language=args.language, pages=args.pages
            )
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"status": "failed", "error": type(error).__name__}), file=sys.stderr)
        return 1
    print(json.dumps(receipt, sort_keys=True))
    if args.command == "scan" and receipt["status"] != "clean":
        return 1
    if args.command == "process" and receipt["status"] == "partial" and args.pages is None:
        return 1
    return 0
