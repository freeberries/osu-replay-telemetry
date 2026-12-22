#include "osr_decoder.hpp"

#include <lzma.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <charconv>
#include <cmath>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <limits>
#include <numeric>
#include <stdexcept>
#include <string_view>
#include <thread>
#include <utility>

namespace osr {
namespace {

constexpr uint64_t kLzmaMemLimitBytes = 256ULL * 1024ULL * 1024ULL;      // 256 MiB
constexpr size_t kMaxDecompressedBytes = 128ULL * 1024ULL * 1024ULL;     // 128 MiB
constexpr size_t kMaxStringBytes = 32ULL * 1024ULL * 1024ULL;            // 32 MiB
constexpr size_t kDecompressChunkBytes = 65536;                          // 64 KiB
constexpr int32_t kModDT = 64;
constexpr int32_t kModHT = 256;
constexpr int32_t kModNC = 512;

constexpr uint32_t kKeyM1 = 1u;
constexpr uint32_t kKeyM2 = 2u;
constexpr uint32_t kKeyK1 = 4u;
constexpr uint32_t kKeyK2 = 8u;

std::string path_to_utf8(const std::filesystem::path& p) {
    const auto u8 = p.u8string();
    return std::string(reinterpret_cast<const char*>(u8.data()), u8.size());
}

class BinaryReader {
public:
    BinaryReader(const uint8_t* data, size_t size) : data_(data), size_(size) {}

    [[nodiscard]] size_t remaining() const noexcept { return size_ - pos_; }

    template <typename T>
    T read_le() {
        static_assert(std::is_trivially_copyable_v<T>);
        if (remaining() < sizeof(T)) {
            throw std::runtime_error("Unexpected EOF while reading binary header");
        }
        T value{};
        std::memcpy(&value, data_ + pos_, sizeof(T));
        pos_ += sizeof(T);
        return value;
    }

    const uint8_t* read_bytes(size_t n) {
        if (remaining() < n) {
            throw std::runtime_error("Unexpected EOF while reading byte block");
        }
        const uint8_t* ptr = data_ + pos_;
        pos_ += n;
        return ptr;
    }

    uint64_t read_uleb128() {
        uint64_t result = 0;
        unsigned shift = 0;
        while (true) {
            if (remaining() == 0) {
                throw std::runtime_error("Unexpected EOF inside ULEB128 integer");
            }
            const uint8_t byte = data_[pos_++];
            if (shift == 63 && (byte & 0x7Eu) != 0) {
                throw std::runtime_error("ULEB128 integer overflow");
            }
            result |= static_cast<uint64_t>(byte & 0x7Fu) << shift;
            if ((byte & 0x80u) == 0) {
                return result;
            }
            shift += 7;
            if (shift > 63) {
                throw std::runtime_error("ULEB128 integer exceeds 64 bits");
            }
        }
    }

