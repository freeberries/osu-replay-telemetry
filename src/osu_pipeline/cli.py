"""Command-line entry point for the osu! Raw Replay Telemetry Engine."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from osu_pipeline.ingest import run_ingest
from osu_pipeline.report import generate_reports
from osu_pipeline.warehouse import build_warehouse, fetch_tier_summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="osu_pipeline",
        description="osu! Raw Replay Telemetry Engine (C++20 + Polars + DuckDB + Rich)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_cmd = subparsers.add_parser("run", help="Run full Bronze -> Silver -> Gold telemetry pipeline")
    run_cmd.add_argument(
        "--metadata",
        type=Path,
        default=Path("data/bronze/data.csv"),
        help="Path to raw metadata CSV (default: data/bronze/data.csv)",
    )
    run_cmd.add_argument(
        "--replays-dir",
        type=Path,
        default=Path("data/bronze/replays"),
        help="Directory containing raw .osr files (default: data/bronze/replays)",
    )
    run_cmd.add_argument(
        "--silver-dir",
        type=Path,
        default=Path("data/silver"),
        help="Output directory for Silver Parquet files (default: data/silver)",
    )
    run_cmd.add_argument(
        "--duckdb-path",
        type=Path,
        default=Path("data/warehouse/osu.duckdb"),
        help="Path to DuckDB warehouse database (default: data/warehouse/osu.duckdb)",
    )
    run_cmd.add_argument(
        "--outputs-dir",
        type=Path,
        default=Path("outputs"),
        help="Output directory for marts CSV, summary JSON, and report.html (default: outputs)",
    )
    run_cmd.add_argument(
        "--web-dir",
        type=Path,
        default=Path("web"),
        help="Static web root directory (default: web)",
    )
    run_cmd.add_argument(
        "--sql-dir",
        type=Path,
        default=Path("sql"),
        help="Directory containing Gold mart SQL files (default: sql)",
    )
    run_cmd.add_argument(
        "--benchmark-json",
        type=Path,
        default=None,
        help="Optional override path for benchmark_results.json",
    )
    run_cmd.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress Rich terminal summary output",
    )
    return parser


def run_pipeline(args: argparse.Namespace) -> int:
    ingest_stats = run_ingest(
        metadata_path=args.metadata,
        replays_dir=args.replays_dir,
        silver_dir=args.silver_dir,
    )

    marts = build_warehouse(
        telemetry_parquet=Path(ingest_stats["telemetry_parquet"]),
        unmatched_parquet=Path(ingest_stats["unmatched_parquet"]),
        duckdb_path=args.duckdb_path,
        sql_dir=args.sql_dir,
    )
    tier_summary = fetch_tier_summary(args.duckdb_path)

    benchmark_path = (
        args.benchmark_json
        if args.benchmark_json is not None
        else (args.outputs_dir / "benchmark_results.json")
    )
    generate_reports(
        ingest_stats=ingest_stats,
        tier_summary=tier_summary,
        marts=marts,
        outputs_dir=args.outputs_dir,
        web_dir=args.web_dir,
        benchmark_path=benchmark_path,
        quiet=args.quiet,
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "run":
        return run_pipeline(args)
    parser.error(f"Unknown command: {args.command}")
    return 2
