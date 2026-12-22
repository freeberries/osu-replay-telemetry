"""Artifact export, Rich CLI summaries, and offline/static HTML reporting."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import polars as pl
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

DEFAULT_WEB_DIR = Path(__file__).resolve().parents[2] / "web"


def _load_benchmark(benchmark_path: Path) -> dict[str, Any] | None:
    if not benchmark_path.exists():
        return None
    try:
        return json.loads(benchmark_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def export_marts_csv(marts: dict[str, pl.DataFrame], marts_dir: Path) -> dict[str, Path]:
    """Export each Gold mart DataFrame to CSV."""
    marts_dir.mkdir(parents=True, exist_ok=True)
    exported: dict[str, Path] = {}
    for mart_name, df in marts.items():
        csv_path = marts_dir / f"{mart_name}.csv"
        df.write_csv(csv_path)
        exported[mart_name] = csv_path
    return exported


def build_summary_payload(
    ingest_stats: dict[str, Any],
    tier_summary: list[dict[str, Any]],
    marts: dict[str, pl.DataFrame],
    benchmark: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build the unified JSON payload consumed by both the web demo and offline report."""
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "pipeline_stats": ingest_stats,
        "benchmark": benchmark,
        "tier_summary": tier_summary,
        "marts": {
            "rank_tier_mechanics": marts["mart_rank_tier_mechanics"].to_dicts(),
            "mod_kinematics": marts["mart_mod_kinematics"].to_dicts(),
            "telemetry_outliers": marts["mart_telemetry_outliers"].to_dicts(),
        },
        "disclaimer": (
            "Telemetry outliers represent behavioral and hardware profile anomalies "
            "(rapid-trigger keyboards, tablets, custom polling, or offline setups), "
            "not automated cheat verdicts."
        ),
    }


def write_summary_json(
    payload: dict[str, Any],
    outputs_summary_path: Path,
    web_summary_path: Path,
) -> None:
    """Write identical formatted JSON payloads to ``outputs/`` and ``web/data/``."""
    serialized = json.dumps(payload, indent=2)
    outputs_summary_path.parent.mkdir(parents=True, exist_ok=True)
    web_summary_path.parent.mkdir(parents=True, exist_ok=True)
    outputs_summary_path.write_text(serialized, encoding="utf-8")
    web_summary_path.write_text(serialized, encoding="utf-8")


def write_offline_html_report(
    payload: dict[str, Any],
    report_html_path: Path,
    web_dir: Path | None = None,
) -> Path:
    """Inline CSS, JS, and summary JSON into a single offline ``outputs/report.html``."""
    src_web = web_dir if web_dir is not None else DEFAULT_WEB_DIR
    index_html = (src_web / "index.html").read_text(encoding="utf-8")
    styles_css = (src_web / "styles.css").read_text(encoding="utf-8")
    app_js = (src_web / "app.js").read_text(encoding="utf-8")

    # Strip fetch() from offline copy so outputs/report.html reads strictly from #summary-data
    offline_load_summary = (
        "async function loadSummary() {\n"
        '    const inlineEl = document.getElementById("summary-data");\n'
        "    if (!inlineEl || !inlineEl.textContent.trim()) {\n"
        '      throw new Error("Missing inlined #summary-data payload");\n'
        "    }\n"
        "    return JSON.parse(inlineEl.textContent);\n"
        "  }"
    )
    offline_js, replaced_count = re.subn(
        r"async function loadSummary\(\) \{[\s\S]*?\n  \}",
        offline_load_summary,
        app_js,
        count=1,
    )
    if replaced_count != 1 or "fetch(" in offline_js:
        raise RuntimeError("Failed to replace loadSummary() with inline #summary-data loader")

    # Escape closing script tags inside JSON safely for inline <script>
    safe_json = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")

    html = index_html
    html = html.replace(
        '<link rel="stylesheet" href="./styles.css">',
        f"<style>\n{styles_css}\n</style>",
    )
    html = html.replace('  <script src="./app.js" defer></script>\n', "")
    html = html.replace(
        "</body>",
        (
            f'<script id="summary-data" type="application/json">{safe_json}</script>\n'
            "<script>\n"
            'document.addEventListener("DOMContentLoaded", () => {\n'
            f"{offline_js}\n"
            "});\n"
            "</script>\n"
            "</body>"
        ),
    )

    report_html_path.parent.mkdir(parents=True, exist_ok=True)
    report_html_path.write_text(html, encoding="utf-8")
    return report_html_path


