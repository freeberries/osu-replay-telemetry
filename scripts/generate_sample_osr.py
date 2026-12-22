"""Generate synthetic binary .osr replays and matching data/bronze/data.csv.

All generated replays use genuine LZMA-Alone compression (format=lzma.FORMAT_ALONE),
map-time frame deltas scaled by the mod speed multiplier (1.5x DT/NC, 0.75x HT, 1.0x NM),
a leading out-of-playfield spawn frame ``0|256|-500|0,``, and a trailing ``-12345`` sentinel.
"""

from __future__ import annotations

import csv
import hashlib
import lzma
import math
import random
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path

MOD_NM = 0
MOD_HD = 8
MOD_HR = 16
MOD_DT = 64
MOD_HT = 256
MOD_NC = 576      # NC (512) | DT (64)
MOD_HDDT = 72     # HD (8) | DT (64)
MOD_HDHR = 24     # HD (8) | HR (16)
MOD_HDNC = 584    # HD (8) | NC (512) | DT (64)

MOD_POOL: tuple[int, ...] = (
    MOD_NM,
    MOD_NM,
    MOD_HD,
    MOD_HR,
    MOD_HDHR,
    MOD_DT,
    MOD_HDDT,
    MOD_NC,
    MOD_HDNC,
    MOD_HT,
)


def encode_uleb128(value: int) -> bytes:
    if value < 0:
        raise ValueError("ULEB128 requires non-negative integer")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value != 0:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def encode_osu_string(text: str) -> bytes:
    if not text:
        return b"\x00"
    raw = text.encode("utf-8")
    return b"\x0b" + encode_uleb128(len(raw)) + raw


def speed_multiplier(mods: int) -> float:
    if mods & (MOD_DT | 512):
        return 1.5
    if mods & MOD_HT:
        return 0.75
    return 1.0


def build_osr_bytes(
    *,
    player_name: str,
    beatmap_md5: str,
    replay_md5: str,
    mods: int,
    frames_text: str,
    count_300: int = 450,
    count_100: int = 12,
    count_50: int = 1,
    count_miss: int = 2,
    total_score: int = 4_250_000,
    max_combo: int = 610,
    perfect: int = 0,
    game_version: int = 20250101,
    timestamp_ticks: int = 638700000000000000,
    include_online_id: bool = True,
) -> bytes:
    """Serialize a valid binary osu! .osr replay payload."""
    compressed = lzma.compress(frames_text.encode("utf-8"), format=lzma.FORMAT_ALONE)

    buf = bytearray()
    buf += struct.pack("<Bi", 0, game_version)
    buf += encode_osu_string(beatmap_md5)
    buf += encode_osu_string(player_name)
    buf += encode_osu_string(replay_md5)
    buf += struct.pack("<HHHHHH", count_300, count_100, count_50, 90, 8, count_miss)
    buf += struct.pack("<iHB", total_score, max_combo, perfect)
    buf += struct.pack("<i", mods)
    buf += encode_osu_string("1000|1,2000|0.95,3000|1")
    buf += struct.pack("<q", timestamp_ticks)
    buf += struct.pack("<i", len(compressed))
    buf += compressed
    if include_online_id:
        buf += struct.pack("<q", 4_500_000_000)
    return bytes(buf)


