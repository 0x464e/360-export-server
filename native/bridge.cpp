#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <mutex>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "ins_stitcher.h"
#include "metaData.h"

namespace fs = std::filesystem;
using Strings = std::vector<std::string>;

std::string json_string(const std::string& value) {
    std::string result = "\"";
    for (unsigned char ch : value) {
        if (ch == '"' || ch == '\\') result += '\\';
        if (ch < 32 || ch >= 127) continue;
        result += static_cast<char>(ch);
    }
    return result + "\"";
}

void write_result(const std::string& path, const std::string& content) {
    std::ofstream out(fs::u8path(path), std::ios::trunc);
    out << content << '\n';
    out.close();
    if (!out) throw std::runtime_error("result_write_failed");
}

void probe(const Strings& args) {
    const std::string& input = args.at(3);
    const auto anchor = std::stoll(args.at(4));
    const auto end = std::stoll(args.at(5));
    ins::MediaFileInfo info{};
    const bool media = ins::GetMediaFileInfo({input}, info);
    ins_metadata::MetaDataParser parser;
    const bool parsed = parser.Parse(input);
    std::vector<GyroDataItem_t> gyro;
    std::vector<GpsDataItem_t> gps;
    const bool has_gyro = parsed && parser.GetGyroData(gyro) && !gyro.empty();
    const bool has_gps = parsed && parser.GetGPSData(gps) && !gps.empty();

    const GpsDataItem_t* earliest = nullptr;
    for (const auto& fix : gps) {
        if (!anchor || fix.timestampMs < anchor || fix.timestampMs > end) continue;
        if (!std::isfinite(fix.latitude) || !std::isfinite(fix.longitude) ||
            std::abs(fix.latitude) > 90 || std::abs(fix.longitude) > 180 ||
            (fix.latitude == 0 && fix.longitude == 0)) continue;
        if (!earliest || fix.timestampMs < earliest->timestampMs) earliest = &fix;
    }
    std::ostringstream result;
    result << "{\"protocol\":1,\"sdk\":" << json_string(ins::GetVersion())
           << ",\"media_ok\":" << (media ? "true" : "false")
           << ",\"metadata_ok\":" << (parsed ? "true" : "false")
           << ",\"mode\":" << (media ? static_cast<int>(info.media_type) : -1)
           << ",\"width\":" << info.width << ",\"height\":" << info.height
           << ",\"model\":" << json_string(parsed ? parser.GetCameraType() : "")
           << ",\"gyro\":" << (has_gyro ? "true" : "false")
           << ",\"gps_status\":\"" << (!parsed ? "parse_failure" : !has_gps ? "absent" : !anchor ?
                 "unanchored" : earliest ? "in_clip" : "outside_clip") << "\",\"gps\":";
    if (earliest) {
        const double lat = earliest->north_south == 'S' ? -std::abs(earliest->latitude) : earliest->latitude;
        const double lon = earliest->east_west == 'W' ? -std::abs(earliest->longitude) : earliest->longitude;
        result << std::setprecision(10) << "{\"timestamp_ms\":" << earliest->timestampMs
               << ",\"latitude\":" << lat << ",\"longitude\":" << lon << '}';
    } else {
        result << "null";
    }
    result << '}';
    write_result(args.at(2), result.str());
}

struct RenderPlan {
    std::string input, output, progress;
    int width, height, accessory;
    int64_t bitrate;
    bool ten_bit, flowstate, fusion;
    ins::STITCH_TYPE algorithm;
};

template<typename Stitcher>
void apply(Stitcher& stitcher, const RenderPlan& plan) {
    stitcher.SetInputPath({plan.input});
    stitcher.SetOutputPath(plan.output);
    stitcher.SetOutputSize(plan.width, plan.height);
    stitcher.SetStitchType(plan.algorithm);
    stitcher.SetCameraAccessoryType(static_cast<ins::CameraAccessoryType>(plan.accessory));
    stitcher.EnableFlowState(plan.flowstate);
    stitcher.EnableStitchFusion(plan.fusion);
    stitcher.EnableDenoise(false);
    stitcher.EnableColorPlus(false);
}

