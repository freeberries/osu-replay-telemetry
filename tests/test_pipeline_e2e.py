"""End-to-end pipeline test verifying Silver Parquets, DuckDB marts, CSVs, JSONs, and HTML report."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import duckdb
import polars as pl

from osu_pipeline.cli import main

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_pipeline_end_to_end(tmp_path: Path) -> None:
    # Import generator helper directly from scripts/
    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import generate_sample_osr as gen

    replays_dir = tmp_path / "bronze" / "replays"
    replays_dir.mkdir(parents=True)
    metadata_csv = tmp_path / "bronze" / "data.csv"
    silver_dir = tmp_path / "silver"
    duckdb_path = tmp_path / "warehouse" / "osu.duckdb"
    outputs_dir = tmp_path / "outputs"
    web_dir = tmp_path / "web"

    # Copy static web assets into temp web_dir
    web_dir.mkdir(parents=True)
    for asset in ("index.html", "styles.css", "app.js"):
        (web_dir / asset).write_text((REPO_ROOT / "web" / asset).read_text(encoding="utf-8"), encoding="utf-8")

    # Build small synthetic dataset with NM, DT, NC, HR, HD, outlier, corrupt, and unmatched
    import csv
    import random

    rng = random.Random(7)
    rows = []
    specs = [
        ("r1.osr", "Top 1k", 6.5, 0, "normal", 500),
        ("r2.osr", "Top 1k", 7.1, 72, "normal", 750),      # HDDT
        ("r3.osr", "1k-10k", 5.8, 576, "normal", 4500),    # NC+DT
        ("r4.osr", "10k-50k", 5.2, 24, "normal", 22000),   # HDHR
        ("r5.osr", "50k+", 4.4, 0, "uniform_hold", 85000), # Outlier
        ("r6.osr", "1k-10k", 6.2, 64, "teleport", 3200),   # Outlier
    ]
    for fname, tier, star, mods, profile, rank in specs:
        frames = gen.synthesize_frames(rng, rank_tier=tier, star=star, mods=mods, n_frames=320, profile=profile)
        (replays_dir / fname).write_bytes(
            gen.build_osr_bytes(
                player_name=f"p_{fname}",
                beatmap_md5="a" * 32,
                replay_md5="b" * 32,
                mods=mods,
                frames_text=frames,
            )
        )
        rows.append(
            {
                "star": star,
                "mods": mods,
                "map_acc": 97.5,
                "pp": 320.0,
                "play_time": "2026-01-01T00:00:00+00:00",
                "global_rank": rank,
                "replay_file": fname,
            }
        )

    # Corrupted replay listed in CSV
    gen.write_corrupted_replay(replays_dir / "corrupt.osr", 0)
    rows.append(
        {
            "star": 5.0,
            "mods": 0,
            "map_acc": 94.0,
            "pp": 150.0,
            "play_time": "2026-01-01T00:00:00+00:00",
            "global_rank": 12000,
            "replay_file": "corrupt.osr",
        }
    )

    # Missing file referenced by CSV
    rows.append(
        {
            "star": 5.0,
            "mods": 0,
            "map_acc": 95.0,
            "pp": 160.0,
            "play_time": "2026-01-01T00:00:00+00:00",
            "global_rank": 12000,
            "replay_file": "does_not_exist.osr",
        }
    )

    # Orphan valid replay not in CSV
    (replays_dir / "orphan.osr").write_bytes(
        gen.build_osr_bytes(
            player_name="orphan",
            beatmap_md5="c" * 32,
            replay_md5="d" * 32,
            mods=0,
            frames_text=gen.synthesize_frames(rng, rank_tier="1k-10k", star=5.5, mods=0, n_frames=120),
        )
    )

    with metadata_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["star", "mods", "map_acc", "pp", "play_time", "global_rank", "replay_file"],
        )
        writer.writeheader()
        writer.writerows(rows)

    exit_code = main(
        [
            "run",
            "--metadata", str(metadata_csv),
            "--replays-dir", str(replays_dir),
            "--silver-dir", str(silver_dir),
            "--duckdb-path", str(duckdb_path),
            "--outputs-dir", str(outputs_dir),
            "--web-dir", str(web_dir),
            "--sql-dir", str(REPO_ROOT / "sql"),
            "--quiet",
        ]
    )
    assert exit_code == 0

    silver = pl.read_parquet(silver_dir / "replay_telemetry.parquet")
    unmatched = pl.read_parquet(silver_dir / "unmatched_replays.parquet")
    assert silver.height == 6
    assert unmatched.height == 3
    assert set(unmatched["reject_reason"].to_list()) == {
        "corrupted_osr",
        "missing_metadata",
        "missing_osr_file",
    }
    assert "NC" in silver["mods_label"].to_list()
    assert "DTNC" not in silver["mods_label"].to_list()

    con = duckdb.connect(str(duckdb_path), read_only=True)
    try:
        tables = {row[0] for row in con.execute("SHOW TABLES;").fetchall()}
        assert {
            "replay_telemetry",
            "unmatched_replays",
            "mart_rank_tier_mechanics",
            "mart_mod_kinematics",
            "mart_telemetry_outliers",
        }.issubset(tables)
        outlier_count = con.execute("SELECT COUNT(*) FROM mart_telemetry_outliers;").fetchone()[0]
        assert outlier_count >= 2
    finally:
        con.close()

    for csv_name in (
        "mart_rank_tier_mechanics.csv",
        "mart_mod_kinematics.csv",
        "mart_telemetry_outliers.csv",
    ):
        assert (outputs_dir / "marts" / csv_name).exists()

    summary_out = json.loads((outputs_dir / "summary.json").read_text(encoding="utf-8"))
    summary_web = json.loads((web_dir / "data" / "summary.json").read_text(encoding="utf-8"))
    assert summary_out == summary_web
    assert summary_out["pipeline_stats"]["silver_rows"] == 6

    report_html = (outputs_dir / "report.html").read_text(encoding="utf-8")
    assert '<script id="summary-data" type="application/json">' in report_html
    assert "fetch(" not in report_html
    assert "DOMContentLoaded" in report_html
    assert report_html.index('<script id="summary-data"') > report_html.index('<tbody id="outliers-tbody">')
    assert "href=\"./styles.css\"" not in report_html
    assert "src=\"./app.js\"" not in report_html


def test_pipeline_kaggle_schema_and_automation_exclusion(tmp_path: Path) -> None:
    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import generate_sample_osr as gen
    import csv
    import random

    replays_dir = tmp_path / "bronze" / "replays"
    replays_dir.mkdir(parents=True)
    metadata_csv = tmp_path / "bronze" / "data.csv"
    silver_dir = tmp_path / "silver"
    duckdb_path = tmp_path / "warehouse" / "osu.duckdb"
    outputs_dir = tmp_path / "outputs"
    web_dir = tmp_path / "web"

    web_dir.mkdir(parents=True)
    for asset in ("index.html", "styles.css", "app.js"):
        (web_dir / asset).write_text((REPO_ROOT / "web" / asset).read_text(encoding="utf-8"), encoding="utf-8")

    rng = random.Random(19)
    specs = [
        # (renderid, csv_mods, header_mods, global_rank, profile)
        (1001, "NM", 0, "1250.0", "normal"),
        (1002, "HDDT", 72, "0.0", "normal"),          # Unranked (0)
        (1003, "HDNC", 584, "", "normal"),            # Unranked (null/empty)
        (1004, "RX", 128, "420.0", "teleport"),       # Automation mod -> excluded from outliers!
        (1005, "AP", 8192, "800.0", "uniform_hold"),  # Automation mod -> excluded from outliers!
        (1006, "NM", 0, "3500.0", "teleport"),        # Human outlier -> MUST be flagged
        (1007, "NM", 4, "3500.0", "teleport"),        # Touch Device (MOD_TD=4) -> excluded from teleport flag
    ]

    rows = []
    for rid, csv_mods, header_mods, rank_str, profile in specs:
        frames = gen.synthesize_frames(
            rng, rank_tier="1k-10k", star=6.0, mods=header_mods, n_frames=320, profile=profile
        )
        (replays_dir / f"{rid}.osr").write_bytes(
            gen.build_osr_bytes(
                player_name=f"k_{rid}",
                beatmap_md5="a" * 32,
                replay_md5="b" * 32,
                mods=header_mods,
                frames_text=frames,
            )
        )
        rows.append(
            {
                "renderid": rid,
                "star": 6.0,
                "mods": csv_mods,
                "map_acc": 96.5,
                "pp": 300.0,
                "play_time": 123456.0,
                "global_rank": rank_str,
            }
        )

    with metadata_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["renderid", "star", "mods", "map_acc", "pp", "play_time", "global_rank"],
        )
        writer.writeheader()
        writer.writerows(rows)

    exit_code = main(
        [
            "run",
            "--metadata", str(metadata_csv),
            "--replays-dir", str(replays_dir),
            "--silver-dir", str(silver_dir),
            "--duckdb-path", str(duckdb_path),
            "--outputs-dir", str(outputs_dir),
            "--web-dir", str(web_dir),
            "--sql-dir", str(REPO_ROOT / "sql"),
            "--quiet",
        ]
    )
    assert exit_code == 0

    silver = pl.read_parquet(silver_dir / "replay_telemetry.parquet")
    assert silver.height == 7
    assert "csv_mods" in silver.columns
    assert set(silver.filter(pl.col("replay_file").is_in(["1002.osr", "1003.osr"]))["rank_tier"].to_list()) == {"Unranked"}
    assert silver.filter(pl.col("replay_file") == "1003.osr")["mods_label"].to_list() == ["HDNC"]
    assert silver.filter(pl.col("replay_file") == "1007.osr")["mods_label"].to_list() == ["TD"]
    assert silver.filter(pl.col("replay_file") == "1007.osr")["mod_td"].to_list() == [True]
    assert silver.filter(pl.col("is_automation_mod")).height == 2

    summary = json.loads((outputs_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["pipeline_stats"]["automation_mod_count"] == 2
    assert summary["pipeline_stats"]["rx_count"] == 1
    assert summary["pipeline_stats"]["ap_count"] == 1
    assert summary["pipeline_stats"]["at_count"] == 0

    outliers = summary["marts"]["telemetry_outliers"]
    outlier_files = {r["replay_file"] for r in outliers}
    assert "1006.osr" in outlier_files
    assert "1004.osr" not in outlier_files
    assert "1005.osr" not in outlier_files
    for r in outliers:
        if r["replay_file"] == "1007.osr":
            assert "cursor_teleport_profile" not in r["profile_flags"]
