-- Mart 2: Mod Kinematics
-- Compare how DT/NC, HR, and HD alter real-time cursor velocity and tap-interval variance vs NM.

CREATE OR REPLACE TABLE mart_mod_kinematics AS
WITH cohorts AS (
    SELECT
        'NM' AS mod_cohort,
        star,
        mean_cursor_velocity,
        p95_cursor_velocity,
        mean_tap_interval_ms,
        tap_interval_std_ms,
        median_frame_dt_ms,
        mean_hold_ms,
        k1_k2_alternation_ratio
    FROM replay_telemetry
    WHERE mods_label = 'NM'
      AND NOT is_automation_mod

    UNION ALL

    SELECT
        'DT/NC' AS mod_cohort,
        star,
        mean_cursor_velocity,
        p95_cursor_velocity,
        mean_tap_interval_ms,
        tap_interval_std_ms,
        median_frame_dt_ms,
        mean_hold_ms,
        k1_k2_alternation_ratio
    FROM replay_telemetry
    WHERE (mod_dt = TRUE OR mod_nc = TRUE)
      AND NOT is_automation_mod

    UNION ALL

    SELECT
        'HR' AS mod_cohort,
        star,
        mean_cursor_velocity,
        p95_cursor_velocity,
        mean_tap_interval_ms,
        tap_interval_std_ms,
        median_frame_dt_ms,
        mean_hold_ms,
        k1_k2_alternation_ratio
    FROM replay_telemetry
    WHERE mod_hr = TRUE
      AND NOT is_automation_mod

    UNION ALL

    SELECT
        'HD' AS mod_cohort,
        star,
        mean_cursor_velocity,
        p95_cursor_velocity,
        mean_tap_interval_ms,
        tap_interval_std_ms,
        median_frame_dt_ms,
        mean_hold_ms,
        k1_k2_alternation_ratio
    FROM replay_telemetry
    WHERE mod_hd = TRUE
      AND NOT is_automation_mod
),
agg AS (
    SELECT
        mod_cohort,
        COUNT(*) AS replay_count,
        AVG(star) AS avg_star_raw,
        AVG(mean_cursor_velocity) AS avg_mean_vel_raw,
        AVG(p95_cursor_velocity) AS avg_p95_vel_raw,
        AVG(mean_tap_interval_ms) AS avg_tap_interval_raw,
        AVG(tap_interval_std_ms) AS avg_tap_std_raw,
        AVG(median_frame_dt_ms) AS avg_median_dt_raw,
        AVG(mean_hold_ms) AS avg_hold_raw,
        AVG(k1_k2_alternation_ratio) AS avg_alt_raw
    FROM cohorts
    GROUP BY mod_cohort
),
nm_baseline AS (
    SELECT
        MAX(CASE WHEN mod_cohort = 'NM' THEN avg_p95_vel_raw END) AS nm_p95_vel,
        MAX(CASE WHEN mod_cohort = 'NM' THEN avg_tap_std_raw END) AS nm_tap_std
    FROM agg
)
SELECT
    a.mod_cohort,
    a.replay_count,
    ROUND(a.avg_star_raw, 2) AS avg_star,
    ROUND(a.avg_mean_vel_raw, 1) AS avg_mean_cursor_velocity,
    ROUND(a.avg_p95_vel_raw, 1) AS avg_p95_cursor_velocity,
    ROUND(
        CASE
            WHEN b.nm_p95_vel IS NOT NULL AND b.nm_p95_vel > 0
            THEN ((a.avg_p95_vel_raw - b.nm_p95_vel) / b.nm_p95_vel) * 100.0
            ELSE 0.0
        END,
        2
    ) AS velocity_vs_nm_pct,
    ROUND(a.avg_tap_interval_raw, 2) AS avg_tap_interval_ms,
    ROUND(a.avg_tap_std_raw, 2) AS avg_tap_interval_std_ms,
    ROUND(
        CASE
            WHEN b.nm_tap_std IS NOT NULL AND b.nm_tap_std > 0
            THEN ((a.avg_tap_std_raw - b.nm_tap_std) / b.nm_tap_std) * 100.0
            ELSE 0.0
        END,
        2
    ) AS tap_variance_vs_nm_pct,
    ROUND(a.avg_median_dt_raw, 2) AS avg_median_frame_dt_ms,
    ROUND(a.avg_hold_raw, 2) AS avg_hold_ms,
    ROUND(a.avg_alt_raw, 3) AS avg_alternation_ratio
FROM agg a
CROSS JOIN nm_baseline b
ORDER BY
    CASE a.mod_cohort
        WHEN 'NM' THEN 1
        WHEN 'DT/NC' THEN 2
        WHEN 'HR' THEN 3
        WHEN 'HD' THEN 4
        ELSE 5
    END;
