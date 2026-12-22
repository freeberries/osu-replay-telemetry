#pragma once

#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace osr {

struct ReplayTelemetry {
    // Status
    std::string file_path;
    std::string file_name;
    bool ok = false;
    std::string error_message;

    // Header fields
    uint8_t game_mode = 0;
    int32_t game_version = 0;
    std::string beatmap_md5;
    std::string player_name;
    std::string replay_md5;
    uint16_t count_300 = 0;
    uint16_t count_100 = 0;
    uint16_t count_50 = 0;
    uint16_t count_geki = 0;
    uint16_t count_katu = 0;
    uint16_t count_miss = 0;
    int32_t total_score = 0;
    uint16_t max_combo = 0;
    uint8_t perfect_combo = 0;
    int32_t mods_bitmask = 0;
    std::string life_bar_graph;
    int64_t timestamp_ticks = 0;
    int32_t compressed_length = 0;
    double speed_mult = 1.0;

    // Frame timing telemetry (real-time ms)
    int64_t frame_count = 0;
    double median_frame_dt_ms = 0.0;
    double frame_dt_std_ms = 0.0;
    double sub_8ms_frame_ratio = 0.0;

    // Keypress telemetry (real-time ms)
    int64_t total_taps = 0;
    double mean_hold_ms = 0.0;
    double std_hold_ms = 0.0;
    double mean_tap_interval_ms = 0.0;
    double tap_interval_std_ms = 0.0;
    double k1_k2_alternation_ratio = 0.0;

    // Cursor kinematics (real-time px/s and px/s^2)
    double mean_cursor_velocity = 0.0;
    double p95_cursor_velocity = 0.0;
    double max_cursor_acceleration = 0.0;
    int64_t cursor_teleport_count = 0;
};

ReplayTelemetry parse_replay_file(const std::filesystem::path& path);

std::vector<ReplayTelemetry> parse_replay_batch(
    const std::vector<std::filesystem::path>& paths
);

}  // namespace osr
