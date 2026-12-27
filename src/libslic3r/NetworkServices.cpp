#include "NetworkServices.hpp"

#include "AppConfig.hpp"

namespace Slic3r {

const char* network_service_key(NetworkService service)
{
    switch (service) {
    case NetworkService::QfsUpdates: return "check_qfs_updates";
    case NetworkService::PrinterProfiles: return "sync_system_preset";
    case NetworkService::PresetSync: return "sync_user_preset";
    case NetworkService::BambuLab: return "bambu_lab_services";
    }
    return "";
}

bool network_service_setting(const AppConfig& config, NetworkService service)
{
    const char* key = network_service_key(service);
    if (config.get(key).empty()) {
        // Not chosen yet: only Bambu printers use Bambu Lab's services.
        return service != NetworkService::BambuLab || config.has_installed_printer("BBL");
    }
    return config.get_bool(key);
}

bool network_service_allowed(AppConfig& config, NetworkService service)
{
    return !config.get_stealth_mode() && network_service_setting(config, service);
}

} // namespace Slic3r
