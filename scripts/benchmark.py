"""Benchmark C++20 _osr_engine.parse_replay_batch vs. a pure-Python lzma baseline."""

from __future__ import annotations

import argparse
import json
import lzma
import math
import statistics
import struct
import time
from datetime import datetime, timezone
from pathlib import Path

from osu_pipeline import _osr_engine


def _read_uleb128(data: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise ValueError("EOF in ULEB128")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            return result, pos
        shift += 7


def _read_osu_string(data: bytes, pos: int) -> tuple[str, int]:
    if pos >= len(data):
        raise ValueError("EOF reading string marker")
    flag = data[pos]
    pos += 1
    if flag == 0x00:
        return "", pos
    if flag != 0x0B:
        raise ValueError("Invalid string marker")
    length, pos = _read_uleb128(data, pos)
    end = pos + length
    if end > len(data):
        raise ValueError("String length exceeds EOF")
    return data[pos:end].decode("utf-8", errors="replace"), end


def parse_replay_python(path: Path) -> bool:
    """Pure-Python baseline mirroring the C++20 header, LZMA, and kinematics logic."""
    try:
        data = path.read_bytes()
        pos = 0
        if len(data) < 5:
            return False
        pos += 5  # game_mode + game_version
        _, pos = _read_osu_string(data, pos)
        _, pos = _read_osu_string(data, pos)
        _, pos = _read_osu_string(data, pos)
        # 6x uint16 + score (i32) + max_combo (u16) + perfect (u8) + mods (i32)
        if pos + 23 > len(data):
            return False
        mods = struct.unpack_from("<i", data, pos + 19)[0]
        pos += 23
        _, pos = _read_osu_string(data, pos)
        if pos + 12 > len(data):
            return False
        pos += 8  # timestamp_ticks
        comp_len = struct.unpack_from("<i", data, pos)[0]
        pos += 4
        if comp_len <= 0 or pos + comp_len > len(data):
            return False

        payload = data[pos : pos + comp_len]
        raw = lzma.decompress(payload, format=lzma.FORMAT_ALONE).decode("utf-8")

        if mods & (64 | 512):
            speed_mult = 1.5
        elif mods & 256:
            speed_mult = 0.75
        else:
            speed_mult = 1.0

        frame_dts: list[float] = []
        velocities: list[float] = []
        holds: list[float] = []
        taps: list[tuple[float, int]] = []

        spawn_passed = False
        prev_x = 0.0
        prev_y = 0.0
        prev_vel: float | None = None
        max_acc = 0.0
        teleports = 0
        prev_k1 = False
        prev_k2 = False
        k1_start = 0.0
        k2_start = 0.0
        real_t = 0.0

        for tok in raw.split(","):
            if not tok:
                continue
            parts = tok.split("|")
            if len(parts) != 4:
                continue
            w = int(parts[0])
            if w == -12345:
                continue
            x = float(parts[1])
            y = float(parts[2])
            z = int(parts[3])

            real_dt = w / speed_mult if w > 0 else 0.0
            if w > 0:
                real_t += real_dt

            k1 = (z & 5) != 0
            k2 = (z & 10) != 0

            if not spawn_passed:
                if w <= 0 or not (0.0 <= x <= 512.0 and 0.0 <= y <= 384.0):
                    continue
                spawn_passed = True
                prev_x, prev_y = x, y
                if k1:
                    k1_start = real_t
                    taps.append((real_t, 1))
                if k2:
                    k2_start = real_t
                    taps.append((real_t, 2))
                prev_k1, prev_k2 = k1, k2
                continue

            if w > 0:
                frame_dts.append(real_dt)
                ds = math.hypot(x - prev_x, y - prev_y)
                dt_s = real_dt / 1000.0
                v = ds / dt_s
                velocities.append(v)
                if prev_vel is not None:
                    acc = abs(v - prev_vel) / dt_s
                    if acc > max_acc:
                        max_acc = acc
                prev_vel = v
                if ds > 150.0 and real_dt <= 20.0:
                    teleports += 1
                prev_x, prev_y = x, y

            if not prev_k1 and k1:
                k1_start = real_t
                taps.append((real_t, 1))
            elif prev_k1 and not k1 and real_t > k1_start:
                holds.append(real_t - k1_start)

            if not prev_k2 and k2:
                k2_start = real_t
                taps.append((real_t, 2))
            elif prev_k2 and not k2 and real_t > k2_start:
                holds.append(real_t - k2_start)

            prev_k1, prev_k2 = k1, k2

        if not frame_dts:
            return False

        _ = statistics.median(frame_dts)
        if velocities:
            velocities.sort()
            _ = velocities[int(0.95 * (len(velocities) - 1))]
        if holds:
            _ = statistics.fmean(holds)
        if len(taps) >= 2:
            _ = [taps[i][0] - taps[i - 1][0] for i in range(1, len(taps)) if 0 < taps[i][0] - taps[i - 1][0] <= 2000.0]
        return True
    except Exception:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark C++20 _osr_engine vs pure-Python lzma baseline")
    parser.add_argument(
        "--max-replays",
        type=int,
        default=300,
        help="Max replays for the apples-to-apples C++ vs Python comparison (default: 300)",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    replays_dir = repo_root / "data" / "bronze" / "replays"
    out_path = repo_root / "outputs" / "benchmark_results.json"

    paths = sorted(p for p in replays_dir.glob("*.osr") if p.is_file())
    if not paths:
        raise SystemExit(f"No .osr files found in {replays_dir}. Run generate_sample_osr.py first.")

    # Apples-to-apples subset (for large corpora like osu!3k)
    subset_paths = paths[: min(len(paths), max(1, args.max_replays))]
    subset_strs = [str(p.resolve()) for p in subset_paths]
    subset_bytes = sum(p.stat().st_size for p in subset_paths)

    # Warm-up C++ engine once
    _ = _osr_engine.parse_replay_batch(subset_strs[: min(8, len(subset_strs))])

    # C++20 batch benchmark on subset (average of 3 runs)
    cpp_runs: list[float] = []
    cpp_ok = 0
    for _ in range(3):
        t0 = time.perf_counter()
        res = _osr_engine.parse_replay_batch(subset_strs)
        cpp_runs.append(time.perf_counter() - t0)
        cpp_ok = sum(1 for ok in res["ok"] if ok)
    cpp_sec = statistics.fmean(cpp_runs)

    # Pure-Python baseline benchmark on the exact same subset (1 full pass)
    t0 = time.perf_counter()
    py_ok = sum(1 for p in subset_paths if parse_replay_python(p))
    py_sec = time.perf_counter() - t0

    n = len(subset_paths)
    cpp_rps = n / max(cpp_sec, 1e-9)
    py_rps = n / max(py_sec, 1e-9)
    speedup = py_sec / max(cpp_sec, 1e-9)

    # Full-corpus C++20 batch benchmark
    all_strs = [str(p.resolve()) for p in paths]
    all_bytes = sum(p.stat().st_size for p in paths)
    t0 = time.perf_counter()
    full_res = _osr_engine.parse_replay_batch(all_strs)
    full_cpp_sec = time.perf_counter() - t0
    full_cpp_ok = sum(1 for ok in full_res["ok"] if ok)
    full_cpp_rps = len(paths) / max(full_cpp_sec, 1e-9)

    results = {
        "measured_at_utc": datetime.now(timezone.utc).isoformat(),
        "replay_count": n,
        "total_bytes": subset_bytes,
        "cpp_decoded_ok": cpp_ok,
        "python_decoded_ok": py_ok,
        "cpp_seconds": round(cpp_sec, 6),
        "python_seconds": round(py_sec, 6),
        "cpp_replays_per_sec": round(cpp_rps, 2),
        "python_replays_per_sec": round(py_rps, 2),
        "speedup_x": round(speedup, 2),
        "full_corpus_count": len(paths),
        "full_corpus_bytes": all_bytes,
        "full_corpus_decoded_ok": full_cpp_ok,
        "full_corpus_cpp_seconds": round(full_cpp_sec, 6),
        "full_corpus_cpp_replays_per_sec": round(full_cpp_rps, 2),
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    print(
        f"Benchmark ({n} replay subset, {subset_bytes / (1024 * 1024):.2f} MiB):\n"
        f"  C++20 batch : {cpp_sec:.4f}s ({cpp_rps:.1f} replays/s, ok={cpp_ok})\n"
        f"  Python lzma : {py_sec:.4f}s ({py_rps:.1f} replays/s, ok={py_ok})\n"
        f"  Speedup     : {speedup:.2f}x\n"
        f"Full corpus ({len(paths)} replays, {all_bytes / (1024 * 1024):.2f} MiB):\n"
        f"  C++20 batch : {full_cpp_sec:.4f}s ({full_cpp_rps:.1f} replays/s, ok={full_cpp_ok})"
    )


if __name__ == "__main__":
    main()
