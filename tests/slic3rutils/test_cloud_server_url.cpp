#include <catch2/catch_test_macros.hpp>

#include <boost/filesystem.hpp>

#include <memory>
#include <string>

#include "libslic3r/AppConfig.hpp"
#include "slic3r/Utils/CloudServerUrl.hpp"
#include "slic3r/Utils/OrcaCloudServiceAgent.hpp"

using namespace Slic3r;

namespace {

CloudServerUrlResult check(const std::string& input) { return normalize_cloud_server_url(input); }

} // namespace

TEST_CASE("An https server URL is accepted as given", "[CloudServerUrl]")
{
    auto r = check("https://orca.example.com");
    CHECK(r.error == CloudServerUrlError::None);
    CHECK(r.ok());
    CHECK(r.url == "https://orca.example.com");
}

TEST_CASE("Trailing slashes and surrounding spaces are removed", "[CloudServerUrl]")
{
    CHECK(check("https://orca.example.com/").url == "https://orca.example.com");
    CHECK(check("https://orca.example.com///").url == "https://orca.example.com");
    CHECK(check("  https://orca.example.com:8443/  ").url == "https://orca.example.com:8443");
    CHECK(check("https://orca.example.com/cloud/").url == "https://orca.example.com/cloud");
}

TEST_CASE("The scheme is matched without regard to case", "[CloudServerUrl]")
{
    auto r = check("HTTPS://orca.example.com");
    CHECK(r.ok());
    CHECK(r.url == "https://orca.example.com");
}

TEST_CASE("Plain http is accepted only for this computer", "[CloudServerUrl]")
{
    CHECK(check("http://localhost:3000").ok());
    CHECK(check("http://localhost:3000/").url == "http://localhost:3000");
    CHECK(check("http://127.0.0.1").ok());
    CHECK(check("http://127.0.0.1:8080").url == "http://127.0.0.1:8080");
    CHECK(check("http://LOCALHOST").url == "http://localhost");

    CHECK(check("http://orca.example.com").error == CloudServerUrlError::InsecureHttp);
    CHECK(check("http://localhost.example.com").error == CloudServerUrlError::InsecureHttp);
    CHECK(check("http://127.0.0.1.example.com").error == CloudServerUrlError::InsecureHttp);
    CHECK(check("http://192.0.2.10:3000").error == CloudServerUrlError::InsecureHttp);
}

TEST_CASE("Other schemes and bare hosts are refused", "[CloudServerUrl]")
{
    CHECK(check("orca.example.com").error == CloudServerUrlError::BadScheme);
    CHECK(check("ftp://orca.example.com").error == CloudServerUrlError::BadScheme);
    CHECK(check("javascript:alert(1)").error == CloudServerUrlError::BadScheme);
    CHECK(check("file:///etc/passwd").error == CloudServerUrlError::BadScheme);
}

TEST_CASE("Empty input and a missing host are refused", "[CloudServerUrl]")
{
    CHECK(check("").error == CloudServerUrlError::Empty);
    CHECK(check("   ").error == CloudServerUrlError::Empty);
    CHECK(check("https://").error == CloudServerUrlError::NoHost);
    CHECK(check("https:///").error == CloudServerUrlError::NoHost);
    CHECK(check("https://:8443").error == CloudServerUrlError::NoHost);
}

TEST_CASE("A URL that cannot be a base URL is refused", "[CloudServerUrl]")
{
    CHECK(check("https://orca.example.com/?x=1").error == CloudServerUrlError::NotABaseUrl);
    CHECK(check("https://orca.example.com#top").error == CloudServerUrlError::NotABaseUrl);
    CHECK(check("https://user:pw@orca.example.com").error == CloudServerUrlError::NotABaseUrl);
    CHECK(check("https://orca example.com").error == CloudServerUrlError::NotABaseUrl);
    // A user part must not smuggle in a remote host behind an allowed one.
    CHECK(check("http://localhost@orca.example.com").error == CloudServerUrlError::NotABaseUrl);
}

TEST_CASE("A refused URL carries no normalised value", "[CloudServerUrl]")
{
    auto r = check("http://orca.example.com");
    CHECK_FALSE(r.ok());
    CHECK(r.url.empty());
}

TEST_CASE("Applying a server URL writes all three cloud keys", "[CloudServerUrl]")
{
    AppConfig config;
    set_cloud_server_url(config, "https://orca.example.com");
    CHECK(config.get(CLOUD_SERVER_API_URL_KEY) == "https://orca.example.com");
    CHECK(config.get(CLOUD_SERVER_AUTH_URL_KEY) == "https://orca.example.com");
    CHECK(config.get(CLOUD_SERVER_CLOUD_URL_KEY) == "https://orca.example.com");
}

