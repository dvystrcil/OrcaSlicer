// Loader for a theme-guide theme.json that overrides the dark-mode colour table (gDarkColors).
#include <catch2/catch_test_macros.hpp>

#include <boost/filesystem/path.hpp>
#include <boost/nowide/fstream.hpp>

#include <map>
#include <string>

#include "test_utils.hpp"
#include "slic3r/GUI/Widgets/StateColor.hpp"
#include "slic3r/GUI/Widgets/ThemeJson.hpp"

using namespace Slic3r::GUI;

namespace {

// Snapshot the dark map and restore it at scope exit, so tests that apply overrides
// do not leak into each other or into other suites in the same binary.
struct DarkMapGuard
{
    std::map<std::string, std::string> saved;
    DarkMapGuard()
    {
        for (auto const &p : StateColor::GetDarkMap())
            saved[p.first.GetAsString(wxC2S_HTML_SYNTAX).ToStdString()] = p.second.GetAsString(wxC2S_HTML_SYNTAX).ToStdString();
    }
    ~DarkMapGuard() { StateColor::ApplyDarkColorOverrides(saved); }
};

// The table's ordering (operator< on wxColour) is private to StateColor.cpp, so look keys up by equality here.
std::string dark_of(const char *light)
{
    for (auto const &p : StateColor::GetDarkMap())
        if (p.first == wxColour(light))
            return p.second.GetAsString(wxC2S_HTML_SYNTAX).ToStdString();
    return "missing";
}

} // namespace

TEST_CASE("theme.json parser accepts well-formed dark_colors", "[ThemeJson]")
{
    const ThemeJsonParseResult r = parse_theme_json(
        R"({"theme_guide": {"source": "Test", "version": 1},
            "dark_colors": {"#009688": "#112233", "#26a69a": "#aaBBcc"}})");
    CHECK(r.valid);
    CHECK(r.warnings.empty());
    REQUIRE(r.dark_colors.size() == 2);
    CHECK(r.dark_colors.at("#009688") == "#112233");
    // Keys and values are normalised to upper case.
    CHECK(r.dark_colors.at("#26A69A") == "#AABBCC");
}

TEST_CASE("theme.json parser skips malformed hex with a warning", "[ThemeJson]")
{
    const ThemeJsonParseResult r = parse_theme_json(
        R"({"dark_colors": {"#009688": "#12345", "nothex": "#112233", "#FF6F00": "#GG0000", "#D01B1B": 42, "#FFFFFF": "#101010"}})");
    CHECK(r.valid);
    REQUIRE(r.dark_colors.size() == 1);
    CHECK(r.dark_colors.at("#FFFFFF") == "#101010");
    CHECK(r.warnings.size() == 4);
}

TEST_CASE("theme.json parser rejects malformed JSON without overrides", "[ThemeJson]")
{
    for (const char *text : {"{not json", "[1, 2]", R"({"dark_colors": [1]})", R"({"theme_guide": {}})"}) {
        const ThemeJsonParseResult r = parse_theme_json(text);
        INFO(text);
        CHECK_FALSE(r.valid);
        CHECK(r.dark_colors.empty());
        CHECK_FALSE(r.warnings.empty());
    }
}

TEST_CASE("Dark colour overrides replace known keys and skip unknown ones", "[ThemeJson]")
{
    DarkMapGuard guard;
    const size_t size_before = StateColor::GetDarkMap().size();

    const auto warnings = StateColor::ApplyDarkColorOverrides({{"#009688", "#112233"}, {"#123456", "#654321"}});
    CHECK(warnings.size() == 1);
    CHECK(StateColor::GetDarkMap().size() == size_before);
    CHECK(dark_of("#009688") == "#112233");
    CHECK(dark_of("#123456") == "missing");
}

TEST_CASE("Reverse (light-mode) lookup follows dark colour overrides", "[ThemeJson]")
{
    DarkMapGuard guard;
    CHECK(StateColor::lightModeColorFor(wxColour("#00675B")) == wxColour("#009688"));
    StateColor::ApplyDarkColorOverrides({{"#009688", "#112233"}});
    CHECK(StateColor::lightModeColorFor(wxColour("#112233")) == wxColour("#009688"));
    CHECK(StateColor::lightModeColorFor(wxColour("#00675B")) == wxColour("#00675B"));
}

TEST_CASE("theme.json file loader: missing file changes nothing, a file applies", "[ThemeJson]")
{
    DarkMapGuard guard;
    const ScopedTemporaryDir dir("theme_json");
    const boost::filesystem::path file = dir.path() / "theme.json";

    const std::string before = dark_of("#009688");
    CHECK_FALSE(load_theme_json_file(file.string()));
    CHECK(dark_of("#009688") == before);

    {
        boost::nowide::ofstream out(file.string());
        out << "{broken";
    }
    CHECK_FALSE(load_theme_json_file(file.string()));
    CHECK(dark_of("#009688") == before);

    {
        boost::nowide::ofstream out(file.string());
        out << R"({"theme_guide": {"source": "Test", "version": 1}, "dark_colors": {"#009688": "#0A0B0C", "#bogus": "#000000"}})";
    }
    CHECK(load_theme_json_file(file.string()));
    CHECK(dark_of("#009688") == "#0A0B0C");
}
