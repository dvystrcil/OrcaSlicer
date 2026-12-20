// Filament caps for the outer-wall speed and acceleration
// (quality-first-slicer decision 0010, option A).
#include <catch2/catch_all.hpp>

#include "libslic3r/GCodeReader.hpp"
#include "libslic3r/Print.hpp"
#include "libslic3r/PrintConfig.hpp"

#include "test_helpers.hpp"

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <initializer_list>
#include <string>
#include <string_view>
#include <vector>

using namespace Slic3r;
using namespace Slic3r::Test;

namespace {

// One extruding move under ";TYPE:<feature>".
struct FeatureMove
{
    int    layer;        // 0 is the first layer
    int    tool;         // last T<n> command, 0 before any
    double speed;        // mm/s
    double acceleration; // last M204 S / SET_VELOCITY_LIMIT ACCEL= value, 0 before any
};

std::vector<FeatureMove> feature_moves(const std::string &gcode, const std::string &feature = "Outer wall")
{
    std::vector<FeatureMove> moves;
    int    layer      = -1;
    int    tool       = 0;
    double accel      = 0.;
    bool   in_feature = false;
    GCodeReader reader;
    reader.parse_buffer(gcode, [&](GCodeReader &self, const GCodeReader::GCodeLine &line) {
        const std::string_view comment = line.comment();
        const std::string     &raw     = line.raw();
        if (line.cmd().empty()) {
            if (comment == "LAYER_CHANGE")
                ++layer;
            else if (comment.substr(0, 5) == "TYPE:")
                in_feature = comment.substr(5) == feature;
        } else if (raw.rfind("SET_VELOCITY_LIMIT", 0) == 0) {
            if (const size_t pos = raw.find("ACCEL="); pos != std::string::npos)
                accel = std::atof(raw.c_str() + pos + 6);
        } else if (line.cmd_is("M204")) {
            float s;
            if (line.has_value('S', s))
                accel = s;
        } else if (line.cmd().size() > 1 && line.cmd()[0] == 'T' && std::isdigit((unsigned char) line.cmd()[1])) {
            tool = std::atoi(std::string(line.cmd().substr(1)).c_str());
        } else if (in_feature && layer >= 0 && line.extruding(self) && line.dist_XY(self) > 0) {
            moves.push_back({ layer, tool, line.new_F(self) / 60., accel });
        }
    });
    return moves;
}

// Moves after the first layer (it uses the initial-layer speed), optionally for one tool.
std::vector<FeatureMove> after_first_layer(const std::vector<FeatureMove> &moves, int tool = -1)
{
    std::vector<FeatureMove> out;
    for (const FeatureMove &m : moves)
        if (m.layer > 0 && (tool < 0 || m.tool == tool))
            out.push_back(m);
    return out;
}

double max_speed(const std::vector<FeatureMove> &moves)
{
    double v = 0.;
    for (const FeatureMove &m : moves)
        v = std::max(v, m.speed);
    return v;
}

double min_speed(const std::vector<FeatureMove> &moves)
{
    double v = 1e9;
    for (const FeatureMove &m : moves)
        v = std::min(v, m.speed);
    return v;
}

// A process with the outer wall at 200 mm/s, no cooling slowdown and a volumetric
// limit far above the speeds used, so the process speed reaches every layer.
std::initializer_list<ConfigBase::SetDeserializeItem> base_items()
{
    static const std::initializer_list<ConfigBase::SetDeserializeItem> items{
        { "filament_max_volumetric_speed", "1000" },
        { "outer_wall_speed",            200 },
        { "inner_wall_speed",            200 },
        { "slow_down_for_layer_cooling", false },
        { "enable_arc_fitting",          "disabled" },
        { "skirt_loops",                 0 },
        { "brim_type",                   "no_brim" },
    };
    return items;
}

DynamicPrintConfig cube_config(std::initializer_list<ConfigBase::SetDeserializeItem> extra = {})
{
    DynamicPrintConfig config = DynamicPrintConfig::full_print_config();
    config.set_deserialize_strict(base_items());
    config.set_deserialize_strict(extra);
    return config;
}

} // namespace

TEST_CASE("Without a filament cap the outer wall prints at the process speed", "[FilamentOuterWallCaps]")
{
    const auto moves = after_first_layer(feature_moves(slice({ cube(20) }, cube_config({ { "filament_outer_wall_max_speed", "nil" } }))));
    REQUIRE_FALSE(moves.empty());
    CHECK_THAT(max_speed(moves), Catch::Matchers::WithinAbs(200., 1e-3));
    CHECK_THAT(min_speed(moves), Catch::Matchers::WithinAbs(200., 1e-3));
}