def synthesize_frames(
    rng: random.Random,
    *,
    rank_tier: str,
    star: float,
    mods: int,
    n_frames: int = 650,
    profile: str = "normal",
) -> str:
    """Create realistic w|x|y|z replay frames with map-time deltas."""
    mult = speed_multiplier(mods)
    has_hr = bool(mods & MOD_HR)
    has_hd = bool(mods & MOD_HD)
    has_dt = bool(mods & (MOD_DT | 512))

    # Tier-dependent tap consistency & alternation habits
    tier_cfg = {
        "Top 1k": {"tap_jit": 5.5, "hold_mean": 52.0, "hold_jit": 8.0, "alt_prob": 0.92, "base_speed": 1.35},
        "1k-10k": {"tap_jit": 9.5, "hold_mean": 60.0, "hold_jit": 11.5, "alt_prob": 0.78, "base_speed": 1.15},
        "10k-50k": {"tap_jit": 14.5, "hold_mean": 70.0, "hold_jit": 15.0, "alt_prob": 0.56, "base_speed": 0.96},
        "50k+": {"tap_jit": 21.0, "hold_mean": 82.0, "hold_jit": 20.0, "alt_prob": 0.35, "base_speed": 0.78},
    }[rank_tier]

    # Leading out-of-playfield spawn frame (must be guarded by C++ decoder)
    parts: list[str] = ["0|256|-500|0"]

    x = 256.0
    y = 192.0
    angle = rng.uniform(0.0, math.tau)
    angular_vel = (0.045 + 0.012 * star) * (1.22 if has_dt else 1.0) * (1.08 if has_hr else 1.0)
    radius_x = 120.0 + (30.0 if has_hr else 0.0)
    radius_y = 85.0 + (22.0 if has_hr else 0.0)

    # First in-playfield frame
    parts.append(f"{max(1, int(round(12.0 * mult)))}|{x:.2f}|{y:.2f}|0")

    base_real_dt = 6.0 if profile == "compressed_dt" else (11.5 if has_dt else 13.0)
    dt_jit = 0.25 if profile == "compressed_dt" else (1.2 if has_hd else 1.6)

    tap_period_real = max(72.0, (195.0 - 14.0 * star) / (1.28 if has_dt else 1.0))
    next_tap_t = 30.0
    active_key = 1  # 1 -> K1|M1 (5), 2 -> K2|M2 (10)
    k1_release_t = -1.0
    k2_release_t = -1.0
    real_t = 0.0

    teleport_frames = set()
    if profile == "teleport":
        step = max(40, n_frames // 6)
        teleport_frames = {step * k for k in range(1, 6)}

    for i in range(n_frames):
        if profile == "uniform_hold":
            # Fixed-cadence polling so uniform 48ms holds aren't jittered by frame quantization
            real_dt = 12.0
        else:
            real_dt = max(2.0, rng.gauss(base_real_dt, dt_jit))
        if profile == "compressed_dt":
            real_dt = max(3.0, min(7.2, real_dt))

        # Scale real-time delta to map-time w (integer ms)
        w = max(1, int(round(real_dt * mult)))
        actual_real_dt = w / mult
        real_t += actual_real_dt

        if i in teleport_frames:
            # Instantaneous > 220px jump within a single short frame
            x = 40.0 if x > 256.0 else 472.0
            y = 40.0 if y > 192.0 else 344.0
        else:
            angle += angular_vel * tier_cfg["base_speed"] * (1.0 + rng.uniform(-0.15, 0.15))
            tx = 256.0 + radius_x * math.cos(angle) + 38.0 * math.sin(2.3 * angle)
            ty = 192.0 + radius_y * math.sin(1.7 * angle) + 26.0 * math.cos(2.9 * angle)
            # Smooth interpolation plus slight aim jitter
            alpha = 0.42 if has_dt else 0.34
            x = max(12.0, min(500.0, x + alpha * (tx - x) + rng.gauss(0.0, 2.2)))
            y = max(12.0, min(372.0, y + alpha * (ty - y) + rng.gauss(0.0, 2.2)))

        # Trigger keypresses
        if real_t >= next_tap_t:
            if profile == "uniform_hold":
                hold_ms = 47.5  # exact 4x12ms frame span (no float boundary drift)
            else:
                hold_ms = max(18.0, rng.gauss(tier_cfg["hold_mean"], tier_cfg["hold_jit"]))

            if active_key == 1:
                k1_release_t = real_t + hold_ms
            else:
                k2_release_t = real_t + hold_ms

            if rng.random() < tier_cfg["alt_prob"]:
                active_key = 2 if active_key == 1 else 1

            tap_jit = 1.2 if profile == "uniform_hold" else tier_cfg["tap_jit"]
            next_tap_t = real_t + max(42.0, rng.gauss(tap_period_real, tap_jit))

        z = 0
        if real_t < k1_release_t:
            z |= 1 | 4  # M1 | K1 (like real osu!)
        if real_t < k2_release_t:
            z |= 2 | 8  # M2 | K2

        parts.append(f"{w}|{x:.2f}|{y:.2f}|{z}")

    # Trailing sentinel frame (must be skipped by decoder)
    parts.append("-12345|0|0|123456")
    return ",".join(parts) + ","


def write_corrupted_replay(path: Path, kind: int) -> None:
    if kind == 0:
        path.write_bytes(b"\x00\x01\x02")  # Truncated header
    elif kind == 1:
        path.write_bytes(b"\x00" + struct.pack("<i", 20250101) + b"\x99abc")  # Invalid string marker
    elif kind == 2:
        # Valid header but invalid compressed_length exceeding EOF
        buf = bytearray(struct.pack("<Bi", 0, 20250101))
        buf += encode_osu_string("deadbeef") * 3
        buf += struct.pack("<HHHHHH", 1, 0, 0, 0, 0, 0)
        buf += struct.pack("<iHB", 100, 1, 0)
        buf += struct.pack("<i", 0)
        buf += b"\x00"
        buf += struct.pack("<q", 638700000000000000)
        buf += struct.pack("<i", 99999)
        buf += b"not-enough-bytes"
        path.write_bytes(bytes(buf))
    else:
        # Valid header with garbage LZMA bytes
        buf = bytearray(struct.pack("<Bi", 0, 20250101))
        buf += encode_osu_string("cafebabe") * 3
        buf += struct.pack("<HHHHHH", 10, 0, 0, 0, 0, 0)
        buf += struct.pack("<iHB", 1000, 10, 0)
        buf += struct.pack("<i", 0)
        buf += b"\x00"
        buf += struct.pack("<q", 638700000000000000)
        garbage = b"\x5d\x00\x00\x80\x00\xff\xff\xff\xff\xff\xff\xff\xffGARBAGE_STREAM_DATA"
        buf += struct.pack("<i", len(garbage))
        buf += garbage
        path.write_bytes(bytes(buf))


def main() -> None:
    rng = random.Random(42)
    repo_root = Path(__file__).resolve().parents[1]
    bronze_dir = repo_root / "data" / "bronze"
    replays_dir = bronze_dir / "replays"
    replays_dir.mkdir(parents=True, exist_ok=True)

    # Clear old generated .osr files (preserve .gitkeep)
    for existing in replays_dir.glob("*.osr"):
        existing.unlink()

    base_time = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    rows: list[dict[str, object]] = []
    replay_idx = 1

    tier_rank_ranges = [
        ("Top 1k", 1, 1000, (5.8, 8.6)),
        ("1k-10k", 1001, 10000, (4.9, 7.3)),
        ("10k-50k", 10001, 50000, (4.1, 6.4)),
        ("50k+", 50001, 250000, (3.2, 5.4)),
    ]

    # 1. 200 normal replays (50 per tier)
    for tier, r_lo, r_hi, (s_lo, s_hi) in tier_rank_ranges:
        for i in range(50):
            fname = f"replay_{replay_idx:04d}.osr"
            replay_idx += 1

            mods = MOD_POOL[i % len(MOD_POOL)]
            rank = rng.randint(r_lo, r_hi)
            star = round(rng.uniform(s_lo, s_hi), 2)
            acc = round(min(100.0, max(86.0, rng.gauss(97.8 if tier == "Top 1k" else 95.4, 1.8))), 2)
            pp = round(max(45.0, (star ** 2.75) * (acc / 100.0) * (1.22 if mods & (MOD_DT | 512) else 1.0) * rng.uniform(0.92, 1.08)), 1)
            play_time = (base_time + timedelta(minutes=replay_idx * 17)).isoformat()
            player = f"player_{tier.replace(' ', '').replace('+', 'plus')}_{i:02d}"

            frames = synthesize_frames(
                rng,
                rank_tier=tier,
                star=star,
                mods=mods,
                n_frames=rng.randint(520, 820),
                profile="normal",
            )
            osr_bytes = build_osr_bytes(
                player_name=player,
                beatmap_md5=hashlib.md5(f"bm_{replay_idx}".encode()).hexdigest(),
                replay_md5=hashlib.md5(f"rp_{replay_idx}".encode()).hexdigest(),
                mods=mods,
                frames_text=frames,
                count_300=rng.randint(250, 750),
                count_100=rng.randint(2, 40),
                count_50=rng.randint(0, 6),
                count_miss=rng.randint(0, 8),
                total_score=rng.randint(900_000, 12_000_000),
                max_combo=rng.randint(180, 900),
                perfect=1 if acc > 99.6 else 0,
            )
            (replays_dir / fname).write_bytes(osr_bytes)

            rows.append(
                {
                    "star": star,
                    "mods": mods,
                    "map_acc": acc,
                    "pp": pp,
                    "play_time": play_time,
                    "global_rank": rank,
                    "replay_file": fname,
                }
            )

    # 2. 12 synthetic behavioral profile outliers (4 each)
    outlier_specs = [("uniform_hold", 4), ("compressed_dt", 4), ("teleport", 4)]
    for profile_name, count in outlier_specs:
        for i in range(count):
            fname = f"replay_{replay_idx:04d}.osr"
            replay_idx += 1

            tier, r_lo, r_hi, (s_lo, s_hi) = tier_rank_ranges[i % len(tier_rank_ranges)]
            mods = MOD_POOL[(i * 2) % len(MOD_POOL)]
            rank = rng.randint(r_lo, r_hi)
            star = round(rng.uniform(s_lo, s_hi), 2)
            acc = round(rng.uniform(96.5, 99.8), 2)
            pp = round(max(120.0, (star ** 2.8) * 1.1), 1)
            play_time = (base_time + timedelta(minutes=replay_idx * 17)).isoformat()
            player = f"outlier_{profile_name}_{i:02d}"

            frames = synthesize_frames(
                rng,
                rank_tier=tier,
                star=star,
                mods=mods,
                n_frames=700,
                profile=profile_name,
            )
            osr_bytes = build_osr_bytes(
                player_name=player,
                beatmap_md5=hashlib.md5(f"bm_{replay_idx}".encode()).hexdigest(),
                replay_md5=hashlib.md5(f"rp_{replay_idx}".encode()).hexdigest(),
                mods=mods,
                frames_text=frames,
            )
            (replays_dir / fname).write_bytes(osr_bytes)

            rows.append(
                {
                    "star": star,
                    "mods": mods,
                    "map_acc": acc,
                    "pp": pp,
                    "play_time": play_time,
                    "global_rank": rank,
                    "replay_file": fname,
                }
            )

    # 3. 8 intentionally corrupted .osr files (also listed in CSV so they're tested end-to-end)
    for i in range(8):
        fname = f"corrupt_{i + 1:02d}.osr"
        write_corrupted_replay(replays_dir / fname, i % 4)
        rows.append(
            {
                "star": 5.5,
                "mods": MOD_NM,
                "map_acc": 95.0,
                "pp": 210.0,
                "play_time": (base_time + timedelta(hours=i + 1)).isoformat(),
                "global_rank": 15000 + i * 1000,
                "replay_file": fname,
            }
        )

    # 4. 5 valid .osr files NOT listed in data.csv (missing_metadata)
    for i in range(5):
        fname = f"unmatched_{i + 1:02d}.osr"
        frames = synthesize_frames(rng, rank_tier="1k-10k", star=6.0, mods=MOD_NM, n_frames=320)
        (replays_dir / fname).write_bytes(
            build_osr_bytes(
                player_name=f"orphan_player_{i}",
                beatmap_md5=hashlib.md5(f"orphan_bm_{i}".encode()).hexdigest(),
                replay_md5=hashlib.md5(f"orphan_rp_{i}".encode()).hexdigest(),
                mods=MOD_NM,
                frames_text=frames,
            )
        )

    # 5. 3 metadata CSV rows with missing .osr files (missing_osr_file)
    for i in range(3):
        rows.append(
            {
                "star": 6.2,
                "mods": MOD_HD,
                "map_acc": 97.4,
                "pp": 340.0,
                "play_time": (base_time + timedelta(days=i + 1)).isoformat(),
                "global_rank": 4200 + i * 500,
                "replay_file": f"missing_replay_{i + 1:02d}.osr",
            }
        )

    csv_path = bronze_dir / "data.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["star", "mods", "map_acc", "pp", "play_time", "global_rank", "replay_file"],
        )
        writer.writeheader()
        writer.writerows(rows)

    total_osr = len(list(replays_dir.glob("*.osr")))
    print(f"Generated {total_osr} .osr files in {replays_dir}")
    print(f"Generated {len(rows)} metadata rows in {csv_path}")


if __name__ == "__main__":
    main()
