"""Unit tests for the C++20 _osr_engine binary decoder."""

from __future__ import annotations

import lzma
import struct
from pathlib import Path

import pytest

from osu_pipeline import _osr_engine


def _encode_uleb128(value: int) -> bytes:
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _encode_osu_str(text: str) -> bytes:
    if not text:
        return b"\x00"
    raw = text.encode("utf-8")
    return b"\x0b" + _encode_uleb128(len(raw)) + raw


def _make_osr(
    path: Path,
    frames_text: str,
    *,
    mods: int = 0,
    player_name: str = "TestPlayer_長い名前",
    beatmap_md5: str = "a" * 32,
) -> Path:
    compressed = lzma.compress(frames_text.encode("utf-8"), format=lzma.FORMAT_ALONE)
    buf = bytearray()
    buf += struct.pack("<Bi", 0, 20250101)
    buf += _encode_osu_str(beatmap_md5)
    buf += _encode_osu_str(player_name)
    buf += _encode_osu_str("b" * 32)
    buf += struct.pack("<HHHHHH", 100, 5, 1, 20, 2, 0)
    buf += struct.pack("<iHB", 1_234_567, 250, 1)
    buf += struct.pack("<i", mods)
    buf += _encode_osu_str("")
    buf += struct.pack("<q", 638700000000000000)
    buf += struct.pack("<i", len(compressed))
    buf += compressed
    path.write_bytes(bytes(buf))
    return path


def test_uleb128_header_and_edge_detection(tmp_path: Path) -> None:
    # Includes spawn frame (0|256|-500|0), K1+M1 simultaneous flags (5), K2+M2 (10), and sentinel
    long_name = "Player_" + ("x" * 180)  # forces multi-byte ULEB128 length (>127)
    frames = ",".join(
        [
            "0|256|-500|0",
            "10|100|100|0",
            "10|110|100|5",   # K1+M1 press (counts as 1 tap, not 2)
            "10|120|100|5",
            "10|130|100|0",   # hold = 20ms
            "10|140|100|10",  # K2+M2 press (alternation!)
            "10|150|100|10",
            "10|160|100|0",   # hold = 20ms
            "10|170|100|5",   # K1 press again (alternation!)
            "10|180|100|0",   # hold = 10ms
            "-12345|0|0|99999",
        ]
    ) + ","

    osr_path = _make_osr(tmp_path / "basic.osr", frames, mods=0, player_name=long_name)
    res = _osr_engine.parse_replay_file(str(osr_path))

    assert res["ok"] is True
    assert res["player_name"] == long_name
    assert res["beatmap_md5"] == "a" * 32
    assert res["total_score"] == 1_234_567
    assert res["perfect_combo"] == 1
    assert res["speed_mult"] == pytest.approx(1.0)
    assert res["total_taps"] == 3
    assert res["k1_k2_alternation_ratio"] == pytest.approx(1.0)
    assert res["mean_hold_ms"] == pytest.approx((20.0 + 20.0 + 10.0) / 3.0)
    assert res["mean_tap_interval_ms"] == pytest.approx(30.0)
    assert res["cursor_teleport_count"] == 0


def test_mod_speed_normalization_dt_nc_ht(tmp_path: Path) -> None:
    # Map-time w = 15ms; under DT (64) or NC (576), real_dt_ms = 10ms.
    # Under HT (256), real_dt_ms = 20ms.
    frames = ",".join(
        [
            "0|256|-500|0",
            "15|100|100|0",
            "15|110|100|5",
            "15|120|100|5",
            "15|130|100|0",
            "15|140|100|10",
            "15|150|100|0",
            "-12345|0|0|0",
        ]
    ) + ","

    dt_res = _osr_engine.parse_replay_file(str(_make_osr(tmp_path / "dt.osr", frames, mods=64)))
    nc_res = _osr_engine.parse_replay_file(str(_make_osr(tmp_path / "nc.osr", frames, mods=576)))
    ht_res = _osr_engine.parse_replay_file(str(_make_osr(tmp_path / "ht.osr", frames, mods=256)))

    assert dt_res["speed_mult"] == pytest.approx(1.5)
    assert nc_res["speed_mult"] == pytest.approx(1.5)
    assert ht_res["speed_mult"] == pytest.approx(0.75)

    assert dt_res["median_frame_dt_ms"] == pytest.approx(10.0)
    assert nc_res["median_frame_dt_ms"] == pytest.approx(10.0)
    assert ht_res["median_frame_dt_ms"] == pytest.approx(20.0)

    # Cursor moves 10px per frame -> 1000 px/s under DT/NC, 500 px/s under HT
    assert dt_res["mean_cursor_velocity"] == pytest.approx(1000.0)
    assert nc_res["mean_cursor_velocity"] == pytest.approx(1000.0)
    assert ht_res["mean_cursor_velocity"] == pytest.approx(500.0)


def test_spawn_frame_guard_prevents_false_teleport(tmp_path: Path) -> None:
    # Big jump from spawn (256, -500) to first valid frame (450, 350) must NOT count as teleport
    frames = ",".join(
        [
            "0|256|-500|0",
            "10|256|-400|0",   # still out of playfield
            "10|450|350|0",    # anchor frame
            "10|455|350|5",
            "10|460|350|0",
            "-12345|0|0|0",
        ]
    ) + ","
    res = _osr_engine.parse_replay_file(str(_make_osr(tmp_path / "spawn.osr", frames)))
    assert res["ok"] is True
    assert res["cursor_teleport_count"] == 0

    # Actual mid-play jump > 150px in <= 20ms MUST count as teleport
    frames_tp = ",".join(
        [
            "0|256|-500|0",
            "10|50|50|0",
            "10|400|320|0",  # mid-play teleport
            "10|405|320|0",
            "-12345|0|0|0",
        ]
    ) + ","
    res_tp = _osr_engine.parse_replay_file(str(_make_osr(tmp_path / "tp.osr", frames_tp)))
    assert res_tp["ok"] is True
    assert res_tp["cursor_teleport_count"] == 1


def test_batch_handles_corrupted_gracefully(tmp_path: Path) -> None:
    good = _make_osr(
        tmp_path / "good.osr",
        "0|256|-500|0,10|100|100|0,10|110|100|5,10|120|100|0,-12345|0|0|0,",
    )
    bad = tmp_path / "bad.osr"
    bad.write_bytes(b"\x00\x01\x02TRUNCATED")

    batch = _osr_engine.parse_replay_batch([str(good), str(bad)])
    assert batch["ok"] == [True, False]
    assert batch["error_message"][0] == ""
    assert len(batch["error_message"][1]) > 0
    assert batch["file_name"] == ["good.osr", "bad.osr"]
