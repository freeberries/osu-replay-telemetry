"""DuckDB SQL analytics warehouse loader and Gold mart runner."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import polars as pl

DEFAULT_SQL_DIR = Path(__file__).resolve().parents[2] / "sql"

MART_DEFINITIONS: tuple[tuple[str, str], ...] = (
    ("mart_rank_tier_mechanics", "01_mart_rank_tier_mechanics.sql"),
    ("mart_mod_kinematics", "02_mart_mod_kinematics.sql"),
    ("mart_telemetry_outliers", "03_mart_telemetry_outliers.sql"),
)


def build_warehouse(
    telemetry_parquet: Path,
    unmatched_parquet: Path,
    duckdb_path: Path,
    sql_dir: Path | None = None,
) -> dict[str, pl.DataFrame]:
    """Load Silver Parquet tables into DuckDB and execute all Gold mart SQL files."""
    resolved_sql_dir = sql_dir if sql_dir is not None else DEFAULT_SQL_DIR
    duckdb_path.parent.mkdir(parents=True, exist_ok=True)

    telemetry_posix = telemetry_parquet.resolve().as_posix()
    unmatched_posix = unmatched_parquet.resolve().as_posix()

    con = duckdb.connect(str(duckdb_path))
    try:
        con.execute(
            f"CREATE OR REPLACE TABLE replay_telemetry AS SELECT * FROM read_parquet('{telemetry_posix}');"
        )
        con.execute(
            f"CREATE OR REPLACE TABLE unmatched_replays AS SELECT * FROM read_parquet('{unmatched_posix}');"
        )

        marts: dict[str, pl.DataFrame] = {}
        for mart_name, filename in MART_DEFINITIONS:
            sql_file = resolved_sql_dir / filename
            if not sql_file.exists():
                raise FileNotFoundError(f"SQL mart file not found: {sql_file}")
            query = sql_file.read_text(encoding="utf-8")
            con.execute(query)
            # Fetch as Polars DataFrame via PyArrow for clean types
            marts[mart_name] = pl.from_arrow(con.sql(f"SELECT * FROM {mart_name};").to_arrow_table())

        return marts
    finally:
        con.close()


def fetch_tier_summary(duckdb_path: Path) -> list[dict[str, Any]]:
    """Compute rolled-up rank-tier metrics directly from DuckDB for dashboard charts."""
    con = duckdb.connect(str(duckdb_path), read_only=True)
    try:
        query = """
            SELECT
                rank_tier,
                COUNT(*) AS replay_count,
                ROUND(AVG(star), 2) AS avg_star,
                ROUND(AVG(pp), 1) AS avg_pp,
                ROUND(AVG(mean_tap_interval_ms), 2) AS avg_tap_interval_ms,
                ROUND(AVG(tap_interval_std_ms), 2) AS avg_tap_interval_std_ms,
                ROUND(MEDIAN(mean_hold_ms), 2) AS median_hold_ms,
                ROUND(AVG(std_hold_ms), 2) AS avg_std_hold_ms,
                ROUND(AVG(p95_cursor_velocity), 1) AS avg_p95_cursor_velocity,
                ROUND(AVG(k1_k2_alternation_ratio), 3) AS avg_k1_k2_alternation_ratio
            FROM replay_telemetry
            WHERE NOT is_automation_mod
            GROUP BY rank_tier
            ORDER BY CASE rank_tier
                WHEN 'Top 1k' THEN 1
                WHEN '1k-10k' THEN 2
                WHEN '10k-50k' THEN 3
                WHEN '50k+' THEN 4
                WHEN 'Unranked' THEN 5
                ELSE 6
            END;
        """
        df = pl.from_arrow(con.sql(query).to_arrow_table())
        return df.to_dicts()
    finally:
        con.close()
