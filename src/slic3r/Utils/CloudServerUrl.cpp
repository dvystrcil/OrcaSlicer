#include "CloudServerUrl.hpp"

#include "OrcaCloudServiceAgent.hpp"

#include "libslic3r/AppConfig.hpp"

#include <boost/algorithm/string/case_conv.hpp>
#include <boost/algorithm/string/predicate.hpp>
#include <boost/algorithm/string/trim.hpp>
#include <boost/filesystem/operations.hpp>
#include <boost/filesystem/path.hpp>
#include <boost/log/trivial.hpp>
#include <boost/system/error_code.hpp>

#include <cctype>

namespace Slic3r {

namespace {

CloudServerUrlResult refuse(CloudServerUrlError error) { return {error, {}}; }

} // namespace

CloudServerUrlResult normalize_cloud_server_url(const std::string& input)
{
    const std::string url = boost::algorithm::trim_copy(input);
    if (url.empty())
        return refuse(CloudServerUrlError::Empty);

    bool        secure = false;
    std::string rest;
    if (boost::algorithm::istarts_with(url, "https://")) {
        secure = true;
        rest   = url.substr(8);
    } else if (boost::algorithm::istarts_with(url, "http://")) {
        rest = url.substr(7);
    } else {
        return refuse(CloudServerUrlError::BadScheme);
    }

    // The agent appends paths such as /orcaslicer-login, so anything that would end up
    // between the base and that path, or put credentials in it, can't be a base URL.
    for (const char c : rest)
        if (c == '?' || c == '#' || c == '@' || std::isspace(static_cast<unsigned char>(c)))
            return refuse(CloudServerUrlError::NotABaseUrl);

    while (!rest.empty() && rest.back() == '/')
        rest.pop_back();

    const size_t authority_end = rest.find('/');
    std::string  authority     = rest.substr(0, authority_end);
    const std::string path     = authority_end == std::string::npos ? std::string() : rest.substr(authority_end);
    const std::string host     = authority.substr(0, authority.find(':'));
    if (host.empty())
        return refuse(CloudServerUrlError::NoHost);

    boost::algorithm::to_lower(authority);
    const std::string lower_host = boost::algorithm::to_lower_copy(host);
    if (!secure && lower_host != "localhost" && lower_host != "127.0.0.1")
        return refuse(CloudServerUrlError::InsecureHttp);

    return {CloudServerUrlError::None, (secure ? "https://" : "http://") + authority + path};
}

namespace {

// The form two URLs are compared in. One the check refuses (a hand-edited config value) is
// compared as typed, without surrounding spaces or trailing slashes.
std::string comparable(const std::string& url)
{
    CloudServerUrlResult r = normalize_cloud_server_url(url);
    if (r.ok())
        return r.url;
    std::string s = boost::algorithm::trim_copy(url);
    while (!s.empty() && s.back() == '/')
        s.pop_back();
    return s;
}

} // namespace

bool server_change_needs_sign_out(const CloudServerUrls& current, const CloudServerUrls& next)
{
    return comparable(current.api) != comparable(next.api) || comparable(current.auth) != comparable(next.auth) ||
           comparable(current.cloud) != comparable(next.cloud);
}

bool cloud_server_chosen(const AppConfig& config)
{
    return config.get(CLOUD_SERVER_CHOICE_KEY) == CLOUD_SERVER_CHOICE_ORCA_CLOUD || !config.get(CLOUD_SERVER_API_URL_KEY).empty() ||
           !config.get(CLOUD_SERVER_AUTH_URL_KEY).empty() || !config.get(CLOUD_SERVER_CLOUD_URL_KEY).empty();
}

void set_cloud_server_url(AppConfig& config, const std::string& normalized_url)
{
    config.erase("app", CLOUD_SERVER_CHOICE_KEY);
    config.set(CLOUD_SERVER_API_URL_KEY, normalized_url);
    config.set(CLOUD_SERVER_AUTH_URL_KEY, normalized_url);
    config.set(CLOUD_SERVER_CLOUD_URL_KEY, normalized_url);
}

void choose_orca_cloud(AppConfig& config)
{
    config.set(CLOUD_SERVER_CHOICE_KEY, CLOUD_SERVER_CHOICE_ORCA_CLOUD);
    config.erase("app", CLOUD_SERVER_API_URL_KEY);
    config.erase("app", CLOUD_SERVER_AUTH_URL_KEY);
    config.erase("app", CLOUD_SERVER_CLOUD_URL_KEY);
}

void keep_orca_cloud_of_signed_in_user(AppConfig& config, const std::string& data_dir)
{
    if (cloud_server_chosen(config))
        return;
    // preset_folder is the signed-in user's ID, and empty after a sign-out.
    boost::system::error_code ec;
    const bool signed_in = !config.get("preset_folder").empty() ||
                           boost::filesystem::exists(boost::filesystem::path(data_dir) / secret_constants::USER_SECRET_FILENAME, ec);
    if (!signed_in)
        return;
    BOOST_LOG_TRIVIAL(info) << "cloud server: keeping OrcaCloud for the signed-in user";
    choose_orca_cloud(config);
}

} // namespace Slic3r
