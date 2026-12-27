#include <catch2/catch_test_macros.hpp>
#include <catch2/generators/catch_generators.hpp>

#include <boost/filesystem.hpp>

#include <memory>
#include <string>

#include "libslic3r/AppConfig.hpp"
#include "libslic3r/Thread.hpp"
#include "libslic3r/Utils.hpp"
#include "slic3r/Utils/CloudServerUrl.hpp"
#include "slic3r/Utils/NetworkAgent.hpp"
#include "slic3r/Utils/NetworkAgentFactory.hpp"
#include "slic3r/Utils/OrcaCloudServiceAgent.hpp"

using namespace Slic3r;

namespace {

CloudServerUrlResult check(const std::string& input) { return normalize_cloud_server_url(input); }

// A data folder of its own, removed at the end of the test.
struct TempDir
{
    boost::filesystem::path path{boost::filesystem::temp_directory_path() / boost::filesystem::unique_path("cloud-server-%%%%-%%%%")};
    TempDir() { boost::filesystem::create_directories(path); }
    ~TempDir()
    {
        boost::system::error_code ec;
        boost::filesystem::remove_all(path, ec);
    }
};

std::shared_ptr<OrcaCloudServiceAgent> orca_agent(const NetworkAgent& agent)
{
    return std::dynamic_pointer_cast<OrcaCloudServiceAgent>(agent.get_cloud_agent());
}

// Leaves the token file of a signed-in user in `dir`, as an earlier run of the program did.
void store_session(const std::string& dir)
{
    OrcaCloudServiceAgent agent(dir);
    agent.set_config_dir(dir);
    agent.set_use_encrypted_token_file(true);
    REQUIRE(agent.set_user_session("", "user-1", "me", "Me", "", "refresh-token"));
    REQUIRE(boost::filesystem::exists(boost::filesystem::path(dir) / secret_constants::USER_SECRET_FILENAME));
}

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

TEST_CASE("Choosing OrcaCloud clears the three cloud keys", "[CloudServerUrl]")
{
    AppConfig config;
    set_cloud_server_url(config, "https://orca.example.com");
    choose_orca_cloud(config);
    CHECK(config.get(CLOUD_SERVER_API_URL_KEY).empty());
    CHECK(config.get(CLOUD_SERVER_AUTH_URL_KEY).empty());
    CHECK(config.get(CLOUD_SERVER_CLOUD_URL_KEY).empty());
}

TEST_CASE("Reconfiguring the agent follows the saved server and the choice of OrcaCloud", "[CloudServerUrl]")
{
    namespace fs = boost::filesystem;
    const fs::path dir = fs::temp_directory_path() / fs::unique_path("cloud-server-url-%%%%-%%%%");
    fs::create_directories(dir);

    {
        auto agent = std::make_unique<OrcaCloudServiceAgent>(dir.string());
        const CloudServerUrls orca_cloud = OrcaCloudServiceAgent::default_urls();

        AppConfig config;
        set_cloud_server_url(config, "https://orca.example.com");
        agent->configure_urls(&config);
        CHECK(agent->get_cloud_base_url() == "https://orca.example.com");
        CHECK(agent->get_cloud_service_host() == "https://orca.example.com");
        CHECK(agent->get_cloud_login_url("") == "https://orca.example.com/orcaslicer-login");

        choose_orca_cloud(config);
        agent->configure_urls(&config);
        CHECK(agent->get_cloud_base_url() == orca_cloud.cloud);
        CHECK(agent->get_cloud_service_host() == orca_cloud.api);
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

TEST_CASE("The agent reports the URLs it uses", "[CloudServerUrl]")
{
    namespace fs = boost::filesystem;
    const fs::path dir = fs::temp_directory_path() / fs::unique_path("cloud-server-url-%%%%-%%%%");
    fs::create_directories(dir);

    {
        auto agent = std::make_unique<OrcaCloudServiceAgent>(dir.string());
        const CloudServerUrls defaults = OrcaCloudServiceAgent::default_urls();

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

TEST_CASE("With no server chosen the agent has no address to contact", "[CloudServerUrl]")
{
    TempDir   dir;
    AppConfig config;
    auto      network = create_agent_from_config(dir.path.string(), &config);
    auto      agent   = orca_agent(*network);
    REQUIRE(agent);

    CHECK_FALSE(cloud_server_chosen(config));
    CHECK_FALSE(agent->has_server());
    const CloudServerUrls urls = agent->current_urls();
    CHECK(urls.api.empty());
    CHECK(urls.auth.empty());
    CHECK(urls.cloud.empty());
    CHECK(agent->get_cloud_login_url("en").empty());
    CHECK(agent->get_bundle_url("b").empty());
    CHECK(agent->get_plugin_url("p").empty());
    CHECK(agent->build_web_session_start_url("").empty());
}

TEST_CASE("With no server chosen a request fails without reporting a server error", "[CloudServerUrl]")
{
    TempDir               dir;
    OrcaCloudServiceAgent agent(dir.path.string());
    int                   reports = 0;
    agent.set_on_http_error_fn([&](CloudEvent, unsigned, std::string) { ++reports; });
    agent.set_on_server_connected_fn([&](CloudEvent, int, int) { ++reports; });

    CHECK(agent.connect_server() != 0);
    CHECK(agent.refresh_connection() != 0);
    unsigned    http_code = 1;
    std::string body;
    CHECK(agent.get_user_print_info(&http_code, &body) != 0);
    CHECK(http_code == 0);
    std::string token, error;
    CHECK(agent.request_web_session_handoff(token, error, http_code) != 0);
    CHECK(reports == 0);
}

TEST_CASE("With no server chosen a stored session is not used", "[CloudServerUrl]")
{
    TempDir dir;
    store_session(dir.path.string());
    OrcaCloudServiceAgent agent(dir.path.string());
    agent.set_config_dir(dir.path.string());
    agent.set_use_encrypted_token_file(true);
    agent.start();
    CHECK_FALSE(agent.is_user_login());
}

TEST_CASE("The choice of a server survives a restart", "[CloudServerUrl]")
{
    TempDir           dir;
    const bool        orca         = GENERATE(true, false);
    const std::string old_data_dir = data_dir();
    set_data_dir(dir.path.string());
    save_main_thread_id(); // AppConfig::save() refuses to run on another thread
    ScopeGuard restore([&] { set_data_dir(old_data_dir); });
    {
        AppConfig config;
        if (orca)
            choose_orca_cloud(config);
        else
            set_cloud_server_url(config, "https://orca.example.com");
        config.save();
    }
    AppConfig config;
    REQUIRE(config.load().empty());
    CHECK(cloud_server_chosen(config));
    auto network = create_agent_from_config(dir.path.string(), &config);
    CHECK(orca_agent(*network)->get_cloud_base_url() ==
          (orca ? OrcaCloudServiceAgent::default_urls().cloud : std::string("https://orca.example.com")));
}

TEST_CASE("Choosing a server replaces the earlier choice", "[CloudServerUrl]")
{
    AppConfig config;
    choose_orca_cloud(config);
    set_cloud_server_url(config, "https://orca.example.com");
    CHECK(config.get(CLOUD_SERVER_CHOICE_KEY).empty());
    CHECK(cloud_server_chosen(config));
}

TEST_CASE("An update keeps a user signed in to OrcaCloud who has no saved server", "[CloudServerUrl]")
{
    TempDir   dir;
    AppConfig config;
    SECTION("the folder of the signed-in user is in use") { config.set("preset_folder", "user-1"); }
    SECTION("the folder holds a stored session") { store_session(dir.path.string()); }

    auto network = create_agent_from_config(dir.path.string(), &config);
    CHECK(cloud_server_chosen(config));
    CHECK_FALSE(server_change_needs_sign_out(orca_agent(*network)->current_urls(), OrcaCloudServiceAgent::default_urls()));
}

TEST_CASE("An update keeps a user signed in to a self-hosted server", "[CloudServerUrl]")
{
    TempDir dir;
    store_session(dir.path.string());
    AppConfig config;
    config.set_bool(SETTING_USE_ENCRYPTED_TOKEN_FILE, true);
    config.set("preset_folder", "user-1");
    // Nothing listens on port 1, so the token refresh that start() begins fails at once.
    set_cloud_server_url(config, "http://127.0.0.1:1");

    auto network = create_agent_from_config(dir.path.string(), &config);
    auto agent   = orca_agent(*network);
    agent->set_config_dir(dir.path.string());
    agent->start();
    CHECK(agent->is_user_login());
    CHECK(agent->get_user_id() == "user-1");
    CHECK(agent->get_cloud_base_url() == "http://127.0.0.1:1");
    CHECK(config.get(CLOUD_SERVER_CHOICE_KEY).empty());
}
