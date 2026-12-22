-- Mart 3: Telemetry Profile Outliers
-- Flags mechanical and frame-time profile outliers across replays.
-- NOTE: Results are explicitly framed as behavioral/hardware profile anomalies
-- (e.g., rapid-trigger keyboards, tablets, custom polling, or offline setups),
-- NOT cheat verdicts.

CREATE OR REPLACE TABLE mart_telemetry_outliers AS
WITH tier_stats AS (
    SELECT
        rank_tier,
        AVG(tap_interval_std_ms) AS mean_tap_std,
        NULLIF(STDDEV_POP(tap_interval_std_ms), 0) AS sd_tap_std,
        AVG(std_hold_ms) AS mean_hold_std,
        NULLIF(STDDEV_POP(std_hold_ms), 0) AS sd_hold_std
    FROM replay_telemetry
    WHERE total_taps >= 20
      AND NOT is_automation_mod
    GROUP BY rank_tier
),
scored AS (
    SELECT
        r.replay_file,
        r.player_name,
        r.rank_tier,
        r.global_rank,
        r.star,
        r.mods_label,
        r.pp,
        r.frame_count,
        r.total_taps,
        ROUND(r.median_frame_dt_ms, 2) AS median_frame_dt_ms,
        ROUND(r.sub_8ms_frame_ratio, 3) AS sub_8ms_frame_ratio,
        ROUND(r.mean_hold_ms, 2) AS mean_hold_ms,
        ROUND(r.std_hold_ms, 2) AS std_hold_ms,
        ROUND(r.tap_interval_std_ms, 2) AS tap_interval_std_ms,
        ROUND(r.p95_cursor_velocity, 1) AS p95_cursor_velocity,
        r.cursor_teleport_count,
        (r.total_taps >= 20 AND r.std_hold_ms < 2.2) AS flag_uniform_hold,
        (r.frame_count >= 100 AND (r.median_frame_dt_ms < 8.0 OR r.sub_8ms_frame_ratio > 0.70)) AS flag_compressed_dt,
        (r.cursor_teleport_count >= 3 AND NOT r.mod_td) AS flag_cursor_teleport,
        (
            r.total_taps >= 20
            AND t.sd_tap_std IS NOT NULL
            AND ((t.mean_tap_std - r.tap_interval_std_ms) / t.sd_tap_std) > 2.5
        ) AS flag_extreme_tap_consistency,
        ROUND(
            COALESCE(
                GREATEST(0.0, (t.mean_tap_std - r.tap_interval_std_ms) / t.sd_tap_std),
                0.0
            ),
            2
        ) AS tap_consistency_zscore
    FROM replay_telemetry r
    LEFT JOIN tier_stats t ON r.rank_tier = t.rank_tier
    WHERE NOT r.is_automation_mod
),
flagged AS (
    SELECT
        *,
        CONCAT_WS(
            ', ',
            CASE WHEN flag_uniform_hold THEN 'uniform_hold_profile' ELSE NULL END,
            CASE WHEN flag_compressed_dt THEN 'compressed_frame_dt_profile' ELSE NULL END,
            CASE WHEN flag_cursor_teleport THEN 'cursor_teleport_profile' ELSE NULL END,
            CASE WHEN flag_extreme_tap_consistency THEN 'extreme_tap_consistency_profile' ELSE NULL END
        ) AS profile_flags,
        (
            (CASE WHEN flag_uniform_hold THEN 35.0 ELSE 0.0 END)
            + (CASE WHEN flag_compressed_dt THEN 30.0 ELSE 0.0 END)
            + (CASE WHEN flag_cursor_teleport THEN LEAST(35.0, cursor_teleport_count * 7.0) ELSE 0.0 END)
            + (CASE WHEN flag_extreme_tap_consistency THEN LEAST(25.0, tap_consistency_zscore * 6.0) ELSE 0.0 END)
        ) AS anomaly_score
    FROM scored
)
SELECT
    replay_file,
    player_name,
    rank_tier,
    global_rank,
    star,
    mods_label,
    pp,
    median_frame_dt_ms,
    sub_8ms_frame_ratio,
    mean_hold_ms,
    std_hold_ms,
    tap_interval_std_ms,
    p95_cursor_velocity,
    cursor_teleport_count,
    tap_consistency_zscore,
    ROUND(anomaly_score, 1) AS anomaly_score,
    profile_flags,
    'Behavioral profile anomaly only; rapid-trigger keyboards, tablets, custom polling, or offline setups can trigger similar telemetry.' AS profile_note
FROM flagged
WHERE profile_flags <> ''
ORDER BY anomaly_score DESC, cursor_teleport_count DESC, replay_file ASC;