TEST_CASE("Applying a server URL leaves stealth mode and preset sync alone", "[CloudServerUrl]")
{
    AppConfig config;
    config.set_bool("stealth_mode", true);
    config.set_bool("sync_user_preset", false);
    set_cloud_server_url(config, "https://orca.example.com");
    CHECK(config.get_bool("stealth_mode"));
    CHECK_FALSE(config.get_bool("sync_user_preset"));
}

TEST_CASE("Resetting the server clears the three cloud keys", "[CloudServerUrl]")
{
    AppConfig config;
    set_cloud_server_url(config, "https://orca.example.com");
    reset_cloud_server_url(config);
    CHECK(config.get(CLOUD_SERVER_API_URL_KEY).empty());
    CHECK(config.get(CLOUD_SERVER_AUTH_URL_KEY).empty());
    CHECK(config.get(CLOUD_SERVER_CLOUD_URL_KEY).empty());
}

TEST_CASE("Reconfiguring the agent follows the saved server and returns to the defaults", "[CloudServerUrl]")
{
    namespace fs = boost::filesystem;
    const fs::path dir = fs::temp_directory_path() / fs::unique_path("cloud-server-url-%%%%-%%%%");
    fs::create_directories(dir);

    {
        auto agent = std::make_unique<OrcaCloudServiceAgent>(dir.string());
        const std::string default_cloud = agent->get_cloud_base_url();
        const std::string default_api   = agent->get_cloud_service_host();

        AppConfig config;
        set_cloud_server_url(config, "https://orca.example.com");
        agent->configure_urls(&config);
        CHECK(agent->get_cloud_base_url() == "https://orca.example.com");
        CHECK(agent->get_cloud_service_host() == "https://orca.example.com");
        CHECK(agent->get_cloud_login_url("") == "https://orca.example.com/orcaslicer-login");

        reset_cloud_server_url(config);
        agent->configure_urls(&config);
        CHECK(agent->get_cloud_base_url() == default_cloud);
        CHECK(agent->get_cloud_service_host() == default_api);
    }

    boost::system::error_code ec;
    fs::remove_all(dir, ec);
}

TEST_CASE("Changing to the same server, written differently, needs no sign-out", "[CloudServerUrl]")
{
    const CloudServerUrls current{"https://orca.example.com", "https://orca.example.com", "https://orca.example.com"};
    CHECK_FALSE(server_change_needs_sign_out(current, current));
    CHECK_FALSE(server_change_needs_sign_out(current, CloudServerUrls::all("https://orca.example.com/")));
    CHECK_FALSE(server_change_needs_sign_out(current, CloudServerUrls::all("HTTPS://Orca.Example.com")));
}

TEST_CASE("Changing to another server needs a sign-out", "[CloudServerUrl]")
{
    const CloudServerUrls current = CloudServerUrls::all("https://orca.example.com");
    CHECK(server_change_needs_sign_out(current, CloudServerUrls::all("https://other.example.com")));
    CHECK(server_change_needs_sign_out(current, CloudServerUrls::all("https://orca.example.com:8443")));
    CHECK(server_change_needs_sign_out(current, CloudServerUrls::all("http://localhost:3000")));
}

TEST_CASE("A change to any one of the three URLs needs a sign-out", "[CloudServerUrl]")
{
    const CloudServerUrls current = CloudServerUrls::all("https://orca.example.com");
    CloudServerUrls       next    = current;
    next.auth                     = "https://auth.example.com";
    CHECK(server_change_needs_sign_out(current, next));
    next       = current;
    next.api   = "https://api.example.com";
    CHECK(server_change_needs_sign_out(current, next));
    next       = current;
    next.cloud = "https://cloud.example.com";
    CHECK(server_change_needs_sign_out(current, next));
}

TEST_CASE("The agent reports its URLs and its compiled defaults", "[CloudServerUrl]")
{
    namespace fs = boost::filesystem;
    const fs::path dir = fs::temp_directory_path() / fs::unique_path("cloud-server-url-%%%%-%%%%");
    fs::create_directories(dir);

    {
        auto agent = std::make_unique<OrcaCloudServiceAgent>(dir.string());
        const CloudServerUrls defaults = OrcaCloudServiceAgent::default_urls();
        CHECK_FALSE(server_change_needs_sign_out(agent->current_urls(), defaults));
        CHECK(defaults.cloud == agent->get_cloud_base_url());

        AppConfig config;
        set_cloud_server_url(config, "https://orca.example.com");
        agent->configure_urls(&config);
        const CloudServerUrls now = agent->current_urls();
        CHECK(now.api == "https://orca.example.com");
        CHECK(now.auth == "https://orca.example.com");
        CHECK(now.cloud == "https://orca.example.com");
        CHECK(server_change_needs_sign_out(now, defaults));
    }

    boost::system::error_code ec;
    fs::remove_all(dir, ec);
}
