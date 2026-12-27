#pragma once

namespace Slic3r {

class AppConfig;

// The services QFS contacts by itself. Each has its own option in Preferences.
enum class NetworkService
{
    QfsUpdates,      // api.github.com: the list of QFS releases
    PrinterProfiles, // check-version.orcaslicer.com: printer profile updates
    PresetSync,      // the cloud server the user chose
    BambuLab,        // Bambu Lab: printer configuration and plugin updates, HMS error texts
};

// The settings key of a service's option.
const char* network_service_key(NetworkService service);

// The option as Preferences shows it, whatever stealth mode says.
bool network_service_setting(const AppConfig& config, NetworkService service);

// Whether QFS may contact this service without being asked: its option is on, and stealth mode is off.
// Does not apply to what the user asks for, such as Help > Check for Updates.
bool network_service_allowed(AppConfig& config, NetworkService service);

} // namespace Slic3r
