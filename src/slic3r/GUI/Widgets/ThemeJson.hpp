#pragma once

#include <map>
#include <string>
#include <vector>

namespace Slic3r { namespace GUI {

// A theme.json written by theme-guide overrides the dark-mode colour table (gDarkColors in StateColor.cpp):
//   {"theme_guide": {"source": "<theme name>", "version": 1},
//    "dark_colors": {"#009688": "#RRGGBB", ...}}
// Keys are the light-mode colours of the table, values replace their dark-mode colour.
struct ThemeJsonParseResult
{
    bool                               valid = false; // the text is a JSON object with a "dark_colors" object
    std::map<std::string, std::string> dark_colors;   // "#RRGGBB" -> "#RRGGBB", upper case
    std::vector<std::string>           warnings;      // one per skipped entry, or the reason the text is invalid
};

// Pure parser: checks the JSON shape and the hex format. It does not check the keys against the table.
ThemeJsonParseResult parse_theme_json(const std::string &text);

// Reads the file and applies its dark_colors to StateColor's table, logging a warning for every skipped entry.
// A missing or malformed file changes nothing. Returns true if the file was read and applied.
bool load_theme_json_file(const std::string &path);

}} // namespace Slic3r::GUI
