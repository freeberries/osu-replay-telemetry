(async function () {
  "use strict";

  async function loadSummary() {
    const inlineEl = document.getElementById("summary-data");
    if (inlineEl && inlineEl.textContent.trim().length > 0) {
      return JSON.parse(inlineEl.textContent);
    }
    const resp = await fetch("./data/summary.json");
    if (!resp.ok) {
      throw new Error(`Failed to fetch ./data/summary.json (${resp.status})`);
    }
    return await resp.json();
  }

  function escapeHtml(val) {
    return String(val ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function formatNumber(n, digits = 1) {
    const num = Number(n);
    if (!Number.isFinite(num)) return "—";
    return num.toLocaleString(undefined, {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }

  function renderKPIs(data) {
    const s = data.pipeline_stats || {};
    const b = data.benchmark || null;
    const outliers = (data.marts && data.marts.telemetry_outliers) || [];

    const genEl = document.getElementById("generated-at");
    if (data.generated_at_utc) {
      genEl.textContent = `Snapshot: ${new Date(data.generated_at_utc).toLocaleString()}`;
    }

    document.getElementById("kpi-decoded").textContent = `${s.replays_decoded_ok ?? 0} / ${s.replays_discovered ?? 0}`;
    document.getElementById("kpi-silver").textContent = `Silver joined: ${s.silver_rows ?? 0}`;
    document.getElementById("kpi-unmatched").textContent = String(s.unmatched_total ?? 0);
    document.getElementById("kpi-corrupted").textContent =
      `Corrupted: ${s.corrupted_count ?? 0} · Missing: ${(s.missing_metadata_count ?? 0) + (s.missing_osr_file_count ?? 0)}`;

    const rps = b ? b.cpp_replays_per_sec : s.cpp_replays_per_sec;
    const sec = b ? b.cpp_seconds : s.cpp_decode_seconds;
    document.getElementById("kpi-cpp-rps").textContent = `${formatNumber(rps, 0)} /s`;
    document.getElementById("kpi-cpp-time").textContent = `Decode time: ${formatNumber(sec, 4)}s`;

    document.getElementById("kpi-speedup").textContent = b ? `${formatNumber(b.speedup_x, 2)}x` : "N/A";
    document.getElementById("kpi-outliers").textContent = `Profile outliers: ${outliers.length}`;

    if (data.disclaimer) {
      const box = document.getElementById("disclaimer-box");
      box.innerHTML = `<strong>Disclaimer:</strong> ${escapeHtml(data.disclaimer)}`;
    }
  }

  function renderRankTierChart(data) {
    if (typeof Chart === "undefined") return;
    const rows = data.tier_summary || [];
    const labels = rows.map((r) => r.rank_tier);
    const tapStd = rows.map((r) => r.avg_tap_interval_std_ms);
    const p95Vel = rows.map((r) => r.avg_p95_cursor_velocity);

    const ctx = document.getElementById("chart-rank-tiers").getContext("2d");
    new Chart(ctx, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Avg Tap Interval Std (ms)",
            data: tapStd,
            backgroundColor: "rgba(255, 102, 170, 0.72)",
            borderColor: "#ff66aa",
            borderWidth: 1,
            yAxisID: "y",
          },
          {
            label: "Avg p95 Cursor Velocity (px/s)",
            data: p95Vel,
            type: "line",
            borderColor: "#58b4ff",
            backgroundColor: "rgba(88, 180, 255, 0.2)",
            tension: 0.3,
            pointRadius: 5,
            yAxisID: "y1",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { labels: { color: "#e6edf7" } } },
        scales: {
          x: { ticks: { color: "#93a4bd" }, grid: { color: "rgba(38,50,72,0.5)" } },
          y: {
            position: "left",
            title: { display: true, text: "Tap Std (ms)", color: "#ff99c8" },
            ticks: { color: "#93a4bd" },
            grid: { color: "rgba(38,50,72,0.5)" },
          },
          y1: {
            position: "right",
            title: { display: true, text: "p95 Velocity (px/s)", color: "#58b4ff" },
            ticks: { color: "#93a4bd" },
            grid: { drawOnChartArea: false },
          },
        },
      },
    });
  }

  function renderModKinematicsChart(data) {
    if (typeof Chart === "undefined") return;
    const rows = (data.marts && data.marts.mod_kinematics) || [];
    const labels = rows.map((r) => r.mod_cohort);
    const vel = rows.map((r) => r.avg_p95_cursor_velocity);
    const tapStd = rows.map((r) => r.avg_tap_interval_std_ms);

    const ctx = document.getElementById("chart-mod-kinematics").getContext("2d");
    new Chart(ctx, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Avg p95 Cursor Velocity (px/s)",
            data: vel,
            backgroundColor: "rgba(88, 180, 255, 0.72)",
            borderColor: "#58b4ff",
            borderWidth: 1,
            yAxisID: "y",
          },
          {
            label: "Avg Tap Interval Std (ms)",
            data: tapStd,
            backgroundColor: "rgba(52, 211, 153, 0.68)",
            borderColor: "#34d399",
            borderWidth: 1,
            yAxisID: "y1",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { labels: { color: "#e6edf7" } } },
        scales: {
          x: { ticks: { color: "#93a4bd" }, grid: { color: "rgba(38,50,72,0.5)" } },
          y: {
            position: "left",
            title: { display: true, text: "p95 Velocity (px/s)", color: "#58b4ff" },
            ticks: { color: "#93a4bd" },
            grid: { color: "rgba(38,50,72,0.5)" },
          },
          y1: {
            position: "right",
            title: { display: true, text: "Tap Std (ms)", color: "#34d399" },
            ticks: { color: "#93a4bd" },
            grid: { drawOnChartArea: false },
          },
        },
      },
    });
  }

  function renderBenchmarkChart(data) {
    const b = data.benchmark;
    const pill = document.getElementById("benchmark-pill");
    if (!b) {
      pill.textContent = "Run scripts/benchmark.py to populate";
      return;
    }
    pill.textContent = `${formatNumber(b.speedup_x, 2)}x faster (${formatNumber(b.cpp_seconds, 4)}s vs ${formatNumber(b.python_seconds, 4)}s)`;
    if (typeof Chart === "undefined") return;

    const ctx = document.getElementById("chart-benchmark").getContext("2d");
    new Chart(ctx, {
      type: "bar",
      data: {
        labels: ["C++20 _osr_engine (batch)", "Pure Python lzma baseline"],
        datasets: [
          {
            label: "Throughput (replays / sec)",
            data: [b.cpp_replays_per_sec, b.python_replays_per_sec],
            backgroundColor: ["rgba(52, 211, 153, 0.78)", "rgba(251, 191, 36, 0.68)"],
            borderColor: ["#34d399", "#fbbf24"],
            borderWidth: 1,
          },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: {
            title: { display: true, text: "Replays / second (higher is faster)", color: "#93a4bd" },
            ticks: { color: "#93a4bd" },
            grid: { color: "rgba(38,50,72,0.5)" },
          },
          y: {
            ticks: { color: "#e6edf7" },
            grid: { color: "rgba(38,50,72,0.3)" },
          },
        },
      },
    });
  }

  function initOutliersTable(data) {
    const allRows = (data.marts && data.marts.telemetry_outliers) || [];
    const tbody = document.getElementById("outliers-tbody");
    const countEl = document.getElementById("outlier-count");
    const searchEl = document.getElementById("outlier-search");
    const tierEl = document.getElementById("outlier-tier");
    const flagEl = document.getElementById("outlier-flag");

    function render() {
      const q = searchEl.value.trim().toLowerCase();
      const tier = tierEl.value;
      const flag = flagEl.value;

      const filtered = allRows.filter((row) => {
        if (tier && row.rank_tier !== tier) return false;
        if (flag && !String(row.profile_flags || "").includes(flag)) return false;
        if (q) {
          const hay = `${row.replay_file} ${row.player_name} ${row.mods_label} ${row.profile_flags}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });

      countEl.textContent = `${filtered.length} row${filtered.length === 1 ? "" : "s"}`;

      if (filtered.length === 0) {
        tbody.innerHTML = '<tr><td colspan="10" style="color:#93a4bd;text-align:center;padding:20px;">No matching profile outliers.</td></tr>';
        return;
      }

      tbody.innerHTML = filtered
        .map((r) => {
          const tags = String(r.profile_flags || "")
            .split(",")
            .map((f) => f.trim())
            .filter(Boolean)
            .map((f) => `<span class="flag-tag">${escapeHtml(f)}</span>`)
            .join("");

          return `
            <tr>
              <td><code>${escapeHtml(r.replay_file)}</code></td>
              <td>${escapeHtml(r.player_name)}</td>
              <td>${escapeHtml(r.rank_tier)}</td>
              <td>${escapeHtml(r.mods_label)}</td>
              <td>${formatNumber(r.anomaly_score, 1)}</td>
              <td>${formatNumber(r.median_frame_dt_ms, 2)} ms</td>
              <td>${formatNumber(r.std_hold_ms, 2)} ms</td>
              <td>${formatNumber(r.tap_interval_std_ms, 2)} ms</td>
              <td>${escapeHtml(r.cursor_teleport_count)}</td>
              <td>${tags}</td>
            </tr>
          `;
        })
        .join("");
    }

    searchEl.addEventListener("input", render);
    tierEl.addEventListener("change", render);
    flagEl.addEventListener("change", render);
    render();
  }

  try {
    const data = await loadSummary();
    renderKPIs(data);
    renderRankTierChart(data);
    renderModKinematicsChart(data);
    renderBenchmarkChart(data);
    initOutliersTable(data);
  } catch (err) {
    console.error(err);
    document.getElementById("generated-at").textContent = "Failed to load data";
  }
})();
