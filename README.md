# osu! Raw Replay Telemetry Engine

A production-style local Data Engineering and binary telemetry pipeline built with **C++20** (`pybind11` + static `liblzma` via CMake `FetchContent`), **Python (Polars)**, **Parquet**, **DuckDB**, **Rich**, and a static **HTML / Chart.js** presentation layer.

## Architecture

```
[Bronze: Raw Inputs]
  data/bronze/data.csv ──────────────────────────────┐
  data/bronze/replays/*.osr                          │
        │                                            │
        ▼                                            │
[C++20 Native Engine: osu_pipeline._osr_engine]      │
  pybind11 + static liblzma (xz-5.6.3 FetchContent)  │
  • Strict little-endian .osr & ULEB128 parser       │
  • In-memory LZMA-Alone decompression               │
  • Mod speed normalization (DT/NC=1.5x, HT=0.75x)   │
  • Spawn-frame guard & w|x|y|z kinematics engine    │
  • Multi-threaded batch decoding (GIL released)     │
        │                                            │
        ▼                                            ▼
[Silver: Polars ETL & Quality Gate]
  • mods.py: 10 boolean mod flags + NC-over-DT label
  • replay_telemetry.parquet & unmatched_replays.parquet
        │
        ▼
[Gold: DuckDB Warehouse (data/warehouse/osu.duckdb)]
  • 01_mart_rank_tier_mechanics.sql
  • 02_mart_mod_kinematics.sql
  • 03_mart_telemetry_outliers.sql
        │
        ▼
[Presentation & Artifacts]
  • outputs/marts/*.csv
  • outputs/summary.json & web/data/summary.json
  • Rich CLI summary & top-5 mart previews
  • web/ (static Vercel/GH Pages site) & offline outputs/report.html
```

## Binary `.osr` Layout

Little-endian layout parsed strictly with bounds checks in `cpp/osr_engine/src/osr_decoder.cpp`:

| Field | Type | Notes |
| --- | --- | --- |
| `game_mode` | `uint8` | `0 = osu!standard` |
| `game_version` | `int32` | Client build version (e.g. `20250101`) |
| `beatmap_md5` | osu! string | `0x00` empty, or `0x0b` + ULEB128 len + UTF-8 |
| `player_name` | osu! string | ULEB128-prefixed UTF-8 |
| `replay_md5` | osu! string | ULEB128-prefixed UTF-8 |
| `count_300/100/50/geki/katu/miss` | `uint16 × 6` | Hit judgments |
| `total_score` | `int32` | Replay total score |
| `max_combo` | `uint16` | Peak combo |
| `perfect_combo` | `uint8` | `1` if full combo |
| `mods_bitmask` | `int32` | Used for speed normalization (`DT/NC=1.5`, `HT=0.75`) |
| `life_bar_graph` | osu! string | HP graph samples |
| `timestamp_ticks` | `int64` | Windows 100ns ticks |
| `compressed_length` | `int32` | Byte length of LZMA-Alone payload |
| `compressed_payload` | `uint8[N]` | Stream of `w\|x\|y\|z,` frames (`-12345` skipped) |

### Key Engine Safeguards
- **Mod speed normalization:** Converts map-time delta `w` into real-time `real_dt_ms = w / speed_mult` before computing frame timing, hold durations, tap intervals, cursor velocity (`px/s`), acceleration (`px/s²`), and teleport counts.
- **Spawn-frame guard:** Ignores leading intro/spawn frames (`w <= 0` or out-of-playfield coordinates like `(256, -500)`) before anchoring cursor position so frame-1 jumps never trigger false teleports.
- **`NC` implies `DT`:** When both `NC` (512) and `DT` (64) are set, both boolean flags remain `True` while `mods_label` renders `"NC"` (e.g., `"HDNC"` instead of `"HDDTNC"`).
- **Neutral outlier framing & input caveats:** `mart_telemetry_outliers` flags behavioral and hardware profile anomalies (rapid-trigger keyboards, tablets, custom polling, offline setups), not cheat verdicts. Touch Device (`MOD_TD = 4`) plays are decoded with `mod_td = True` and `"TD"` in `mods_label`, and are excluded from `cursor_teleport_profile` flagging because touchscreen input inherently teleports between taps. Non-TD cursor teleport counts can still occur on legitimate tablet plays due to pen lifts / hover-reacquire jumps across the playfield.

