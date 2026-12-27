#include <catch2/catch_test_macros.hpp>
#include <catch2/generators/catch_generators.hpp>
#include <catch2/matchers/catch_matchers_string.hpp>

#include <chrono>
#include <future>
#include <map>
#include <memory>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include <boost/asio/io_context.hpp>
#include <boost/asio/ip/address.hpp>
#include <boost/asio/ip/tcp.hpp>
#include <boost/beast/core.hpp>
#include <boost/beast/http.hpp>
#include <nlohmann/json.hpp>

#include "libslic3r/AppConfig.hpp"
#include "slic3r/Utils/Http.hpp"
#include "slic3r/Utils/QfsUpdateCheck.hpp"

using namespace Slic3r;
using Catch::Matchers::ContainsSubstring;

namespace http = boost::beast::http;
using tcp      = boost::asio::ip::tcp;

namespace {

nlohmann::json release(const std::string& tag, bool prerelease = false, bool draft = false)
{
    return {{"tag_name", tag}, {"prerelease", prerelease}, {"draft", draft}, {"body", "notes of " + tag},
            {"html_url", "https://elsewhere.example.com/" + tag}};
}

UpdateCheckResult run_check(const std::string& url, const std::string& current, bool stable_only = false)
{
    // Shared: the reply may still arrive after a failed wait.
    auto promise = std::make_shared<std::promise<UpdateCheckResult>>();
    auto future  = promise->get_future();
    check_for_qfs_update(url, current, stable_only, [promise](UpdateCheckResult result) { promise->set_value(std::move(result)); });
    REQUIRE(future.wait_for(std::chrono::seconds(20)) == std::future_status::ready);
    return future.get();
}

// Answers one request on this computer, and keeps it.
struct ReleaseServer
{
    http::status                     status{http::status::ok};
    std::string                      reply;
    http::request<http::string_body> request;

    UpdateCheckResult check(const std::string& current, bool stable_only = false, const std::string& target = "/releases")
    {
        boost::asio::io_context io;
        tcp::acceptor           acceptor(io, {boost::asio::ip::make_address("127.0.0.1"), 0});
        std::thread             server([&] {
            boost::beast::error_code ec;
            tcp::socket              socket(io);
            acceptor.accept(socket, ec);
            boost::beast::flat_buffer buffer;
            http::read(socket, buffer, request, ec);
            http::response<http::string_body> response{status, 11};
            response.body() = reply;
            response.keep_alive(false);
            response.prepare_payload();
            http::write(socket, response, ec);
        });
        const std::string url = "http://127.0.0.1:" + std::to_string(acceptor.local_endpoint().port()) + target;
        auto              result = run_check(url, current, stable_only);
        server.join();
        return result;
    }
};

// A vector: nlohmann reads {release} as a copy of the release, not as a list of one.
UpdateCheckResult check_releases(const std::vector<nlohmann::json>& releases, const std::string& current, bool stable_only = false)
{
    ReleaseServer server;
    server.reply = nlohmann::json(releases).dump();
    return server.check(current, stable_only);
}

std::string message(const UpdateCheckResult& result) { return update_check_message(result).utf8_string(); }

} // namespace

TEST_CASE("The update check asks GitHub for the QFS releases", "[QfsUpdateCheck]")
{
    CHECK(AppConfig().version_check_url() == "https://api.github.com/repos/dvystrcil/OrcaSlicer/releases?per_page=100");
}

TEST_CASE("The update request carries no install ID, computer details or signature", "[QfsUpdateCheck]")
{
    const auto global_headers = Http::get_extra_headers();
    Http::set_extra_headers({{"X-BBL-OS-Type", "windows_arm"}});
    ReleaseServer server;
    server.reply = "[]";
    server.check("2.5.4-3", false, "/releases?per_page=100");
    Http::set_extra_headers(global_headers);

    CHECK(server.request.method() == http::verb::get);
    CHECK(server.request.target() == "/releases?per_page=100");
    CHECK(server.request.body().empty());
    std::map<std::string, std::string> headers;
    for (const auto& field : server.request)
        headers.emplace(std::string(field.name_string()), std::string(field.value()));
    headers.erase("Host");
    CHECK(headers.count("Accept") == 1);
    CHECK_THAT(headers["User-Agent"], ContainsSubstring("OrcaSlicer/"));
    CHECK(headers.size() == 2); // Accept and User-Agent, nothing else
}

