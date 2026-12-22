"""Unit tests for osu! mod bitmask decoding and NC/DT label precedence."""

from __future__ import annotations

import polars as pl
import pytest

from osu_pipeline.mods import (
    MOD_AP,
    MOD_AT,
    MOD_DT,
    MOD_HD,
    MOD_HR,
    MOD_HT,
    MOD_NC,
    MOD_RX,
    MOD_TD,
    add_mod_columns,
    decode_mods_flags,
    format_mods_label,
    mod_speed_multiplier,
)


@pytest.mark.parametrize(
    ("bitmask", "expected_label"),
    [
        (0, "NM"),
        (MOD_HD, "HD"),
        (MOD_HR, "HR"),
        (MOD_HD | MOD_HR, "HDHR"),
        (MOD_DT, "DT"),
        (MOD_HD | MOD_DT, "HDDT"),
        (MOD_NC | MOD_DT, "NC"),
        (MOD_HD | MOD_NC | MOD_DT, "HDNC"),
        (MOD_NC, "NC"),
        (MOD_HT, "HT"),
        (MOD_HD | MOD_HT, "HTHD"),
        (MOD_RX, "RX"),
        (MOD_DT | MOD_RX, "DTRX"),
        (MOD_AP, "AP"),
        (MOD_AT, "AT"),
        (MOD_TD, "TD"),
        (MOD_DT | MOD_TD, "DTTD"),
    ],
)
def test_format_mods_label(bitmask: int, expected_label: str) -> None:
    assert format_mods_label(bitmask) == expected_label


def test_nc_implies_dt_flags_without_dtnc_label() -> None:
    flags = decode_mods_flags(MOD_HD | MOD_NC | MOD_DT)
    assert flags["mod_hd"] is True
    assert flags["mod_nc"] is True
    assert flags["mod_dt"] is True
    assert format_mods_label(MOD_HD | MOD_NC | MOD_DT) == "HDNC"

    # Even if only raw NC bit is set, NC implies DT
    nc_only = decode_mods_flags(MOD_NC)
    assert nc_only["mod_nc"] is True
    assert nc_only["mod_dt"] is True
    assert format_mods_label(MOD_NC) == "NC"


def test_speed_multiplier() -> None:
    assert mod_speed_multiplier(0) == 1.0
    assert mod_speed_multiplier(MOD_HD | MOD_HR) == 1.0
    assert mod_speed_multiplier(MOD_DT) == 1.5
    assert mod_speed_multiplier(MOD_NC | MOD_DT) == 1.5
    assert mod_speed_multiplier(MOD_HT) == 0.75


def test_automation_mod_flags() -> None:
    rx = decode_mods_flags(MOD_DT | MOD_RX)
    assert rx["mod_rx"] is True
    assert rx["mod_dt"] is True
    assert rx["mod_ap"] is False
    assert rx["mod_at"] is False
    assert rx["is_automation_mod"] is True

    ap = decode_mods_flags(MOD_AP)
    assert ap["mod_ap"] is True
    assert ap["is_automation_mod"] is True

    at = decode_mods_flags(MOD_AT)
    assert at["mod_at"] is True
    assert at["is_automation_mod"] is True

    td = decode_mods_flags(MOD_TD)
    assert td["mod_td"] is True
    assert td["is_automation_mod"] is False

    nm = decode_mods_flags(0)
    assert nm["is_automation_mod"] is False


def test_polars_add_mod_columns() -> None:
    df = pl.DataFrame({"mods": [0, MOD_HD | MOD_DT, MOD_HD | MOD_NC | MOD_DT, MOD_HT, MOD_RX, MOD_AP]})
    enriched = add_mod_columns(df)
    assert enriched["mods_label"].to_list() == ["NM", "HDDT", "HDNC", "HT", "RX", "AP"]
    assert enriched["mod_dt"].to_list() == [False, True, True, False, False, False]
    assert enriched["mod_nc"].to_list() == [False, False, True, False, False, False]
    assert enriched["mod_hd"].to_list() == [False, True, True, False, False, False]
    assert enriched["mod_ht"].to_list() == [False, False, False, True, False, False]
    assert enriched["mod_rx"].to_list() == [False, False, False, False, True, False]
    assert enriched["mod_ap"].to_list() == [False, False, False, False, False, True]
    assert enriched["is_automation_mod"].to_list() == [False, False, False, False, True, True]
