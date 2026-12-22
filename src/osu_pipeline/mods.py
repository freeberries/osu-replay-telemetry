"""osu! mod bitmask decoding utilities.

Supports standard osu! mod flags and normalizes ``mods_label`` so that
Nightcore (``NC = 512``) implies DoubleTime (``DT = 64``) and renders as
``"NC"`` rather than ``"DTNC"`` while keeping both boolean flags ``True``.
"""

from __future__ import annotations

import polars as pl

MOD_NF = 1 << 0     # 1
MOD_EZ = 1 << 1     # 2
MOD_TD = 1 << 2     # 4 (Touch Device)
MOD_HD = 1 << 3     # 8
MOD_HR = 1 << 4     # 16
MOD_SD = 1 << 5     # 32
MOD_DT = 1 << 6     # 64
MOD_RX = 1 << 7     # 128 (Relax - automation)
MOD_HT = 1 << 8     # 256
MOD_NC = 1 << 9     # 512 (implies DT)
MOD_FL = 1 << 10    # 1024
MOD_AT = 1 << 11    # 2048 (Auto - automation)
MOD_SO = 1 << 12    # 4096
MOD_AP = 1 << 13    # 8192 (Autopilot - automation)

MOD_FLAG_MAP: tuple[tuple[str, int], ...] = (
    ("mod_nf", MOD_NF),
    ("mod_ez", MOD_EZ),
    ("mod_td", MOD_TD),
    ("mod_hd", MOD_HD),
    ("mod_hr", MOD_HR),
    ("mod_sd", MOD_SD),
    ("mod_dt", MOD_DT),
    ("mod_rx", MOD_RX),
    ("mod_ht", MOD_HT),
    ("mod_nc", MOD_NC),
    ("mod_fl", MOD_FL),
    ("mod_at", MOD_AT),
    ("mod_so", MOD_SO),
    ("mod_ap", MOD_AP),
)

# Canonical display order for mods_label
_LABEL_ORDER: tuple[tuple[str, int], ...] = (
    ("EZ", MOD_EZ),
    ("NF", MOD_NF),
    ("HT", MOD_HT),
    ("HD", MOD_HD),
    ("HR", MOD_HR),
    ("SD", MOD_SD),
    ("NC", MOD_NC),
    ("DT", MOD_DT),
    ("RX", MOD_RX),
    ("AP", MOD_AP),
    ("AT", MOD_AT),
    ("TD", MOD_TD),
    ("FL", MOD_FL),
    ("SO", MOD_SO),
)


def decode_mods_flags(bitmask: int) -> dict[str, bool]:
    """Decode an integer mod bitmask into boolean mod flags plus ``is_automation_mod``.

    ``NC`` (512) implies ``DT`` (64), so ``mod_dt`` is ``True`` whenever either
    ``DT`` or ``NC`` is set.
    """
    mask = int(bitmask)
    flags = {name: bool(mask & flag) for name, flag in MOD_FLAG_MAP}
    if flags["mod_nc"]:
        flags["mod_dt"] = True
    flags["is_automation_mod"] = flags["mod_rx"] or flags["mod_ap"] or flags["mod_at"]
    return flags


def format_mods_label(bitmask: int) -> str:
    """Format an integer mod bitmask into a canonical label (e.g. ``'HDDT'``, ``'HDNC'``, ``'NM'``).

    When both ``NC`` (512) and ``DT`` (64) are set, ``'NC'`` is emitted instead of ``'DTNC'``.
    """
    mask = int(bitmask)
    has_nc = bool(mask & MOD_NC)
    parts: list[str] = []
    for abbr, flag in _LABEL_ORDER:
        if abbr == "DT" and has_nc:
            continue
        if mask & flag:
            parts.append(abbr)
    return "".join(parts) if parts else "NM"


def mod_speed_multiplier(bitmask: int) -> float:
    """Return the osu! gameplay speed multiplier (1.5 for DT/NC, 0.75 for HT, else 1.0)."""
    mask = int(bitmask)
    if mask & (MOD_DT | MOD_NC):
        return 1.5
    if mask & MOD_HT:
        return 0.75
    return 1.0


def add_mod_columns(df: pl.DataFrame, mods_col: str = "mods") -> pl.DataFrame:
    """Append boolean mod columns, ``is_automation_mod``, and canonical ``mods_label``."""
    col = pl.col(mods_col).fill_null(0).cast(pl.Int64)
    has_nc = (col & MOD_NC) != 0
    has_rx = (col & MOD_RX) != 0
    has_ap = (col & MOD_AP) != 0
    has_at = (col & MOD_AT) != 0

    flag_exprs = [
        ((col & MOD_NF) != 0).alias("mod_nf"),
        ((col & MOD_EZ) != 0).alias("mod_ez"),
        ((col & MOD_TD) != 0).alias("mod_td"),
        ((col & MOD_HD) != 0).alias("mod_hd"),
        ((col & MOD_HR) != 0).alias("mod_hr"),
        ((col & MOD_SD) != 0).alias("mod_sd"),
        ((col & (MOD_DT | MOD_NC)) != 0).alias("mod_dt"),
        has_rx.alias("mod_rx"),
        ((col & MOD_HT) != 0).alias("mod_ht"),
        has_nc.alias("mod_nc"),
        ((col & MOD_FL) != 0).alias("mod_fl"),
        has_at.alias("mod_at"),
        ((col & MOD_SO) != 0).alias("mod_so"),
        has_ap.alias("mod_ap"),
        (has_rx | has_ap | has_at).alias("is_automation_mod"),
    ]

    label_expr = pl.concat_str(
        [
            pl.when((col & MOD_EZ) != 0).then(pl.lit("EZ")).otherwise(pl.lit("")),
            pl.when((col & MOD_NF) != 0).then(pl.lit("NF")).otherwise(pl.lit("")),
            pl.when((col & MOD_HT) != 0).then(pl.lit("HT")).otherwise(pl.lit("")),
            pl.when((col & MOD_HD) != 0).then(pl.lit("HD")).otherwise(pl.lit("")),
            pl.when((col & MOD_HR) != 0).then(pl.lit("HR")).otherwise(pl.lit("")),
            pl.when((col & MOD_SD) != 0).then(pl.lit("SD")).otherwise(pl.lit("")),
            pl.when(has_nc).then(pl.lit("NC")).otherwise(pl.lit("")),
            pl.when(((col & MOD_DT) != 0) & (~has_nc)).then(pl.lit("DT")).otherwise(pl.lit("")),
            pl.when(has_rx).then(pl.lit("RX")).otherwise(pl.lit("")),
            pl.when(has_ap).then(pl.lit("AP")).otherwise(pl.lit("")),
            pl.when(has_at).then(pl.lit("AT")).otherwise(pl.lit("")),
            pl.when((col & MOD_TD) != 0).then(pl.lit("TD")).otherwise(pl.lit("")),
            pl.when((col & MOD_FL) != 0).then(pl.lit("FL")).otherwise(pl.lit("")),
            pl.when((col & MOD_SO) != 0).then(pl.lit("SO")).otherwise(pl.lit("")),
        ]
    )

    return df.with_columns(
        *flag_exprs,
        pl.when(label_expr == "").then(pl.lit("NM")).otherwise(label_expr).alias("mods_label"),
    )