TEST_CASE("A newer QFS release is offered, comparing every number", "[QfsUpdateCheck]")
{
    const auto [current, newer] = GENERATE(std::pair<std::string, std::string>{"2.5.4-3", "2.5.4-4"},
                                           std::pair<std::string, std::string>{"2.5.4-9", "2.5.4-10"},
                                           std::pair<std::string, std::string>{"2.5.4-10", "2.5.5-1"},
                                           std::pair<std::string, std::string>{"2.9.0-1", "2.10.0-1"});
    CAPTURE(current, newer);

    const auto update = check_releases({release("qfs-" + newer), release("qfs-" + current)}, current);
    CHECK(update.outcome == UpdateCheckOutcome::UpdateAvailable);
    REQUIRE(update.newest);
    CHECK(update.newest->version.to_string() == newer);
    CHECK(update.newest->notes == "notes of qfs-" + newer);

    CHECK(check_releases({release("qfs-" + current)}, newer).outcome == UpdateCheckOutcome::UpToDate);
    CHECK(check_releases({release("qfs-" + newer)}, newer).outcome == UpdateCheckOutcome::UpToDate);
}

TEST_CASE("The newest release is found wherever it is in the list", "[QfsUpdateCheck]")
{
    const auto update = check_releases({release("qfs-2.5.4-9"), release("qfs-2.5.4-10"), release("qfs-2.5.4-2")}, "2.5.4-3");
    REQUIRE(update.newest);
    CHECK(update.newest->version.to_string() == "2.5.4-10");
}

TEST_CASE("Drafts, stock versions and other tags are never offered", "[QfsUpdateCheck]")
{
    const auto entry = GENERATE(release("qfs-2.5.4-4", false, true), release("v2.5.5"), release("2.5.5"), release("2.5.5-1"),
                                release("nightly-2.5.5-1"), release("qfs-2.5.5"), release("qfs-2.5.5-rc1"), release("qfs-2.5.5-0"),
                                nlohmann::json{{"name", "no tag"}}, nlohmann::json{{"tag_name", nullptr}}, nlohmann::json("text"));
    CAPTURE(entry.dump());
    CHECK(check_releases({entry, release("qfs-2.5.4-3")}, "2.5.4-3").outcome == UpdateCheckOutcome::UpToDate);
    CHECK(check_releases({entry}, "2.5.4-3").outcome == UpdateCheckOutcome::NoRelease);
}

TEST_CASE("A prerelease is offered unless only stable updates are wanted", "[QfsUpdateCheck]")
{
    const std::vector<nlohmann::json> releases{release("qfs-2.5.5-1", true), release("qfs-2.5.4-3")};
    CHECK(check_releases(releases, "2.5.4-3", false).outcome == UpdateCheckOutcome::UpdateAvailable);
    CHECK(check_releases(releases, "2.5.4-3", true).outcome == UpdateCheckOutcome::UpToDate);
}

TEST_CASE("The offered page is the QFS release, whatever address the reply names", "[QfsUpdateCheck]")
{
    const auto update = check_releases({release("qfs-2.5.4-4")}, "2.5.4-3");
    REQUIRE(update.newest);
    CHECK(update.newest->url() == "https://github.com/dvystrcil/OrcaSlicer/releases/tag/qfs-2.5.4-4");
}

TEST_CASE("The startup check runs only for a release build that is allowed to contact GitHub", "[QfsUpdateCheck]")
{
    CHECK(update_check_runs_at_startup(true, "2.5.4-3"));
    CHECK_FALSE(update_check_runs_at_startup(false, "2.5.4-3"));
    CHECK_FALSE(update_check_runs_at_startup(true, "2.5.4 (development build)"));
}

