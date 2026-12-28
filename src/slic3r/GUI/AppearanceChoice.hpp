#pragma once

#include <string>

namespace Slic3r { namespace GUI {

// Preferences > General > "Dark mode" on Linux. The user's choice has its own app_config key. The older
// "dark_color_mode" key stays what every reader takes it for: whether the UI is dark right now.
enum class AppearanceChoice { FollowSystem, Light, Dark };

inline constexpr const char *APPEARANCE_CHOICE_KEY    = "appearance_choice";
inline constexpr const char *APPEARANCE_FOLLOW_SYSTEM = "system";
inline constexpr const char *APPEARANCE_LIGHT         = "light";
inline constexpr const char *APPEARANCE_DARK          = "dark";

// A missing or unknown value means FollowSystem.
AppearanceChoice parse_appearance_choice(const std::string &value);

// Whether the UI is dark, for a choice and the state of the desktop.
bool resolve_dark_mode(AppearanceChoice choice, bool system_is_dark);

// The GTK theme name without its dark variant: "Yaru-blue-dark" -> "Yaru-blue". Other names are returned as they are.
std::string gtk_theme_without_dark_variant(const std::string &theme_name);

// The value of the GTK_THEME environment variable ("name" or "name:variant") for a mode, keeping the user's theme.
std::string gtk_theme_env_for_mode(const std::string &gtk_theme, bool dark);

// A theme that GTK always has, for a theme that does not come in the chosen mode.
std::string gtk_fallback_theme(const std::string &theme_name, bool dark);

// Makes the native GTK widgets follow the choice; FollowSystem gives the desktop its own values back. Existing windows
// change at once, but get no wxEVT_SYS_COLOUR_CHANGED: the caller sends it when its own state is up to date.
// Does nothing on Windows and macOS.
void apply_native_appearance(AppearanceChoice choice);

}} // namespace Slic3r::GUI
