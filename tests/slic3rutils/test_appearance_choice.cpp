// The Linux "Dark mode" choice in Preferences: Follow system, Light or Dark.
#include <catch2/catch_test_macros.hpp>
#include <catch2/generators/catch_generators.hpp>

#include <string>

#include "slic3r/GUI/AppearanceChoice.hpp"

using namespace Slic3r::GUI;

TEST_CASE("A missing or unknown appearance choice follows the system", "[AppearanceChoice]")
{
    const std::string stored = GENERATE(as<std::string>{}, "", "system", "Dark", "1", "0", "auto");
    CAPTURE(stored);
    CHECK(parse_appearance_choice(stored) == AppearanceChoice::FollowSystem);
}

TEST_CASE("The stored light and dark choices are recognised", "[AppearanceChoice]")
{
    CHECK(parse_appearance_choice(APPEARANCE_LIGHT) == AppearanceChoice::Light);
    CHECK(parse_appearance_choice(APPEARANCE_DARK) == AppearanceChoice::Dark);
}

TEST_CASE("Follow system takes the mode of the desktop", "[AppearanceChoice]")
{
    CHECK(resolve_dark_mode(AppearanceChoice::FollowSystem, true));
    CHECK_FALSE(resolve_dark_mode(AppearanceChoice::FollowSystem, false));
}

TEST_CASE("An explicit choice wins over the desktop in both directions", "[AppearanceChoice]")
{
    const bool system_is_dark = GENERATE(false, true);
    CAPTURE(system_is_dark);
    CHECK(resolve_dark_mode(AppearanceChoice::Dark, system_is_dark));
    CHECK_FALSE(resolve_dark_mode(AppearanceChoice::Light, system_is_dark));
}

TEST_CASE("The dark variant is removed from a GTK theme name", "[AppearanceChoice]")
{
    CHECK(gtk_theme_without_dark_variant("Yaru-dark") == "Yaru");
    CHECK(gtk_theme_without_dark_variant("Yaru-blue-dark") == "Yaru-blue");
    CHECK(gtk_theme_without_dark_variant("Mint-Y-Dark-Aqua") == "Mint-Y-Aqua");
}

TEST_CASE("A GTK theme name without a dark variant stays as it is", "[AppearanceChoice]")
{
    const std::string name = GENERATE(as<std::string>{}, "", "Yaru", "Adwaita", "Arc-Darker", "darkness");
    CAPTURE(name);
    CHECK(gtk_theme_without_dark_variant(name) == name);
}

TEST_CASE("GTK_THEME keeps the user's theme and gets the variant of the chosen mode", "[AppearanceChoice]")
{
    const std::string from_user = GENERATE(as<std::string>{}, "Adwaita", "Adwaita:dark", "Adwaita:light", "Adwaita-dark");
    CAPTURE(from_user);
    CHECK(gtk_theme_env_for_mode(from_user, true) == "Adwaita:dark");
    CHECK(gtk_theme_env_for_mode(from_user, false) == "Adwaita");
}

TEST_CASE("A theme without the chosen mode is replaced and high contrast is kept", "[AppearanceChoice]")
{
    CHECK(gtk_fallback_theme("Arc-Darker", false) == "Adwaita");
    CHECK(gtk_fallback_theme("Raleigh", true) == "Adwaita");
    CHECK(gtk_fallback_theme("HighContrast", true) == "HighContrastInverse");
    CHECK(gtk_fallback_theme("HighContrastInverse", false) == "HighContrast");
}
