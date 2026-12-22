#include "osr_decoder.hpp"

#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <filesystem>
#include <string>
#include <vector>

namespace py = pybind11;

namespace {

std::filesystem::path utf8_to_path(const std::string& s) {
    return std::filesystem::path(
        std::u8string(reinterpret_cast<const char8_t*>(s.data()), s.size())
    );
}

py::dict telemetry_to_dict(const osr::ReplayTelemetry& r) {
    py::dict d;
    d["file_path"] = r.file_path;
    d["file_name"] = r.file_name;
    d["ok"] = r.ok;
    d["error_message"] = r.error_message;

    d["game_mode"] = r.game_mode;
    d["game_version"] = r.game_version;
    d["beatmap_md5"] = r.beatmap_md5;
    d["player_name"] = r.player_name;
    d["replay_md5"] = r.replay_md5;
    d["count_300"] = r.count_300;
    d["count_100"] = r.count_100;
    d["count_50"] = r.count_50;
    d["count_geki"] = r.count_geki;
    d["count_katu"] = r.count_katu;
    d["count_miss"] = r.count_miss;
    d["total_score"] = r.total_score;
    d["max_combo"] = r.max_combo;
    d["perfect_combo"] = r.perfect_combo;
    d["mods_bitmask"] = r.mods_bitmask;
    d["life_bar_graph"] = r.life_bar_graph;
    d["timestamp_ticks"] = r.timestamp_ticks;
    d["compressed_length"] = r.compressed_length;
    d["speed_mult"] = r.speed_mult;

    d["frame_count"] = r.frame_count;
    d["median_frame_dt_ms"] = r.median_frame_dt_ms;
    d["frame_dt_std_ms"] = r.frame_dt_std_ms;
    d["sub_8ms_frame_ratio"] = r.sub_8ms_frame_ratio;

    d["total_taps"] = r.total_taps;
    d["mean_hold_ms"] = r.mean_hold_ms;
    d["std_hold_ms"] = r.std_hold_ms;
    d["mean_tap_interval_ms"] = r.mean_tap_interval_ms;
    d["tap_interval_std_ms"] = r.tap_interval_std_ms;
    d["k1_k2_alternation_ratio"] = r.k1_k2_alternation_ratio;

    d["mean_cursor_velocity"] = r.mean_cursor_velocity;
    d["p95_cursor_velocity"] = r.p95_cursor_velocity;
    d["max_cursor_acceleration"] = r.max_cursor_acceleration;
    d["cursor_teleport_count"] = r.cursor_teleport_count;
    return d;
}

template <typename T, typename Getter>
py::list extract_column(const std::vector<osr::ReplayTelemetry>& rows, Getter getter) {
    py::list col(rows.size());
    for (size_t i = 0; i < rows.size(); ++i) {
        col[i] = getter(rows[i]);
    }
    return col;
}

py::dict telemetry_batch_to_columnar(const std::vector<osr::ReplayTelemetry>& rows) {
    py::dict d;
    d["file_path"] = extract_column<std::string>(rows, [](const auto& r) { return r.file_path; });
    d["file_name"] = extract_column<std::string>(rows, [](const auto& r) { return r.file_name; });
    d["ok"] = extract_column<bool>(rows, [](const auto& r) { return r.ok; });
    d["error_message"] = extract_column<std::string>(rows, [](const auto& r) { return r.error_message; });

    d["game_mode"] = extract_column<uint8_t>(rows, [](const auto& r) { return r.game_mode; });
    d["game_version"] = extract_column<int32_t>(rows, [](const auto& r) { return r.game_version; });
    d["beatmap_md5"] = extract_column<std::string>(rows, [](const auto& r) { return r.beatmap_md5; });
    d["player_name"] = extract_column<std::string>(rows, [](const auto& r) { return r.player_name; });
    d["replay_md5"] = extract_column<std::string>(rows, [](const auto& r) { return r.replay_md5; });
    d["count_300"] = extract_column<uint16_t>(rows, [](const auto& r) { return r.count_300; });
    d["count_100"] = extract_column<uint16_t>(rows, [](const auto& r) { return r.count_100; });
    d["count_50"] = extract_column<uint16_t>(rows, [](const auto& r) { return r.count_50; });
    d["count_geki"] = extract_column<uint16_t>(rows, [](const auto& r) { return r.count_geki; });
    d["count_katu"] = extract_column<uint16_t>(rows, [](const auto& r) { return r.count_katu; });
    d["count_miss"] = extract_column<uint16_t>(rows, [](const auto& r) { return r.count_miss; });
    d["total_score"] = extract_column<int32_t>(rows, [](const auto& r) { return r.total_score; });
    d["max_combo"] = extract_column<uint16_t>(rows, [](const auto& r) { return r.max_combo; });
    d["perfect_combo"] = extract_column<uint8_t>(rows, [](const auto& r) { return r.perfect_combo; });
    d["mods_bitmask"] = extract_column<int32_t>(rows, [](const auto& r) { return r.mods_bitmask; });
    d["life_bar_graph"] = extract_column<std::string>(rows, [](const auto& r) { return r.life_bar_graph; });
    d["timestamp_ticks"] = extract_column<int64_t>(rows, [](const auto& r) { return r.timestamp_ticks; });
    d["compressed_length"] = extract_column<int32_t>(rows, [](const auto& r) { return r.compressed_length; });
    d["speed_mult"] = extract_column<double>(rows, [](const auto& r) { return r.speed_mult; });

    d["frame_count"] = extract_column<int64_t>(rows, [](const auto& r) { return r.frame_count; });
    d["median_frame_dt_ms"] = extract_column<double>(rows, [](const auto& r) { return r.median_frame_dt_ms; });
    d["frame_dt_std_ms"] = extract_column<double>(rows, [](const auto& r) { return r.frame_dt_std_ms; });
    d["sub_8ms_frame_ratio"] = extract_column<double>(rows, [](const auto& r) { return r.sub_8ms_frame_ratio; });

    d["total_taps"] = extract_column<int64_t>(rows, [](const auto& r) { return r.total_taps; });
    d["mean_hold_ms"] = extract_column<double>(rows, [](const auto& r) { return r.mean_hold_ms; });
    d["std_hold_ms"] = extract_column<double>(rows, [](const auto& r) { return r.std_hold_ms; });
    d["mean_tap_interval_ms"] = extract_column<double>(rows, [](const auto& r) { return r.mean_tap_interval_ms; });
    d["tap_interval_std_ms"] = extract_column<double>(rows, [](const auto& r) { return r.tap_interval_std_ms; });
    d["k1_k2_alternation_ratio"] = extract_column<double>(rows, [](const auto& r) { return r.k1_k2_alternation_ratio; });

    d["mean_cursor_velocity"] = extract_column<double>(rows, [](const auto& r) { return r.mean_cursor_velocity; });
    d["p95_cursor_velocity"] = extract_column<double>(rows, [](const auto& r) { return r.p95_cursor_velocity; });
    d["max_cursor_acceleration"] = extract_column<double>(rows, [](const auto& r) { return r.max_cursor_acceleration; });
    d["cursor_teleport_count"] = extract_column<int64_t>(rows, [](const auto& r) { return r.cursor_teleport_count; });
    return d;
}

}  // namespace

PYBIND11_MODULE(_osr_engine, m) {
    m.doc() = "C++20 osu! binary .osr replay decoder with bundled static liblzma";

    m.def(
        "parse_replay_file",
        [](const std::string& path_str) {
            const auto path = utf8_to_path(path_str);
            osr::ReplayTelemetry result;
            {
                py::gil_scoped_release release;
                result = osr::parse_replay_file(path);
            }
            return telemetry_to_dict(result);
        },
        py::arg("path"),
        "Parse a single binary .osr replay file and return a telemetry dictionary."
    );

    m.def(
        "parse_replay_batch",
        [](const std::vector<std::string>& path_strs) {
            std::vector<std::filesystem::path> paths;
            paths.reserve(path_strs.size());
            for (const auto& s : path_strs) {
                paths.push_back(utf8_to_path(s));
            }
            std::vector<osr::ReplayTelemetry> results;
            {
                py::gil_scoped_release release;
                results = osr::parse_replay_batch(paths);
            }
            return telemetry_batch_to_columnar(results);
        },
        py::arg("paths"),
        "Parse a batch of binary .osr replay files across worker threads and return columnar lists."
    );
}