TEST_CASE("A nil cap gives the same G-code as no cap", "[FilamentOuterWallCaps]")
{
    // Strip the config block at the end: it lists every key, the new ones included.
    auto body = [](const std::string &gcode) { return gcode.substr(0, gcode.find("; CONFIG_BLOCK_START")); };
    const std::string plain  = body(slice({ cube(20) }, cube_config()));
    const std::string nilcap = body(slice({ cube(20) }, cube_config({ { "filament_outer_wall_max_speed", "nil" },
                                                                      { "filament_outer_wall_max_acceleration", "nil" } })));
    CHECK(plain == nilcap);
}

TEST_CASE("A filament outer-wall speed cap lowers the outer-wall speed", "[FilamentOuterWallCaps]")
{
    const auto moves = after_first_layer(feature_moves(slice({ cube(20) }, cube_config({ { "filament_outer_wall_max_speed", "115" } }))));
    REQUIRE_FALSE(moves.empty());
    CHECK_THAT(max_speed(moves), Catch::Matchers::WithinAbs(115., 1e-3));
    CHECK_THAT(min_speed(moves), Catch::Matchers::WithinAbs(115., 1e-3));
    // Only the outer wall is capped.
    CHECK_THAT(max_speed(after_first_layer(feature_moves(slice({ cube(20) }, cube_config({ { "filament_outer_wall_max_speed", "115" } })),
                                                    "Inner wall"))), Catch::Matchers::WithinAbs(200., 1e-3));
}

TEST_CASE("The cap combines with the cooling slowdown", "[FilamentOuterWallCaps]")
{
    // A 30 s minimum layer time slows every layer of a 20 mm cube.
    SECTION("dont_slow_down_outer_wall on: the wall stays at the cap on every layer") {
        const auto moves = after_first_layer(feature_moves(slice({ cube(20) }, cube_config({
            { "filament_outer_wall_max_speed", "115" },
            { "slow_down_for_layer_cooling",   true },
            { "slow_down_layer_time",          "30" },
            { "dont_slow_down_outer_wall",     true },
        }))));
        REQUIRE_FALSE(moves.empty());
        CHECK_THAT(max_speed(moves), Catch::Matchers::WithinAbs(115., 1e-3));
        CHECK_THAT(min_speed(moves), Catch::Matchers::WithinAbs(115., 1e-3));
    }
    SECTION("dont_slow_down_outer_wall off: the slowdown lowers the capped wall further") {
        const auto moves = after_first_layer(feature_moves(slice({ cube(20) }, cube_config({
            { "filament_outer_wall_max_speed", "115" },
            { "slow_down_for_layer_cooling",   true },
            { "slow_down_layer_time",          "30" },
            { "dont_slow_down_outer_wall",     false },
        }))));
        REQUIRE_FALSE(moves.empty());
        CHECK(max_speed(moves) <= 115. + 1e-6);
        CHECK(min_speed(moves) < 115.);
    }
}

TEST_CASE("A slower object setting stays slower than the cap", "[FilamentOuterWallCaps]")
{
    const auto moves = after_first_layer(feature_moves(slice_with_object_overrides(
        { cube(20) }, cube_config({ { "filament_outer_wall_max_speed", "115" } }), { { { "outer_wall_speed", "80" } } })));
    REQUIRE_FALSE(moves.empty());
    CHECK_THAT(max_speed(moves), Catch::Matchers::WithinAbs(80., 1e-3));
    CHECK_THAT(min_speed(moves), Catch::Matchers::WithinAbs(80., 1e-3));
}

TEST_CASE("Short outer loops stay under the cap", "[FilamentOuterWallCaps]")
{
    // A 5 mm cube's outer loop (20 mm) is under the small-perimeter length for a
    // 10 mm threshold, so it gets small_perimeter_speed (300 mm/s) instead.
    auto small_cube = [](const char *cap) {
        return after_first_layer(feature_moves(slice({ cube(5) }, cube_config({
            { "small_perimeter_threshold",     "10" },
            { "small_perimeter_speed",         "300" },
            { "filament_outer_wall_max_speed", cap },
        }))));
    };
    const auto uncapped = small_cube("nil");
    REQUIRE_FALSE(uncapped.empty());
    REQUIRE_THAT(max_speed(uncapped), Catch::Matchers::WithinAbs(300., 1e-3)); // the small-perimeter path is exercised

    const auto capped = small_cube("115");
    REQUIRE_FALSE(capped.empty());
    CHECK(max_speed(capped) <= 115. + 1e-6);
}