    std::string read_osu_string() {
        const uint8_t flag = read_le<uint8_t>();
        if (flag == 0x00) {
            return {};
        }
        if (flag != 0x0b) {
            throw std::runtime_error("Invalid osu! string marker byte");
        }
        const uint64_t len = read_uleb128();
        if (len > kMaxStringBytes) {
            throw std::runtime_error("osu! string length exceeds safety limit");
        }
        if (len > remaining()) {
            throw std::runtime_error("osu! string length exceeds remaining file size");
        }
        const uint8_t* ptr = read_bytes(static_cast<size_t>(len));
        return std::string(reinterpret_cast<const char*>(ptr), static_cast<size_t>(len));
    }

private:
    const uint8_t* data_;
    size_t size_;
    size_t pos_ = 0;
};

std::string decompress_lzma_alone(const uint8_t* compressed, size_t compressed_size) {
    if (compressed_size < 13) {
        throw std::runtime_error("LZMA stream shorter than 13-byte header");
    }

    lzma_stream strm = LZMA_STREAM_INIT;
    const lzma_ret init_ret = lzma_alone_decoder(&strm, kLzmaMemLimitBytes);
    if (init_ret != LZMA_OK) {
        throw std::runtime_error("Failed to initialize LZMA-Alone decoder");
    }

    struct StreamGuard {
        lzma_stream* s;
        ~StreamGuard() { lzma_end(s); }
    } guard{&strm};

    strm.next_in = compressed;
    strm.avail_in = compressed_size;

    std::string output;
    output.reserve(std::min<size_t>(compressed_size * 4, 1024 * 1024));
    std::array<uint8_t, kDecompressChunkBytes> buffer{};

    while (true) {
        strm.next_out = buffer.data();
        strm.avail_out = buffer.size();

        const lzma_ret ret = lzma_code(&strm, LZMA_FINISH);
        const size_t produced = buffer.size() - strm.avail_out;

        if (produced > 0) {
            if (output.size() + produced > kMaxDecompressedBytes) {
                throw std::runtime_error("Decompressed replay payload exceeds safety limit");
            }
            output.append(reinterpret_cast<const char*>(buffer.data()), produced);
        }

        if (ret == LZMA_STREAM_END) {
            break;
        }
        if (ret == LZMA_OK) {
            if (strm.avail_in == 0 && produced == 0) {
                throw std::runtime_error("Truncated LZMA stream (unexpected end of input)");
            }
            continue;
        }
        throw std::runtime_error(
            "LZMA decompression failed (code " + std::to_string(static_cast<int>(ret)) + ")"
        );
    }

    return output;
}

bool parse_i64(std::string_view sv, int64_t& out) noexcept {
    if (sv.empty()) {
        return false;
    }
    const char* first = sv.data();
    const char* last = first + sv.size();
    const auto [ptr, ec] = std::from_chars(first, last, out);
    return ec == std::errc() && ptr == last;
}

bool parse_u32(std::string_view sv, uint32_t& out) noexcept {
    if (sv.empty()) {
        return false;
    }
    const char* first = sv.data();
    const char* last = first + sv.size();
    const auto [ptr, ec] = std::from_chars(first, last, out);
    return ec == std::errc() && ptr == last;
}

bool parse_f64(std::string_view sv, double& out) noexcept {
    if (sv.empty()) {
        return false;
    }
#if defined(_MSC_VER) || (defined(__cpp_lib_to_chars) && __cpp_lib_to_chars >= 201611L)
    const char* first = sv.data();
    const char* last = first + sv.size();
    const auto [ptr, ec] = std::from_chars(first, last, out);
    if (ec == std::errc() && ptr == last && std::isfinite(out)) {
        return true;
    }
#endif
    // Fallback for scientific/edge formatting or older standard libraries
    std::string tmp(sv);
    char* endptr = nullptr;
    out = std::strtod(tmp.c_str(), &endptr);
    return endptr == tmp.c_str() + tmp.size() && std::isfinite(out);
}

double compute_mean(const std::vector<double>& values) noexcept {
    if (values.empty()) {
        return 0.0;
    }
    const double sum = std::accumulate(values.begin(), values.end(), 0.0);
    return sum / static_cast<double>(values.size());
}

double compute_std(const std::vector<double>& values, double mean) noexcept {
    if (values.size() < 2) {
        return 0.0;
    }
    double accum = 0.0;
    for (double v : values) {
        const double d = v - mean;
        accum += d * d;
    }
    return std::sqrt(accum / static_cast<double>(values.size()));
}

double compute_percentile(std::vector<double>& values, double q) {
    if (values.empty()) {
        return 0.0;
    }
    if (values.size() == 1) {
        return values[0];
    }
    const double idx_f = q * static_cast<double>(values.size() - 1);
    const auto lo = static_cast<size_t>(std::floor(idx_f));
    const auto hi = static_cast<size_t>(std::ceil(idx_f));
    std::nth_element(values.begin(), values.begin() + static_cast<std::ptrdiff_t>(lo), values.end());
    const double v_lo = values[lo];
    if (lo == hi) {
        return v_lo;
    }
    const double v_hi = *std::min_element(
        values.begin() + static_cast<std::ptrdiff_t>(lo + 1),
        values.end()
    );
    const double frac = idx_f - static_cast<double>(lo);
    return v_lo + frac * (v_hi - v_lo);
}

std::vector<uint8_t> read_file_bytes(const std::filesystem::path& path) {
    std::ifstream ifs(path, std::ios::binary | std::ios::ate);
    if (!ifs) {
        throw std::runtime_error("Failed to open replay file");
    }
    const std::streampos end_pos = ifs.tellg();
    if (end_pos < 0) {
        throw std::runtime_error("Failed to determine replay file size");
    }
    const auto size = static_cast<size_t>(end_pos);
    std::vector<uint8_t> bytes(size);
    ifs.seekg(0, std::ios::beg);
    if (size > 0 && !ifs.read(reinterpret_cast<char*>(bytes.data()), static_cast<std::streamsize>(size))) {
        throw std::runtime_error("Failed to read replay file contents");
    }
    return bytes;
}

void compute_frame_telemetry(const std::string& stream_text, ReplayTelemetry& result) {
    std::vector<double> frame_dts;
    std::vector<double> velocities;
    std::vector<double> hold_durations;
    std::vector<std::pair<double, int>> tap_events;

    frame_dts.reserve(4096);
    velocities.reserve(4096);
    hold_durations.reserve(512);
    tap_events.reserve(512);

    int64_t sub_8ms_count = 0;
    double real_t_ms = 0.0;

    bool spawn_passed = false;
    bool has_prev_cursor = false;
    bool has_prev_vel = false;
    double prev_x = 0.0;
    double prev_y = 0.0;
    double prev_vel = 0.0;

    bool prev_k1 = false;
    bool prev_k2 = false;
    double k1_press_start = 0.0;
    double k2_press_start = 0.0;

    const char* p = stream_text.data();
    const char* end = p + stream_text.size();

    while (p < end) {
        const char* comma = static_cast<const char*>(std::memchr(p, ',', static_cast<size_t>(end - p)));
        const char* tok_end = comma ? comma : end;
        std::string_view token(p, static_cast<size_t>(tok_end - p));
        p = comma ? (comma + 1) : end;

        // Trim minimal ASCII whitespace
        while (!token.empty() && (token.front() == ' ' || token.front() == '\r' || token.front() == '\n' || token.front() == '\t')) {
            token.remove_prefix(1);
        }
        while (!token.empty() && (token.back() == ' ' || token.back() == '\r' || token.back() == '\n' || token.back() == '\t')) {
            token.remove_suffix(1);
        }
        if (token.empty()) {
            continue;
        }

        const size_t p1 = token.find('|');
        if (p1 == std::string_view::npos) continue;
        const size_t p2 = token.find('|', p1 + 1);
        if (p2 == std::string_view::npos) continue;
        const size_t p3 = token.find('|', p2 + 1);
        if (p3 == std::string_view::npos) continue;

        int64_t w = 0;
        double x = 0.0;
        double y = 0.0;
        uint32_t z = 0;

        if (!parse_i64(token.substr(0, p1), w)) continue;
        if (w == -12345) {
            continue;  // Sentinel frame (seed / end marker)
        }
        if (!parse_f64(token.substr(p1 + 1, p2 - p1 - 1), x)) continue;
        if (!parse_f64(token.substr(p2 + 1, p3 - p2 - 1), y)) continue;
        if (!parse_u32(token.substr(p3 + 1), z)) continue;

        const double real_dt_ms = (w > 0) ? (static_cast<double>(w) / result.speed_mult) : 0.0;
        if (w > 0) {
            real_t_ms += real_dt_ms;
        }

        // Spawn-frame guard: ignore leading intro/spawn frames (w <= 0 or out-of-playfield coords)
        if (!spawn_passed) {
            const bool in_playfield = (x >= 0.0 && x <= 512.0 && y >= 0.0 && y <= 384.0);
            if (w <= 0 || !in_playfield) {
                continue;
            }
            spawn_passed = true;
            has_prev_cursor = true;
            prev_x = x;
            prev_y = y;

            // Initialize key state on the anchor frame
            const bool k1 = (z & (kKeyM1 | kKeyK1)) != 0u;
            const bool k2 = (z & (kKeyM2 | kKeyK2)) != 0u;
            if (k1) {
                result.total_taps++;
                k1_press_start = real_t_ms;
                tap_events.emplace_back(real_t_ms, 1);
            }
            if (k2) {
                result.total_taps++;
                k2_press_start = real_t_ms;
                tap_events.emplace_back(real_t_ms, 2);
            }
            prev_k1 = k1;
            prev_k2 = k2;
            continue;
        }

        // Frame timing & cursor kinematics on positive time delta frames
        if (w > 0) {
            result.frame_count++;
            frame_dts.push_back(real_dt_ms);
            if (real_dt_ms < 8.0) {
                sub_8ms_count++;
            }

            if (has_prev_cursor) {
                const double ds = std::hypot(x - prev_x, y - prev_y);
                const double dt_sec = real_dt_ms / 1000.0;
                const double vel = ds / dt_sec;
                velocities.push_back(vel);

                if (has_prev_vel) {
                    const double acc = std::abs(vel - prev_vel) / dt_sec;
                    if (acc > result.max_cursor_acceleration) {
                        result.max_cursor_acceleration = acc;
                    }
                }
                prev_vel = vel;
                has_prev_vel = true;

                if (ds > 150.0 && real_dt_ms <= 20.0) {
                    result.cursor_teleport_count++;
                }
            }
            prev_x = x;
            prev_y = y;
            has_prev_cursor = true;
        }

        // Keypress edge detection on logical K1 (M1|K1) and K2 (M2|K2)
        const bool k1 = (z & (kKeyM1 | kKeyK1)) != 0u;
        const bool k2 = (z & (kKeyM2 | kKeyK2)) != 0u;

        if (!prev_k1 && k1) {
            result.total_taps++;
            k1_press_start = real_t_ms;
            tap_events.emplace_back(real_t_ms, 1);
        } else if (prev_k1 && !k1) {
            const double hold = real_t_ms - k1_press_start;
            if (hold > 0.0) {
                hold_durations.push_back(hold);
            }
        }

        if (!prev_k2 && k2) {
            result.total_taps++;
            k2_press_start = real_t_ms;
            tap_events.emplace_back(real_t_ms, 2);
        } else if (prev_k2 && !k2) {
            const double hold = real_t_ms - k2_press_start;
            if (hold > 0.0) {
                hold_durations.push_back(hold);
            }
        }

        prev_k1 = k1;
        prev_k2 = k2;
    }

    if (result.frame_count == 0) {
        throw std::runtime_error("No valid gameplay frames decoded");
    }

    // Frame timing metrics
    const double mean_dt = compute_mean(frame_dts);
    result.frame_dt_std_ms = compute_std(frame_dts, mean_dt);
    result.median_frame_dt_ms = compute_percentile(frame_dts, 0.5);
    result.sub_8ms_frame_ratio = static_cast<double>(sub_8ms_count) / static_cast<double>(result.frame_count);

    // Hold duration metrics
    if (!hold_durations.empty()) {
        result.mean_hold_ms = compute_mean(hold_durations);
        result.std_hold_ms = compute_std(hold_durations, result.mean_hold_ms);
    }

    // Tap interval & alternation metrics
    if (tap_events.size() >= 2) {
        std::vector<double> intervals;
        intervals.reserve(tap_events.size() - 1);
        size_t alternations = 0;

        for (size_t i = 1; i < tap_events.size(); ++i) {
            const double dt = tap_events[i].first - tap_events[i - 1].first;
            if (dt > 0.0 && dt <= 2000.0) {
                intervals.push_back(dt);
            }
            if (tap_events[i].second != tap_events[i - 1].second) {
                alternations++;
            }
        }

        if (!intervals.empty()) {
            result.mean_tap_interval_ms = compute_mean(intervals);
            result.tap_interval_std_ms = compute_std(intervals, result.mean_tap_interval_ms);
        }
        result.k1_k2_alternation_ratio =
            static_cast<double>(alternations) / static_cast<double>(tap_events.size() - 1);
    }

    // Cursor velocity metrics
    if (!velocities.empty()) {
        result.mean_cursor_velocity = compute_mean(velocities);
        result.p95_cursor_velocity = compute_percentile(velocities, 0.95);
    }
}

}  // namespace

ReplayTelemetry parse_replay_file(const std::filesystem::path& path) {
    ReplayTelemetry result;
    result.file_path = path_to_utf8(path);
    result.file_name = path_to_utf8(path.filename());

    try {
        const std::vector<uint8_t> bytes = read_file_bytes(path);
        BinaryReader reader(bytes.data(), bytes.size());

        // Exact osu! .osr header layout (little-endian)
        result.game_mode = reader.read_le<uint8_t>();
        result.game_version = reader.read_le<int32_t>();
        result.beatmap_md5 = reader.read_osu_string();
        result.player_name = reader.read_osu_string();
        result.replay_md5 = reader.read_osu_string();
        result.count_300 = reader.read_le<uint16_t>();
        result.count_100 = reader.read_le<uint16_t>();
        result.count_50 = reader.read_le<uint16_t>();
        result.count_geki = reader.read_le<uint16_t>();
        result.count_katu = reader.read_le<uint16_t>();
        result.count_miss = reader.read_le<uint16_t>();
        result.total_score = reader.read_le<int32_t>();
        result.max_combo = reader.read_le<uint16_t>();
        result.perfect_combo = reader.read_le<uint8_t>();
        result.mods_bitmask = reader.read_le<int32_t>();
        result.life_bar_graph = reader.read_osu_string();
        result.timestamp_ticks = reader.read_le<int64_t>();
        result.compressed_length = reader.read_le<int32_t>();

        if (result.compressed_length <= 0) {
            throw std::runtime_error("Invalid compressed_length <= 0");
        }
        if (static_cast<size_t>(result.compressed_length) > reader.remaining()) {
            throw std::runtime_error("compressed_length exceeds remaining file bytes");
        }

        const uint8_t* payload = reader.read_bytes(static_cast<size_t>(result.compressed_length));
        // Optional trailing online_score_id (int64) is ignored if present.

        // Mod speed normalization (map time -> real time)
        if ((result.mods_bitmask & (kModDT | kModNC)) != 0) {
            result.speed_mult = 1.5;
        } else if ((result.mods_bitmask & kModHT) != 0) {
            result.speed_mult = 0.75;
        } else {
            result.speed_mult = 1.0;
        }

        const std::string decompressed = decompress_lzma_alone(
            payload,
            static_cast<size_t>(result.compressed_length)
        );
        compute_frame_telemetry(decompressed, result);

        result.ok = true;
    } catch (const std::exception& ex) {
        result.ok = false;
        result.error_message = ex.what();
    } catch (...) {
        result.ok = false;
        result.error_message = "Unknown decoder exception";
    }

    return result;
}

std::vector<ReplayTelemetry> parse_replay_batch(
    const std::vector<std::filesystem::path>& paths
) {
    const size_t n = paths.size();
    std::vector<ReplayTelemetry> results(n);
    if (n == 0) {
        return results;
    }

    const unsigned hw_threads = std::max(1u, std::thread::hardware_concurrency());
    const size_t num_workers = std::min<size_t>(n, hw_threads);

    if (num_workers <= 1 || n < 4) {
        for (size_t i = 0; i < n; ++i) {
            results[i] = parse_replay_file(paths[i]);
        }
        return results;
    }

    std::atomic<size_t> next_idx{0};
    std::vector<std::thread> workers;
    workers.reserve(num_workers);

    for (size_t t = 0; t < num_workers; ++t) {
        workers.emplace_back([&]() {
            while (true) {
                const size_t i = next_idx.fetch_add(1, std::memory_order_relaxed);
                if (i >= n) {
                    break;
                }
                results[i] = parse_replay_file(paths[i]);
            }
        });
    }

    for (auto& w : workers) {
        w.join();
    }

    return results;
}

}  // namespace osr
