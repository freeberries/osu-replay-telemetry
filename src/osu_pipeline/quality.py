"""Data quality checks, tier enrichment, and unmatched/corrupted isolation."""

from __future__ import annotations

import polars as pl

from osu_pipeline.mods import add_mod_columns

REQUIRED_METADATA_COLUMNS: tuple[str, ...] = (
    "star",
    "mods",
    "map_acc",
    "pp",
    "play_time",
    "global_rank",
)

UNMATCHED_SCHEMA: dict[str, pl.DataType] = {
    "replay_file": pl.String,
    "reject_reason": pl.String,
    "error_detail": pl.String,
}


def validate_metadata_schema(meta_df: pl.DataFrame) -> None:
    """Validate that required metadata columns and a replay key exist in the bronze CSV."""
    missing = [col for col in REQUIRED_METADATA_COLUMNS if col not in meta_df.columns]
    if missing:
        raise ValueError(f"Metadata CSV is missing required columns: {missing}")
    if "replay_file" not in meta_df.columns and "renderid" not in meta_df.columns:
        raise ValueError("Metadata CSV must contain either 'replay_file' or 'renderid'")


def add_rank_and_star_buckets(df: pl.DataFrame) -> pl.DataFrame:
    """Derive ``rank_tier`` and ``star_bucket`` categorical columns safely."""
    rank = pl.col("global_rank").cast(pl.Int64)
    star = pl.col("star").cast(pl.Float64)

    rank_tier = (
        pl.when(rank.is_null() | (rank <= 0))
        .then(pl.lit("Unranked"))
        .when(rank <= 1000)
        .then(pl.lit("Top 1k"))
        .when(rank <= 10000)
        .then(pl.lit("1k-10k"))
        .when(rank <= 50000)
        .then(pl.lit("10k-50k"))
        .otherwise(pl.lit("50k+"))
        .alias("rank_tier")
    )

    star_bucket = (
        pl.when(star < 4.0)
        .then(pl.lit("<4*"))
        .when(star < 5.0)
        .then(pl.lit("4-5*"))
        .when(star < 6.0)
        .then(pl.lit("5-6*"))
        .when(star < 7.0)
        .then(pl.lit("6-7*"))
        .otherwise(pl.lit("7*+"))
        .alias("star_bucket")
    )

    return df.with_columns(rank_tier, star_bucket)


def separate_and_join_telemetry(
    meta_df: pl.DataFrame,
    decoded_df: pl.DataFrame,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Separate corrupted/unmatched rows and return ``(clean_silver_df, unmatched_df)``.

    Supports both:
    - Synthetic schema: ``replay_file`` column and integer ``mods`` bitmask.
    - Real Kaggle osu!3k schema: ``renderid`` column (mapped to ``<renderid>.osr``)
      and string ``mods`` labels (in which case mod flags are decoded from each
      ``.osr`` header's ``mods_bitmask``).
    """
    validate_metadata_schema(meta_df)

    has_replay_file = "replay_file" in meta_df.columns
    mods_is_int = meta_df.schema["mods"].is_integer()

    rank_float = pl.col("global_rank").cast(pl.Float64, strict=False)
    clean_rank_expr = (
        pl.when(rank_float.is_null() | rank_float.is_nan() | (rank_float <= 0))
        .then(pl.lit(None, dtype=pl.Int64))
        .otherwise(rank_float.cast(pl.Int64))
        .alias("global_rank")
    )

    if has_replay_file:
        replay_key_expr = pl.col("replay_file").cast(pl.String).alias("replay_file")
    else:
        replay_key_expr = (pl.col("renderid").cast(pl.String) + pl.lit(".osr")).alias("replay_file")

    meta_work = meta_df.with_columns(
        replay_key_expr,
        pl.col("star").cast(pl.Float64),
        pl.col("map_acc").cast(pl.Float64),
        pl.col("pp").cast(pl.Float64),
        pl.col("play_time").cast(pl.String),
        clean_rank_expr,
    )

    if mods_is_int:
        meta_norm = meta_work.with_columns(pl.col("mods").cast(pl.Int64))
    else:
        meta_norm = meta_work.rename({"mods": "csv_mods"})

    # Deduplicate metadata by replay_file (keep first) if needed
    meta_norm = meta_norm.unique(subset=["replay_file"], keep="first", maintain_order=True)

    decoded_norm = decoded_df.with_columns(pl.col("file_name").cast(pl.String).alias("replay_file"))

    # 1. Corrupted / failed decodes
    corrupted = decoded_norm.filter(~pl.col("ok")).select(
        pl.col("replay_file"),
        pl.lit("corrupted_osr").alias("reject_reason"),
        pl.col("error_message").cast(pl.String).alias("error_detail"),
    )

    valid_decoded = decoded_norm.filter(pl.col("ok")).drop(["ok", "error_message", "file_name"])

    meta_files = meta_norm.select("replay_file")
    valid_files = valid_decoded.select("replay_file")
    all_decoded_files = decoded_norm.select("replay_file")

    # 2. Valid .osr files missing from metadata CSV
    missing_meta = (
        valid_files.join(meta_files, on="replay_file", how="anti")
        .select(
            pl.col("replay_file"),
            pl.lit("missing_metadata").alias("reject_reason"),
            pl.lit("Decoded .osr file has no matching row in metadata CSV").alias("error_detail"),
        )
    )

    # 3. Metadata rows whose replay file was not present in replays_dir
    missing_file = (
        meta_files.join(all_decoded_files, on="replay_file", how="anti")
        .select(
            pl.col("replay_file"),
            pl.lit("missing_osr_file").alias("reject_reason"),
            pl.lit("Metadata row references replay file not found on disk").alias("error_detail"),
        )
    )

    unmatched_parts = [part for part in (corrupted, missing_meta, missing_file) if part.height > 0]
    if unmatched_parts:
        unmatched_df = pl.concat(unmatched_parts, how="vertical").sort(["reject_reason", "replay_file"])
    else:
        unmatched_df = pl.DataFrame(schema=UNMATCHED_SCHEMA)

    # 4. Clean inner join + enrichment
    joined = meta_norm.join(valid_decoded, on="replay_file", how="inner")
    if not mods_is_int:
        joined = joined.with_columns(pl.col("mods_bitmask").cast(pl.Int64).alias("mods"))
    joined = add_mod_columns(joined, mods_col="mods")
    joined = add_rank_and_star_buckets(joined)

    # Order key columns cleanly at the front
    front_cols = [
        "replay_file",
        "star",
        "star_bucket",
        "mods",
        "mods_label",
        "map_acc",
        "pp",
        "play_time",
        "global_rank",
        "rank_tier",
    ]
    mod_cols = [
        "mod_nf",
        "mod_ez",
        "mod_td",
        "mod_hd",
        "mod_hr",
        "mod_sd",
        "mod_dt",
        "mod_rx",
        "mod_ht",
        "mod_nc",
        "mod_fl",
        "mod_at",
        "mod_so",
        "mod_ap",
        "is_automation_mod",
    ]
    ordered = front_cols + mod_cols + [c for c in joined.columns if c not in front_cols and c not in mod_cols]
    silver_df = joined.select(ordered).sort("replay_file")

    return silver_df, unmatched_df