TEST_CASE("A development build that asks is told the newest release, not that it is out of date", "[QfsUpdateCheck]")
{
    const auto result = check_releases({release("qfs-2.5.4-4")}, "2.5.4 (development build)");
    CHECK(result.outcome == UpdateCheckOutcome::DevelopmentBuild);
    CHECK_THAT(message(result), ContainsSubstring("development build"));
    CHECK_THAT(message(result), ContainsSubstring("/releases/tag/qfs-2.5.4-4"));
}

TEST_CASE("Skipping a version covers that release and older ones, by number", "[QfsUpdateCheck]")
{
    CHECK(is_version_skipped("2.5.4-9", "2.5.4-9"));
    CHECK(is_version_skipped("2.5.4-9", "2.5.4-10"));
    CHECK_FALSE(is_version_skipped("2.5.4-10", "2.5.4-9"));
    CHECK_FALSE(is_version_skipped("2.5.4-4", ""));
    CHECK_FALSE(is_version_skipped("2.5.4-4", "2.5.5")); // saved by a check of stock versions
}

TEST_CASE("A GitHub request limit is named, with when to try again", "[QfsUpdateCheck]")
{
    ReleaseServer server;
    server.status = GENERATE(http::status::forbidden, http::status::too_many_requests);
    server.reply  = R"({"message":"API rate limit exceeded for 192.0.2.1.","documentation_url":"https://docs.github.com"})";
    const auto result = server.check("2.5.4-3");
    CHECK(result.outcome == UpdateCheckOutcome::RateLimited);
    CHECK_THAT(message(result), ContainsSubstring("too many requests"));
    CHECK_THAT(message(result), ContainsSubstring("Try again in an hour"));
    CHECK_THAT(message(result), ContainsSubstring("API rate limit exceeded for 192.0.2.1."));
}

TEST_CASE("Another HTTP error is not called a request limit, and keeps its text", "[QfsUpdateCheck]")
{
    ReleaseServer server;
    server.status     = http::status::forbidden;
    server.reply      = R"({"message":"Repository access blocked"})";
    const auto result = server.check("2.5.4-3");
    CHECK(result.outcome == UpdateCheckOutcome::HttpError);
    CHECK_THAT(message(result), ContainsSubstring("HTTP 403"));
    CHECK_THAT(message(result), ContainsSubstring("Repository access blocked"));
    CHECK_THAT(message(result), !ContainsSubstring("too many requests"));
}

TEST_CASE("No answer from GitHub is named, with the reason", "[QfsUpdateCheck]")
{
    unsigned short port = 0;
    {
        // A port that was just free, so nothing listens on it.
        boost::asio::io_context io;
        port = tcp::acceptor(io, {boost::asio::ip::make_address("127.0.0.1"), 0}).local_endpoint().port();
    }
    const auto result = run_check("http://127.0.0.1:" + std::to_string(port) + "/releases", "2.5.4-3");
    CHECK(result.outcome == UpdateCheckOutcome::Unreachable);
    CHECK_THAT(message(result), ContainsSubstring("no answer from GitHub"));
    CHECK_THAT(message(result), ContainsSubstring("Check your internet connection"));
    CHECK_FALSE(result.detail.empty());
    CHECK_THAT(message(result), ContainsSubstring(result.detail));
}

TEST_CASE("A reply that is not a list of releases is reported as that", "[QfsUpdateCheck]")
{
    ReleaseServer server;
    server.reply      = GENERATE("", "<html>Sign in to the network</html>", R"({"tag_name":"qfs-2.5.4-4"})");
    const auto result = server.check("2.5.4-3");
    CHECK(result.outcome == UpdateCheckOutcome::BadReply);
    CHECK_THAT(message(result), ContainsSubstring("not a list of releases"));
}
