#pragma once

#include <array>
#include <functional>
#include <optional>
#include <string>

#include <wx/string.h>

namespace Slic3r {

// The QFS update check: asks GitHub for the releases of this fork and compares them with the
// running version. The request carries no install ID and no details of the computer.

// A QFS release version "<orca version>-<n>", such as 2.5.4-3, compared number by number.
struct QfsVersion
{
    std::array<int, 4> parts{};

    // Empty for anything else, such as a stock version or "2.5.4 (development build)".
    static std::optional<QfsVersion> parse(const std::string& text);

    std::string to_string() const;

    bool operator<(const QfsVersion& other) const { return parts < other.parts; }
};

struct QfsRelease
{
    QfsVersion  version;
    std::string notes; // Markdown

    std::string url() const;
};

enum class UpdateCheckOutcome {
    UpdateAvailable,
    UpToDate,
    DevelopmentBuild, // not a release, so it cannot be compared with one
    NoRelease,        // GitHub lists no QFS release
    Unreachable,      // no HTTP reply; detail holds the reason
    RateLimited,
    HttpError,
    BadReply,         // a reply that is not a list of releases
};

struct UpdateCheckResult
{
    UpdateCheckOutcome        outcome{UpdateCheckOutcome::BadReply};
    std::string               current;     // the running version
    std::optional<QfsRelease> newest;      // set for the first three outcomes
    unsigned                  http_status{0};
    std::string               detail;
};

// Whether the check that nobody asked for may run: `allowed` (its option is on, stealth mode is off),
// and not a development build, which has no release version to compare.
bool update_check_runs_at_startup(bool allowed, const std::string& current_version);

// "Skip this Version" covers the skipped release and older ones.
bool is_version_skipped(const std::string& version, const std::string& skipped_version);

// Asks `url` for the list of releases. Calls `on_result` once, on a worker thread.
void check_for_qfs_update(const std::string& url, const std::string& current_version, bool stable_only,
                          std::function<void(UpdateCheckResult)> on_result);

// What to tell a user who asked for the check. For a failure: the cause, one next step, and the
// technical detail. Empty for UpdateAvailable, which has its own window.
wxString update_check_message(const UpdateCheckResult& result);

} // namespace Slic3r
