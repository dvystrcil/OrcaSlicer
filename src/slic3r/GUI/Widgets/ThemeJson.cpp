#include "ThemeJson.hpp"
#include "StateColor.hpp"

#include <boost/filesystem/operations.hpp>
#include <boost/filesystem/path.hpp>
#include <boost/log/trivial.hpp>
#include <boost/nowide/fstream.hpp>
#include <boost/system/error_code.hpp>
#include <nlohmann/json.hpp>

#include <cctype>
#include <sstream>

namespace Slic3r { namespace GUI {

namespace {

// "#RRGGBB" (any case) -> "#RRGGBB" upper case; empty string when malformed.
std::string normalize_hex(const std::string &s)
{
    if (s.size() != 7 || s[0] != '#')
        return {};
    std::string out = s;
    for (size_t i = 1; i < out.size(); ++i) {
        const unsigned char c = static_cast<unsigned char>(out[i]);
        if (!std::isxdigit(c))
            return {};
        out[i] = static_cast<char>(std::toupper(c));
    }
    return out;
}

} // namespace

ThemeJsonParseResult parse_theme_json(const std::string &text)
{
    ThemeJsonParseResult result;
    const nlohmann::json root = nlohmann::json::parse(text, nullptr, /*allow_exceptions=*/false);
    if (root.is_discarded() || !root.is_object()) {
        result.warnings.emplace_back("theme.json is not a JSON object");
        return result;
    }
    const auto it = root.find("dark_colors");
    if (it == root.end() || !it->is_object()) {
        result.warnings.emplace_back("theme.json has no \"dark_colors\" object");
        return result;
    }
    result.valid = true;
    for (const auto &item : it->items()) {
        const std::string key   = normalize_hex(item.key());
        const std::string value = item.value().is_string() ? normalize_hex(item.value().get<std::string>()) : std::string();
        if (key.empty() || value.empty()) {
            result.warnings.emplace_back("theme.json: skipped \"" + item.key() + "\": " + item.value().dump() +
                                         " (expected \"#RRGGBB\": \"#RRGGBB\")");
            continue;
        }
        result.dark_colors[key] = value;
    }
    return result;
}

bool load_theme_json_file(const std::string &path)
{
    boost::system::error_code ec;
    if (!boost::filesystem::is_regular_file(boost::filesystem::path(path), ec))
        return false;

    boost::nowide::ifstream in(path);
    if (!in) {
        BOOST_LOG_TRIVIAL(warning) << "theme.json: cannot read " << path;
        return false;
    }
    std::stringstream buffer;
    buffer << in.rdbuf();

    const ThemeJsonParseResult parsed = parse_theme_json(buffer.str());
    if (!parsed.valid) {
        for (const std::string &w : parsed.warnings)
            BOOST_LOG_TRIVIAL(warning) << w << ", ignoring " << path;
        return false;
    }
    const std::vector<std::string> unknown = StateColor::ApplyDarkColorOverrides(parsed.dark_colors);
    for (const std::string &w : parsed.warnings)
        BOOST_LOG_TRIVIAL(warning) << w;
    for (const std::string &w : unknown)
        BOOST_LOG_TRIVIAL(warning) << w;
    BOOST_LOG_TRIVIAL(info) << "theme.json: applied " << parsed.dark_colors.size() - unknown.size() << " dark colours from " << path;
    return true;
}

}} // namespace Slic3r::GUI