bool video(const RenderPlan& plan) {
    // The stitcher must be destroyed before any state captured by callbacks.
    std::mutex lock;
    std::condition_variable changed;
    bool complete = false;
    bool failed = false;
    int last_progress = -1;
    ins::VideoStitcher stitcher;
    apply(stitcher, plan);
    stitcher.EnableDirectionLock(false);
    stitcher.EnableH265Encoder(true);
    stitcher.Enable10BitExport(plan.ten_bit);
    stitcher.SetOutputBitRate(plan.bitrate);
    stitcher.SetStitchStateCallback([&](int error, const char*) {
        if (error == static_cast<int>(ins::SDKErrorCode::E_SUCCESS)) return;
        std::lock_guard<std::mutex> guard(lock);
        failed = true;
        changed.notify_one();
    });
    stitcher.SetStitchProgressCallback([&](int pct, int error) {
        std::lock_guard<std::mutex> guard(lock);
        failed = failed || error != 0;
        complete = pct >= 100;
        if (pct != last_progress) {
            try {
                write_result(plan.progress, "{\"progress\":" + std::to_string(pct / 100.0) + "}");
            } catch (const std::exception&) {
                // Progress is advisory. Completion and validation are independently enforced.
            }
            last_progress = pct;
        }
        changed.notify_one();
    });
    stitcher.StartStitch();
    {
        std::unique_lock<std::mutex> guard(lock);
        changed.wait_for(guard, std::chrono::hours(24), [&] { return complete || failed; });
        if (complete && !failed) return true;
    }
    stitcher.CancelStitch();
    return false;
}

bool photo(const RenderPlan& plan) {
    ins::ImageStitcher stitcher;
    apply(stitcher, plan);
    return stitcher.Stitch();
}

int run(const Strings& args) {
    if (args.size() < 3 || args[0] != "v1") return 2;
    ins::InitEnv();
    ins::SetLogLevel(ins::InsLogLevel::ERR);
    if (ins::GetVersion() != "3.2.0") return 3;
    if (args[1] == "version") {
        write_result(args[2], "{\"protocol\":1,\"sdk\":" + json_string(ins::GetVersion()) + "}");
        return 0;
    }
    if (args[1] == "probe" && args.size() == 6) {
        probe(args);
        return 0;
    }
    if ((args[1] == "photo" || args[1] == "video") && args.size() == 15) {
        const RenderPlan plan{args[3], args[4], args[5], std::stoi(args[7]), std::stoi(args[8]),
                              std::stoi(args[9]), std::stoll(args[10]), args[11] == "1",
                              args[12] == "1", args[13] == "1",
                              args[14] == "ai" ? ins::STITCH_TYPE::AIFLOW : ins::STITCH_TYPE::OPTFLOW};
        if (plan.width <= 0 || plan.width > 16384 || plan.height * 2 != plan.width ||
            plan.accessory < -1 || plan.accessory > 21 ||
            !fs::is_regular_file(fs::u8path(plan.input)) || fs::exists(fs::u8path(plan.output))) return 2;
        ins::SetModelFileRootDir(args[6]);
        const bool ok = args[1] == "photo" ? photo(plan) : video(plan);
        const auto out = fs::u8path(plan.output);
        const bool written = ok && fs::is_regular_file(out) && fs::file_size(out) > 0;
        write_result(args[2], written ? "{\"protocol\":1,\"completed\":true}" :
                                       "{\"protocol\":1,\"completed\":false}");
        return written ? 0 : 4;
    }
    return 2;
}

#ifdef _WIN32
int wmain(int argc, wchar_t** argv) {
#else
int main(int argc, char** argv) {
#endif
    try {
        Strings args;
        for (int i = 1; i < argc; ++i) args.push_back(fs::path(argv[i]).u8string());
        return run(args);
    } catch (const std::exception&) {
        return 5;
    }
}
