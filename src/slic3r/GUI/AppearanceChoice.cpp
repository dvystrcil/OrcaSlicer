#include "AppearanceChoice.hpp"

#include <string>

#include <wx/platform.h>

#ifdef __WXGTK3__
#include <cstdlib>

#include <boost/log/trivial.hpp>
#include <gtk/gtk.h>
#include <wx/app.h>
#include <wx/event.h>
#include <wx/eventfilter.h>
#include <wx/settings.h>
#endif

namespace Slic3r { namespace GUI {

AppearanceChoice parse_appearance_choice(const std::string &value)
{
    if (value == APPEARANCE_LIGHT)
        return AppearanceChoice::Light;
    if (value == APPEARANCE_DARK)
        return AppearanceChoice::Dark;
    return AppearanceChoice::FollowSystem;
}

bool resolve_dark_mode(AppearanceChoice choice, bool system_is_dark)
{
    return choice == AppearanceChoice::FollowSystem ? system_is_dark : choice == AppearanceChoice::Dark;
}

std::string gtk_theme_without_dark_variant(const std::string &theme_name)
{
    for (const std::string suffix : {"-dark", "-Dark"}) {
        const size_t pos = theme_name.find(suffix);
        if (pos == std::string::npos)
            continue;
        // A longer word such as "Arc-Darker" is the name of another theme.
        const size_t end = pos + suffix.size();
        if (end == theme_name.size() || theme_name[end] == '-')
            return theme_name.substr(0, pos) + theme_name.substr(end);
    }
    return theme_name;
}

std::string gtk_theme_env_for_mode(const std::string &gtk_theme, bool dark)
{
    const std::string name = gtk_theme_without_dark_variant(gtk_theme.substr(0, gtk_theme.rfind(':')));
    return dark ? name + ":dark" : name;
}

std::string gtk_fallback_theme(const std::string &theme_name, bool dark)
{
    if (theme_name.rfind("HighContrast", 0) == 0)
        return dark ? "HighContrastInverse" : "HighContrast";
    return "Adwaita";
}

#ifdef __WXGTK3__

namespace {

// One switch changes several GTK settings, and wx sends wxEVT_SYS_COLOUR_CHANGED to every window for each of them.
class SysColourEventBlocker : public wxEventFilter
{
public:
    SysColourEventBlocker() { wxEvtHandler::AddFilter(this); }
    ~SysColourEventBlocker() override { wxEvtHandler::RemoveFilter(this); }
    int FilterEvent(wxEvent &event) override
    {
        return event.GetEventType() == wxEVT_SYS_COLOUR_CHANGED ? Event_Processed : Event_Skip;
    }
};

std::string get_theme_name(GtkSettings *settings)
{
    gchar *name = nullptr;
    g_object_get(settings, "gtk-theme-name", &name, nullptr);
    const std::string result = name ? name : "";
    g_free(name);
    return result;
}

bool prefers_dark(GtkSettings *settings)
{
    gboolean dark = FALSE;
    g_object_get(settings, "gtk-application-prefer-dark-theme", &dark, nullptr);
    return dark;
}

} // namespace

void apply_native_appearance(AppearanceChoice choice)
{
    static bool s_overridden = false;
    // GTK takes the theme from this variable, when it is set, and ignores its settings.
    static const std::string s_user_gtk_theme = [] {
        const char *value = std::getenv("GTK_THEME");
        return std::string(value ? value : "");
    }();

    GtkSettings *settings = gtk_settings_get_default();
    const bool   follow   = choice == AppearanceChoice::FollowSystem;
    if (settings == nullptr || (follow && !s_overridden))
        return;
    s_overridden = !follow;

    SysColourEventBlocker blocker;
    const bool            dark = choice == AppearanceChoice::Dark;

    // wx copies the light or dark preference of the desktop to GTK. Tell it about the choice, or the next change on the
    // desktop undoes it. It fails without a desktop portal and with GTK_THEME, so the GTK settings are set here as well.
    const bool wx_follows = wxTheApp->SetAppearance(follow ? wxApp::Appearance::System :
                                                    dark   ? wxApp::Appearance::Dark :
                                                             wxApp::Appearance::Light) == wxApp::AppearanceResult::Ok;

    if (follow) {
        if (!s_user_gtk_theme.empty())
            g_setenv("GTK_THEME", s_user_gtk_theme.c_str(), TRUE);
        if (!wx_follows || !prefers_dark(settings))
            gtk_settings_reset_property(settings, "gtk-application-prefer-dark-theme");
        gtk_settings_reset_property(settings, "gtk-theme-name");
        return;
    }

    // Start from the theme of the desktop, not from the one that an earlier choice left behind.
    gtk_settings_reset_property(settings, "gtk-theme-name");
    const std::string desktop_theme = get_theme_name(settings);

    const auto set_theme = [&](const std::string &name, const std::string &gtk_theme) {
        if (!s_user_gtk_theme.empty())
            g_setenv("GTK_THEME", gtk_theme.c_str(), TRUE);
        g_object_set(settings, "gtk-application-prefer-dark-theme", gboolean(dark), "gtk-theme-name", name.c_str(), nullptr);
    };
    const auto is_applied = [dark] { return wxSystemSettings::GetAppearance().IsDark() == dark; };

    set_theme(gtk_theme_without_dark_variant(desktop_theme), gtk_theme_env_for_mode(s_user_gtk_theme, dark));
    if (is_applied())
        return;

    const std::string fallback = gtk_fallback_theme(s_user_gtk_theme.empty() ? desktop_theme : s_user_gtk_theme, dark);
    BOOST_LOG_TRIVIAL(info) << __FUNCTION__ << ": the desktop's GTK theme has no " << (dark ? "dark" : "light")
                            << " variant, using " << fallback;
    set_theme(fallback, gtk_theme_env_for_mode(fallback, dark));
    if (!is_applied())
        BOOST_LOG_TRIVIAL(warning) << __FUNCTION__ << ": native GTK widgets did not change to " << (dark ? "dark" : "light");
}

#else

void apply_native_appearance(AppearanceChoice) {}

#endif // __WXGTK3__

}} // namespace Slic3r::GUI
