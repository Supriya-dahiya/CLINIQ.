"""CLINIQ command-line entrypoint for ingestion, research query, invariance verification, and API."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import uvicorn

from core.config import Settings
from core.ingestion import run_pipeline
from core.privacy import PrivacyEngine
from core.research_query import run_research_question, verify_date_shifting_invariance

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


def _cmd_ingest(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    dataset_folder = Path(args.dataset_folder)
    db_path = Path(args.db) if args.db else settings.db_path
    reports_dir = Path(args.reports) if args.reports else settings.reports_dir
    chunk_size = args.chunk_size or settings.chunk_size

    privacy = PrivacyEngine(key_file=settings.secret_key_file)
    report = run_pipeline(
        dataset_folder=dataset_folder,
        db_path=db_path,
        reports_dir=reports_dir,
        privacy=privacy,
        chunk_size=chunk_size,
        save_reports=True,
    )
    totals = report.aggregate_totals()
    print("\n=== CLINIQ INGESTION SUMMARY ===")
    print(f"Run ID          : {report.run_id}")
    print(f"Status          : {report.status}")
    print(f"Duration        : {report.duration_seconds:.2f}s")
    print(f"Total records   : {totals['total_records']:,}")
    print(f"Accepted        : {totals['accepted_records']:,} ({totals['acceptance_rate_pct']:.4f}%)")
    print(f"Rejected        : {totals['rejected_records']:,}")
    print(f"Duplicates      : {totals['duplicate_records']:,}")
    print(f"Missing cells   : {totals['missing_field_cells']:,}")
    print(f"Audit JSON      : {reports_dir / 'audit_report.json'}")
    print(f"SQLite DB       : {db_path}")

    # Immediately compute and save exact research question + invariance result
    rq = run_research_question(db_path)
    inv = verify_date_shifting_invariance(db_path)
    print("\n=== EXACT RESEARCH QUESTION ===")
    print(rq["research_question"])
    print(f"Qualifying distinct patients: {rq['answer_distinct_patients']}")
    print(f"Date-shifting invariance    : {'PASS' if inv['invariant'] else 'FAIL'}")

    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "research_results.json").write_text(
        json.dumps({"research_question": rq, "date_shifting_invariance": inv}, indent=2),
        encoding="utf-8",
    )
    return 0


def _cmd_query(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    db_path = Path(args.db) if args.db else settings.db_path
    rq = run_research_question(db_path)
    print(json.dumps(rq, indent=2))
    return 0


def _cmd_invariance(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    db_path = Path(args.db) if args.db else settings.db_path
    inv = verify_date_shifting_invariance(db_path, max_shift_days=args.max_days, trials=args.trials)
    print(json.dumps(inv, indent=2))
    return 0 if inv["invariant"] else 1


def _cmd_api(args: argparse.Namespace) -> int:
    uvicorn.run("api.routes:app", host=args.host, port=args.port, reload=args.reload)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="CLINIQ",
        description="CLINIQ — Privacy-First Clinical Intelligence Platform CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser(
        "ingest",
        help="Run ingestion, normalization, validation, pseudonymization, and audit on a CSV folder.",
    )
    p_ingest.add_argument(
        "dataset_folder",
        help="Path to folder containing patients.csv, conditions.csv, medications.csv, observations.csv",
    )
    p_ingest.add_argument("--db", help="Optional output SQLite database path.")
    p_ingest.add_argument("--reports", help="Optional output reports directory path.")
    p_ingest.add_argument("--chunk-size", type=int, help="Chunk size for large CSV files.")
    p_ingest.set_defaults(func=_cmd_ingest)

    p_query = sub.add_parser("query", help="Execute the exact Problem 3 research query.")
    p_query.add_argument("--db", help="Optional SQLite database path.")
    p_query.set_defaults(func=_cmd_query)

    p_inv = sub.add_parser("verify-invariance", help="Run date-shifting invariance verification.")
    p_inv.add_argument("--db", help="Optional SQLite database path.")
    p_inv.add_argument("--max-days", type=int, default=365, help="Max absolute shift in days.")
    p_inv.add_argument("--trials", type=int, default=3, help="Number of shift trials.")
    p_inv.set_defaults(func=_cmd_invariance)

    p_api = sub.add_parser("api", help="Start the FastAPI aggregate query server.")
    p_api.add_argument("--host", default="127.0.0.1")
    p_api.add_argument("--port", type=int, default=8000)
    p_api.add_argument("--reload", action="store_true")
    p_api.set_defaults(func=_cmd_api)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
