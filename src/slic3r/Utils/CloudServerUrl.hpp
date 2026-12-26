#pragma once

#include <string>

namespace Slic3r {

class AppConfig;

// App-config keys that point OrcaCloudServiceAgent at a cloud server. A self-hosted
// orca-config-cloud serves the API, auth and web pages from one base URL, so the Login
// dialog writes the same value to all three. If only some are set, the others mean OrcaCloud.
inline constexpr const char* CLOUD_SERVER_API_URL_KEY   = "orca_api_url";
inline constexpr const char* CLOUD_SERVER_AUTH_URL_KEY  = "orca_auth_url";
inline constexpr const char* CLOUD_SERVER_CLOUD_URL_KEY = "orca_cloud_url";

// Set to CLOUD_SERVER_CHOICE_ORCA_CLOUD when the user chose OrcaCloud. With this key and the three
// above empty, no server is chosen and the agent contacts none.
inline constexpr const char* CLOUD_SERVER_CHOICE_KEY        = "cloud_server";
inline constexpr const char* CLOUD_SERVER_CHOICE_ORCA_CLOUD = "orcacloud";

enum class CloudServerUrlError {
    None,
    Empty,
    BadScheme,    // not http:// or https://
    InsecureHttp, // http:// to a host other than localhost / 127.0.0.1
    NoHost,
    NotABaseUrl,  // query, fragment, user info or whitespace
};

struct CloudServerUrlResult
{
    CloudServerUrlError error{CloudServerUrlError::None};
    std::string         url; // normalised URL; empty unless ok()

    bool ok() const { return error == CloudServerUrlError::None; }
};

// Checks a server URL typed by the user and normalises it to the form the agent joins
// paths onto: trimmed, lower-case scheme and host, no trailing slash. https:// is required,
// except plain http:// to this computer (localhost or 127.0.0.1) for a local test server.
CloudServerUrlResult normalize_cloud_server_url(const std::string& input);

// The three base URLs the Orca cloud agent talks to.
struct CloudServerUrls
{
    std::string api;
    std::string auth;
    std::string cloud;

    static CloudServerUrls all(const std::string& url) { return {url, url, url}; }
};

// True when moving from `current` to `next` changes any of the three servers, compared after
// normalisation (so "https://a/" and "https://a" are the same). The session's tokens belong to
// the current servers, so such a change must sign out first.
bool server_change_needs_sign_out(const CloudServerUrls& current, const CloudServerUrls& next);

// True when the user chose a server: their own, or OrcaCloud.
bool cloud_server_chosen(const AppConfig& config);

// Writes a URL from normalize_cloud_server_url() to the three cloud URL keys.
// Leaves every other key alone, stealth_mode and sync_user_preset included.
void set_cloud_server_url(AppConfig& config, const std::string& normalized_url);

// Saves OrcaCloud as the chosen server and clears the three cloud URL keys.
void choose_orca_cloud(AppConfig& config);

// Older versions used OrcaCloud without saving a choice. Saves that choice when `data_dir` belongs to
// a signed-in user, so an update does not sign them out. Looks only at this data folder: a session in
// the system keychain can belong to another folder, and to another server.
void keep_orca_cloud_of_signed_in_user(AppConfig& config, const std::string& data_dir);

} // namespace Slic3r