## Setup & Usage

```powershell
# 1. Create virtual environment with uv (Python 3.12)
uv venv --python 3.12 --seed .venv

# 2. Install Python dependencies
uv pip install --python .venv\Scripts\python.exe scikit-build-core pybind11 ninja polars duckdb rich pyarrow pytest

# 3. Compile and install the C++20 extension (fetches static liblzma automatically)
#    On Windows, run from a Visual Studio x64 Developer Prompt (vcvars64.bat):
.venv\Scripts\python.exe -m pip install --no-build-isolation -e .

# 4. Generate 220+ synthetic binary .osr replays & bronze CSV
.venv\Scripts\python.exe scripts/generate_sample_osr.py

# 5. Benchmark C++20 batch engine vs. pure-Python lzma baseline
.venv\Scripts\python.exe scripts/benchmark.py

# 6. Execute full Bronze -> Silver -> Gold pipeline
.venv\Scripts\python.exe -m osu_pipeline run --metadata data/bronze/data.csv --replays-dir data/bronze/replays

# 7. Run pytest suite
.venv\Scripts\python.exe -m pytest -v
```

On Linux (GCC/Clang), step 3 requires no `vcvars64.bat`:
```bash
.venv/bin/python -m pip install --no-build-isolation -e .
```

## Dataset Support

The pipeline supports both schemas transparently via `src/osu_pipeline/quality.py`:

- **Real Kaggle `osu!3k` (`ilymeow/osu3k`):** 3,000 real osu!standard binary `.osr` replays (`141.68 MiB` compressed) joined by `renderid` → `<renderid>.osr`. String `mods` labels in `data.csv` are preserved as `csv_mods` while canonical mod flags are decoded directly from each `.osr` header's `mods_bitmask`. Nullable/`0` ranks are bucketed as `"Unranked"`. Automation mods (`RX = 128`, `AP = 8192`, `AT = 2048`) are flagged (`is_automation_mod`) and excluded from all three Gold marts and outlier detection (`188` excluded in `osu!3k`: `RX = 183`, `AP = 5`, `AT = 0`).
- **Synthetic local corpus (`scripts/generate_sample_osr.py`):** Uses `replay_file` and integer `mods` bitmasks (covered by `pytest`).

## Benchmark Results

Measured on Windows x64 (MSVC 19.44 Release build, static `liblzma` from `xz-5.6.3`) against the **real Kaggle `osu!3k` replay corpus**:

### Apples-to-Apples Comparison (300-replay subset, `14.60 MiB`)

| Engine | Mean Decode Time | Throughput | Valid Decodes | Speedup |
| --- | ---: | ---: | ---: | ---: |
| **C++20 `_osr_engine.parse_replay_batch`** | `0.1327s` | **2,261.4 replays/s** | `300 / 300` | **25.25x** |
| Pure-Python `lzma` baseline | `3.3499s` | `89.6 replays/s` | `300 / 300` | `1.00x` |

### Full Corpus (all 3,000 replays, `141.68 MiB`)

| Engine | Total Decode Time | Throughput | Valid Decodes |
| --- | ---: | ---: | ---: |
| **C++20 `_osr_engine.parse_replay_batch`** | **`1.2695s`** | **2,363.1 replays/s** | **`3,000 / 3,000`** |

Raw measurements are persisted to [outputs/benchmark_results.json](outputs/benchmark_results.json) and surfaced in both [outputs/summary.json](outputs/summary.json) and [web/data/summary.json](web/data/summary.json).