TEST_CASE("Partly overhanging outer walls stay under the cap", "[FilamentOuterWallCaps]")
{
    // Overhang speeds between the cap and the process speed (150), and one below the cap (50).
    auto overhang = [](const char *cap) {
        return after_first_layer(feature_moves(slice({ TestMesh::overhang }, cube_config({
            { "enable_overhang_speed",         true },
            { "overhang_1_4_speed",            "150" },
            { "overhang_2_4_speed",            "150" },
            { "overhang_3_4_speed",            "150" },
            { "overhang_4_4_speed",            "50" },
            { "filament_outer_wall_max_speed", cap },
        }))));
    };
    auto has_speed = [](const std::vector<FeatureMove> &moves, double v) {
        return std::any_of(moves.begin(), moves.end(), [v](const FeatureMove &m) { return std::abs(m.speed - v) < 1e-3; });
    };
    const auto uncapped = overhang("nil");
    REQUIRE_FALSE(uncapped.empty());
    REQUIRE(has_speed(uncapped, 150.)); // the overhang speeds are exercised

    const auto capped = overhang("115");
    REQUIRE_FALSE(capped.empty());
    CHECK(max_speed(capped) <= 115. + 1e-6);
    // A slower overhang speed is not raised to the cap.
    CHECK_THAT(min_speed(capped), Catch::Matchers::WithinAbs(min_speed(uncapped), 1e-3));
}

TEST_CASE("Each filament's cap applies to its own outer walls", "[FilamentOuterWallCaps]")
{
    DynamicPrintConfig config = multifilament_config(2, {
        { "filament_self_index",           "1,2" },
        { "filament_extruder_variant",     "Direct Drive Standard;Direct Drive Standard" },
        { "enable_prime_tower",            false },
    });
    config.set_deserialize_strict(base_items());
    config.set_deserialize_strict({ { "filament_max_volumetric_speed", "1000,1000" },
                                    { "filament_outer_wall_max_speed", "115,nil" } });
    const std::string gcode = slice_with_object_overrides({ cube(20), cube(20) }, config,
                                                          { { { "extruder", "1" } }, { { "extruder", "2" } } });
    const auto moves = feature_moves(gcode);
    const auto f1    = after_first_layer(moves, 0);
    const auto f2    = after_first_layer(moves, 1);
    REQUIRE_FALSE(f1.empty());
    REQUIRE_FALSE(f2.empty());
    CHECK_THAT(max_speed(f1), Catch::Matchers::WithinAbs(115., 1e-3));
    CHECK_THAT(max_speed(f2), Catch::Matchers::WithinAbs(200., 1e-3));
}

TEST_CASE("A filament outer-wall acceleration cap lowers the outer-wall acceleration", "[FilamentOuterWallCaps]")
{
    auto accel_config = [](const char *cap) {
        return cube_config({
            { "gcode_flavor",                          "klipper" },
            { "machine_max_acceleration_extruding",    "20000,20000" },
            { "machine_max_acceleration_x",            "20000,20000" },
            { "machine_max_acceleration_y",            "20000,20000" },
            { "default_acceleration",                  "15000" },
            { "outer_wall_acceleration",               "15000" },
            { "inner_wall_acceleration",               "15000" },
            { "filament_outer_wall_max_acceleration",  cap },
        });
    };
    auto accels = [](const std::vector<FeatureMove> &moves) {
        std::vector<double> a;
        for (const FeatureMove &m : moves)
            a.push_back(m.acceleration);
        return a;
    };
    const std::string uncapped = slice({ cube(20) }, accel_config("nil"));
    const auto        before   = accels(after_first_layer(feature_moves(uncapped)));
    REQUIRE_FALSE(before.empty());
    REQUIRE_THAT(*std::max_element(before.begin(), before.end()), Catch::Matchers::WithinAbs(15000., 1e-3)); // the limits let 15000 through

    const std::string capped = slice({ cube(20) }, accel_config("7500"));
    const auto        outer  = accels(after_first_layer(feature_moves(capped)));
    REQUIRE_FALSE(outer.empty());
    CHECK_THAT(*std::max_element(outer.begin(), outer.end()), Catch::Matchers::WithinAbs(7500., 1e-3));
    CHECK_THAT(*std::min_element(outer.begin(), outer.end()), Catch::Matchers::WithinAbs(7500., 1e-3));
    // Only the outer wall is capped.
    const auto inner = accels(after_first_layer(feature_moves(capped, "Inner wall")));
    REQUIRE_FALSE(inner.empty());
    CHECK_THAT(*std::max_element(inner.begin(), inner.end()), Catch::Matchers::WithinAbs(15000., 1e-3));
}
