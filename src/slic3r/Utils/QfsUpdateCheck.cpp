#include "QfsUpdateCheck.hpp"

#include <cstddef>
#include <exception>
#include <functional>
#include <optional>
#include <regex>
#include <string>
#include <utility>

#include <boost/algorithm/string/predicate.hpp>
#include <boost/algorithm/string/trim.hpp>
#include <boost/log/trivial.hpp>
#include <nlohmann/json.hpp>
#include <wx/string.h>

#include "Http.hpp"
#include "slic3r/GUI/I18N.hpp"
#include "slic3r/GUI/format.hpp"

namespace Slic3r {
namespace {

constexpr const char* RELEASES_PAGE = "https://github.com/dvystrcil/OrcaSlicer/releases";
constexpr const char* TAG_PREFIX    = "qfs-";

std::string string_field(const nlohmann::json& object, const char* key)
{
    const auto it = object.find(key);
    return it != object.end() && it->is_string() ? it->get<std::string>() : std::string();
}

bool flag(const nlohmann::json& object, const char* key)
{
    const auto it = object.find(key);
    return it != object.end() && it->is_boolean() && it->get<bool>();
}

std::optional<QfsRelease> newest_release(const nlohmann::json& releases, bool stable_only)
{
    std::optional<QfsRelease> newest;
    for (const auto& entry : releases) {
        if (!entry.is_object() || flag(entry, "draft") || (stable_only && flag(entry, "prerelease")))
            continue;
        const std::string tag = string_field(entry, "tag_name");
        if (!boost::starts_with(tag, TAG_PREFIX))
            continue;
        const auto version = QfsVersion::parse(tag.substr(std::string(TAG_PREFIX).size()));
        if (version && (!newest || newest->version < *version))
            newest = QfsRelease{*version, string_field(entry, "body")};
    }
    return newest;
}

void read_reply(const std::string& body, bool stable_only, UpdateCheckResult& result)
{
    const auto releases = nlohmann::json::parse(body, nullptr, /*allow_exceptions=*/false);
    if (!releases.is_array()) {
        result.outcome = UpdateCheckOutcome::BadReply;
        return;
    }
    result.newest = newest_release(releases, stable_only);
    const auto current = QfsVersion::parse(result.current);
    if (!result.newest)
        result.outcome = UpdateCheckOutcome::NoRelease;
    else if (!current)
        result.outcome = UpdateCheckOutcome::DevelopmentBuild;
    else
        result.outcome = *current < result.newest->version ? UpdateCheckOutcome::UpdateAvailable : UpdateCheckOutcome::UpToDate;
}

void read_error(const std::string& body, std::string error, unsigned http_status, UpdateCheckResult& result)
{
    result.http_status = http_status;
    if (http_status == 0) {
        result.outcome = UpdateCheckOutcome::Unreachable;
        result.detail  = boost::trim_copy(error);
        return;
    }
    // GitHub answers 403 or 429 over the limit, and 403 also for other reasons.
    const bool limited = http_status == 429 || (http_status == 403 && boost::icontains(body, "rate limit"));
    result.outcome     = limited ? UpdateCheckOutcome::RateLimited : UpdateCheckOutcome::HttpError;
    const auto reply = nlohmann::json::parse(body, nullptr, /*allow_exceptions=*/false);
    if (reply.is_object())
        result.detail = string_field(reply, "message");
}

} // namespace

std::optional<QfsVersion> QfsVersion::parse(const std::string& text)
{
    static const std::regex pattern(R"((\d{1,6})\.(\d{1,6})\.(\d{1,6})-([1-9]\d{0,5}))");
    std::smatch             match;
    if (!std::regex_match(text, match, pattern))
        return std::nullopt;
    QfsVersion version;
    for (std::size_t i = 0; i < version.parts.size(); ++i)
        version.parts[i] = std::stoi(match[i + 1].str());
    return version;
}

std::string QfsVersion::to_string() const
{
    return std::to_string(parts[0]) + "." + std::to_string(parts[1]) + "." + std::to_string(parts[2]) + "-" + std::to_string(parts[3]);
}

// Built from the version, so the reply cannot send the user to another page.
std::string QfsRelease::url() const { return std::string(RELEASES_PAGE) + "/tag/" + TAG_PREFIX + version.to_string(); }

bool update_check_runs_at_startup(bool stealth_mode, const std::string& current_version)
{
    return !stealth_mode && QfsVersion::parse(current_version).has_value();
}

bool is_version_skipped(const std::string& version, const std::string& skipped_version)
{
    const auto offered = QfsVersion::parse(version);
    const auto skipped = QfsVersion::parse(skipped_version);
    return offered && skipped && !(*skipped < *offered);
}

void check_for_qfs_update(const std::string& url, const std::string& current_version, bool stable_only,
                          std::function<void(UpdateCheckResult)> on_result)
{
    UpdateCheckResult result;
    result.current = current_version;

    auto http = Http::get(url);
    http.without_extra_headers()
        .header("Accept", "application/vnd.github+json")
        .tls_verify(true)
        .timeout_connect(5)
        .timeout_max(10)
        .on_error([result, on_result](std::string body, std::string error, unsigned http_status) mutable {
            BOOST_LOG_TRIVIAL(error) << "Update check failed: HTTP " << http_status << ", " << error << ", " << body;
            read_error(body, std::move(error), http_status, result);
            on_result(std::move(result));
        })
        .on_complete([result, on_result, stable_only](std::string body, unsigned http_status) mutable {
            result.http_status = http_status;
            read_reply(body, stable_only, result);
            if (result.outcome == UpdateCheckOutcome::BadReply)
                BOOST_LOG_TRIVIAL(error) << "Update check: the reply is not a list of releases: " << body;
            on_result(std::move(result));
        })
        .perform();
}

wxString update_check_message(const UpdateCheckResult& result)
{
    using GUI::format_wxstr;
    wxString message;
    switch (result.outcome) {
    case UpdateCheckOutcome::UpdateAvailable: return {};
    case UpdateCheckOutcome::UpToDate:
        // TRN %1% is a version, such as 2.5.4-3
        return format_wxstr(_L("QFS %1% is the newest version."), result.current);
    case UpdateCheckOutcome::DevelopmentBuild:
        // TRN %1% is a version, %2% a web address
        return format_wxstr(_L("This is a development build of QFS, so it cannot be compared with the releases.\n"
                               "The newest release is QFS %1%:\n%2%"),
                            result.newest->version.to_string(), result.newest->url());
    case UpdateCheckOutcome::NoRelease:
        // TRN %1% is a web address
        return format_wxstr(_L("GitHub lists no QFS release that matches your update settings.\nLook at the releases page:\n%1%"), RELEASES_PAGE);
    case UpdateCheckOutcome::Unreachable:
        message = _L("QFS could not check for updates, because it got no answer from GitHub.\n"
                     "Check your internet connection, then try again.");
        break;
    case UpdateCheckOutcome::RateLimited:
        message = _L("QFS could not check for updates, because GitHub received too many requests from your network.\n"
                     "Try again in an hour.");
        break;
    case UpdateCheckOutcome::HttpError:
        // TRN %1% is an HTTP status code, %2% a web address
        message = format_wxstr(_L("QFS could not check for updates, because GitHub answered with an error (HTTP %1%).\n"
                                  "Look for a new version on the releases page:\n%2%"),
                               result.http_status, RELEASES_PAGE);
        break;
    case UpdateCheckOutcome::BadReply:
        // TRN %1% is a web address
        message = format_wxstr(_L("QFS could not check for updates, because the reply was not a list of releases.\n"
                                  "Look for a new version on the releases page:\n%1%"),
                               RELEASES_PAGE);
        break;
    }
    if (!result.detail.empty())
        message += "\n\n" + wxString::FromUTF8(result.detail);
    return message;
}

} // namespace Slic3r
