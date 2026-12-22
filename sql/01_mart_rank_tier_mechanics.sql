-- Mart 1: Rank Tier Mechanics
-- Compare tap-interval consistency, hold-time distributions, and p95 cursor velocity
-- across global_rank tiers and star-rating buckets.

CREATE OR REPLACE TABLE mart_rank_tier_mechanics AS
WITH ranked AS (
    SELECT
        rank_tier,
        star_bucket,
        star,
        pp,
        map_acc,
        mean_tap_interval_ms,
        tap_interval_std_ms,
        mean_hold_ms,
        std_hold_ms,
        p95_cursor_velocity,
        k1_k2_alternation_ratio
    FROM replay_telemetry
    WHERE frame_count > 0
      AND total_taps > 0
      AND NOT is_automation_mod
)
SELECT
    rank_tier,
    star_bucket,
    COUNT(*) AS replay_count,
    ROUND(AVG(star), 2) AS avg_star,
    ROUND(AVG(pp), 1) AS avg_pp,
    ROUND(AVG(map_acc), 2) AS avg_map_acc,
    ROUND(AVG(mean_tap_interval_ms), 2) AS avg_tap_interval_ms,
    ROUND(AVG(tap_interval_std_ms), 2) AS avg_tap_interval_std_ms,
    ROUND(MEDIAN(mean_hold_ms), 2) AS median_hold_ms,
    ROUND(AVG(std_hold_ms), 2) AS avg_std_hold_ms,
    ROUND(AVG(p95_cursor_velocity), 1) AS avg_p95_cursor_velocity,
    ROUND(AVG(k1_k2_alternation_ratio), 3) AS avg_k1_k2_alternation_ratio
FROM ranked
GROUP BY rank_tier, star_bucket
ORDER BY
    CASE rank_tier
        WHEN 'Top 1k' THEN 1
        WHEN '1k-10k' THEN 2
        WHEN '10k-50k' THEN 3
        WHEN '50k+' THEN 4
        WHEN 'Unranked' THEN 5
        ELSE 6
    END,
    CASE star_bucket
        WHEN '<4*' THEN 1
        WHEN '4-5*' THEN 2
        WHEN '5-6*' THEN 3
        WHEN '6-7*' THEN 4
        ELSE 5
    END;