def _render_mart_preview(console: Console, title: str, df: pl.DataFrame, max_rows: int = 5) -> None:
    table = Table(title=f"{title} (top {min(max_rows, df.height)} of {df.height})", show_lines=False)
    for col in df.columns:
        table.add_column(col, overflow="fold")
    for row in df.head(max_rows).to_dicts():
        table.add_row(*[str(row[col]) for col in df.columns])
    console.print(table)


def print_rich_summary(
    ingest_stats: dict[str, Any],
    marts: dict[str, pl.DataFrame],
    benchmark: dict[str, Any] | None,
    console: Console | None = None,
) -> None:
    """Render Rich terminal summary and top-5 previews of all three Gold marts."""
    out = console if console is not None else Console()

    lines = [
        f"[bold]Replays discovered:[/bold] {ingest_stats['replays_discovered']}",
        f"[bold green]Decoded OK:[/bold green] {ingest_stats['replays_decoded_ok']}  |  "
        f"[bold cyan]Silver joined rows:[/bold cyan] {ingest_stats['silver_rows']}",
        f"[bold yellow]Unmatched/Rejected:[/bold yellow] {ingest_stats['unmatched_total']} "
        f"(corrupted={ingest_stats['corrupted_count']}, "
        f"missing_meta={ingest_stats['missing_metadata_count']}, "
        f"missing_osr={ingest_stats['missing_osr_file_count']})",
        f"[bold blue]Automation mods (excluded from outliers):[/bold blue] "
        f"{ingest_stats.get('automation_mod_count', 0)} "
        f"(RX={ingest_stats.get('rx_count', 0)}, "
        f"AP={ingest_stats.get('ap_count', 0)}, "
        f"AT={ingest_stats.get('at_count', 0)})",
        f"[bold]C++20 decode time:[/bold] {ingest_stats['cpp_decode_seconds']:.4f}s "
        f"({ingest_stats['cpp_replays_per_sec']:.1f} replays/s)",
    ]

    if benchmark:
        py_rps = benchmark.get("python_replays_per_sec", 0.0)
        cpp_rps = benchmark.get("cpp_replays_per_sec", 0.0)
        speedup = benchmark.get("speedup_x", 0.0)
        lines.append(
            f"[bold magenta]Benchmark:[/bold magenta] C++ {cpp_rps:.1f} replays/s vs. "
            f"Python {py_rps:.1f} replays/s ([bold green]{speedup:.2f}x speedup[/bold green])"
        )

    out.print(Panel("\n".join(lines), title="osu! Raw Replay Telemetry Engine", border_style="bright_blue"))

    _render_mart_preview(out, "Gold Mart 1: mart_rank_tier_mechanics", marts["mart_rank_tier_mechanics"])
    _render_mart_preview(out, "Gold Mart 2: mart_mod_kinematics", marts["mart_mod_kinematics"])
    _render_mart_preview(out, "Gold Mart 3: mart_telemetry_outliers", marts["mart_telemetry_outliers"])


def generate_reports(
    ingest_stats: dict[str, Any],
    tier_summary: list[dict[str, Any]],
    marts: dict[str, pl.DataFrame],
    outputs_dir: Path,
    web_dir: Path | None = None,
    benchmark_path: Path | None = None,
    quiet: bool = False,
) -> dict[str, Any]:
    """Export CSVs, summary JSONs, offline HTML report, and print Rich CLI summary."""
    resolved_web_dir = web_dir if web_dir is not None else DEFAULT_WEB_DIR
    resolved_benchmark_path = (
        benchmark_path if benchmark_path is not None else (outputs_dir / "benchmark_results.json")
    )

    marts_dir = outputs_dir / "marts"
    export_marts_csv(marts, marts_dir)

    benchmark = _load_benchmark(resolved_benchmark_path)
    payload = build_summary_payload(ingest_stats, tier_summary, marts, benchmark)

    write_summary_json(
        payload,
        outputs_dir / "summary.json",
        resolved_web_dir / "data" / "summary.json",
    )
    write_offline_html_report(
        payload,
        outputs_dir / "report.html",
        web_dir=resolved_web_dir,
    )

    if not quiet:
        print_rich_summary(ingest_stats, marts, benchmark)

    return payload
