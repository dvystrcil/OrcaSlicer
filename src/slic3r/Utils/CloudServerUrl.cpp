#include "CloudServerUrl.hpp"

#include "libslic3r/AppConfig.hpp"

namespace Slic3r {

CloudServerUrlResult normalize_cloud_server_url(const std::string&) { return {}; }

void set_cloud_server_url(AppConfig&, const std::string&) {}

void reset_cloud_server_url(AppConfig&) {}

} // namespace Slic3r
