"""Bronze-to-Silver replay ingestion powered by the C++20 _osr_engine module."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import polars as pl

from osu_pipeline import _osr_engine
from osu_pipeline.quality import separate_and_join_telemetry


def discover_replays(replays_dir: Path) -> list[Path]:
    """Return sorted list of ``.osr`` files inside ``replays_dir``."""
    if not replays_dir.exists():
        raise FileNotFoundError(f"Replays directory does not exist: {replays_dir}")
    return sorted(p for p in replays_dir.iterdir() if p.is_file() and p.suffix.lower() == ".osr")


def run_ingest(
    metadata_path: Path,
    replays_dir: Path,
    silver_dir: Path,
) -> dict[str, Any]:
    """Decode all ``.osr`` replays, join with bronze CSV metadata, and write Silver Parquets."""
    if not metadata_path.exists():
        raise FileNotFoundError(f"Metadata CSV does not exist: {metadata_path}")

    silver_dir.mkdir(parents=True, exist_ok=True)
    meta_df = pl.read_csv(metadata_path)

    replay_paths = discover_replays(replays_dir)
    path_strs = [str(p.resolve()) for p in replay_paths]

    t0 = time.perf_counter()
    columnar = _osr_engine.parse_replay_batch(path_strs)
    decode_elapsed_s = max(time.perf_counter() - t0, 1e-9)

    decoded_df = pl.DataFrame(columnar) if replay_paths else pl.DataFrame(
        schema={
            "file_path": pl.String,
            "file_name": pl.String,
            "ok": pl.Boolean,
            "error_message": pl.String,
        }
    )

    silver_df, unmatched_df = separate_and_join_telemetry(meta_df, decoded_df)

    telemetry_path = silver_dir / "replay_telemetry.parquet"
    unmatched_path = silver_dir / "unmatched_replays.parquet"

    silver_df.write_parquet(telemetry_path)
    unmatched_df.write_parquet(unmatched_path)

    decoded_ok_count = int(decoded_df.filter(pl.col("ok")).height) if decoded_df.height else 0
    corrupted_count = int(unmatched_df.filter(pl.col("reject_reason") == "corrupted_osr").height)
    missing_meta_count = int(unmatched_df.filter(pl.col("reject_reason") == "missing_metadata").height)
    missing_file_count = int(unmatched_df.filter(pl.col("reject_reason") == "missing_osr_file").height)

    automation_mod_count = int(silver_df.filter(pl.col("is_automation_mod")).height) if silver_df.height else 0
    rx_count = int(silver_df.filter(pl.col("mod_rx")).height) if silver_df.height else 0
    ap_count = int(silver_df.filter(pl.col("mod_ap")).height) if silver_df.height else 0
    at_count = int(silver_df.filter(pl.col("mod_at")).height) if silver_df.height else 0

    throughput = len(replay_paths) / decode_elapsed_s if replay_paths else 0.0

    return {
        "metadata_rows": int(meta_df.height),
        "replays_discovered": len(replay_paths),
        "replays_decoded_ok": decoded_ok_count,
        "silver_rows": int(silver_df.height),
        "unmatched_total": int(unmatched_df.height),
        "corrupted_count": corrupted_count,
        "missing_metadata_count": missing_meta_count,
        "missing_osr_file_count": missing_file_count,
        "automation_mod_count": automation_mod_count,
        "rx_count": rx_count,
        "ap_count": ap_count,
        "at_count": at_count,
        "cpp_decode_seconds": round(decode_elapsed_s, 6),
        "cpp_replays_per_sec": round(throughput, 2),
        "telemetry_parquet": str(telemetry_path),
        "unmatched_parquet": str(unmatched_path),
    }
