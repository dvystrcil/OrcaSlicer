#include <catch2/catch_all.hpp>

#include <chrono>
#include <cstdint>
#include <future>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include <boost/asio/io_context.hpp>
#include <boost/asio/ip/address.hpp>
#include <boost/asio/ip/tcp.hpp>
#include <boost/beast/core/error.hpp>
#include <boost/beast/core/flat_buffer.hpp>
#include <boost/beast/http/message.hpp>
#include <boost/beast/http/read.hpp>
#include <boost/beast/http/status.hpp>
#include <boost/beast/http/string_body.hpp>
#include <boost/beast/http/verb.hpp>
#include <boost/beast/http/write.hpp>
#include <boost/filesystem/fstream.hpp>
#include <nlohmann/json.hpp>
#include <wx/string.h>

#include <catch2/catch_test_macros.hpp>
#include <catch2/catch_message.hpp>
#include <catch2/matchers/catch_matchers.hpp>
#include <catch2/matchers/catch_matchers_string.hpp>
#include <catch2/generators/catch_generators_range.hpp>
#include <catch2/generators/catch_generators.hpp>
#include "libslic3r/Config.hpp"
#include "libslic3r/LifecycleEvents.hpp"
#include "libslic3r/PrintConfig.hpp"
#include "libslic3r/Utils.hpp"
#include "slic3r/Utils/PrintHost.hpp"
#include "slic3r/Utils/Flashforge.hpp"
#include "slic3r/Utils/Http.hpp"
#include "slic3r/Utils/Moonraker.hpp"
#include "test_utils.hpp"

using namespace Slic3r;

namespace {

class TestPrintHost : public PrintHost
{
public:
    using PrintHost::format_error;

    const char* get_name() const override { return "Test"; }
    bool test(wxString&) const override { return true; }
    wxString get_test_ok_msg() const override { return {}; }
    wxString get_test_failed_msg(wxString&) const override { return {}; }
    bool upload(PrintHostUpload, ProgressFn, ErrorFn, InfoFn) const override { return true; }
    bool has_auto_discovery() const override { return false; }
    bool can_test() const override { return false; }
    PrintHostPostUploadActions get_post_upload_actions() const override { return {}; }
    std::string get_host() const override { return {}; }
};

class ThrowingPrintHost : public TestPrintHost
{
public:
    bool upload(PrintHostUpload, ProgressFn, ErrorFn, InfoFn) const override { throw std::runtime_error("reply could not be read"); }
};

// Reports 100 free bytes on "usb", and on any other storage only once released.
class StorageHost : public TestPrintHost
{
public:
    explicit StorageHost(std::shared_future<void> released = {}) : m_released(std::move(released)) {}
    std::optional<std::uint64_t> get_free_space(const std::string& storage) const override
    {
        if (m_released.valid())
            m_released.wait();
        if (storage == "broken")
            throw std::runtime_error("reply could not be read");
        return storage == "usb" ? std::optional<std::uint64_t>(100) : std::nullopt;
    }

private:
    std::shared_future<void> m_released;
};

struct UploadEvents
{
    std::vector<LifecycleEvent>   events;
    std::vector<LifecycleEvtCode> codes;
    std::vector<std::string>      errors;
    bool                          uploaded{false};

    explicit UploadEvents(std::unique_ptr<PrintHost> host)
    {
        set_lifecycle_hook_fn([this](LifecycleEvent event, const LifecycleEventContext& ctx) {
            events.push_back(event);
            codes.push_back(ctx.code);
        });

        PrintHostJob job;
        job.printhost               = std::move(host);
        job.upload_data.source_path = "plate.gcode";
        try {
            uploaded = PrintHostJobQueue::upload_job(job, [](Http::Progress, bool&) {},
                                                     [this](wxString error) { errors.push_back(error.ToStdString()); },
                                                     [](wxString, wxString) {});
        } catch (...) {
            set_lifecycle_hook_fn(nullptr);
            throw;
        }
        set_lifecycle_hook_fn(nullptr);
    }
};

std::string format_error(const std::string& body, const std::string& error, unsigned status)
{
    return TestPrintHost().format_error(body, error, status).ToStdString();
}

std::string envelope(int code, const std::string& message, const std::string& traceback)
{
    return nlohmann::json{{"error", {{"code", code}, {"message", message}, {"traceback", traceback}}}}.dump();
}

std::string moonraker_error(int code, const std::string& message, const std::string& detail = {})
{
    std::string line = "tornado.web.HTTPError: HTTP " + std::to_string(code) + ": " + message;
    if (!detail.empty())
        line += " (" + detail + ")";
    return envelope(code, message, "Traceback (most recent call last):\n  ...\n" + line + "\n");
}

// A real Moonraker body for uploading a file that is being printed.
constexpr const char* k_busy_file_403 =
    R"JSON({"error": {"code": 403, "message": "Forbidden", "traceback": "Traceback (most recent call last):\n\n  File \"/home/lava/moonraker/moonraker/components/file_manager/file_manager.py\", line 1017, in _finish_gcode_upload\n    can_start = self._handle_operation_check(check_path)\n                ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\n\nmoonraker.utils.exceptions.ServerError: File currently in use\n\nDuring handling of the above exception, another exception occurred:\n\nTraceback (most recent call last):\n\n  File \"/home/lava/moonraker/moonraker/components/application.py\", line 1069, in post\n    raise tornado.web.HTTPError(\ntornado.web.HTTPError: HTTP 403: Forbidden (File is loaded, upload not permitted)\n"}})JSON";

// A real Moonraker body for an upload that does not fit on the disk, with its deeper frames cut.
constexpr const char* k_disk_full_500 =
    R"JSON({"error":{"code":500,"message":"Internal Server Error","traceback":"Traceback (most recent call last):\n\n  File \"/mr/moonraker/components/file_manager/file_manager.py\", line 971, in _process_uploaded_file\n    shutil.move(\n\n  File \"/usr/local/lib/python3.11/shutil.py\", line 144, in _fastcopy_sendfile\n    sent = os.sendfile(outfd, infd, offset, blocksize)\n           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\n\nOSError: [Errno 28] No space left on device: '/tmp/moonraker.upload-540615.mru' -> '/data/gcodes/cube.gcode'\n\n\nDuring handling of the above exception, another exception occurred:\n\n\nTraceback (most recent call last):\n\n  File \"/mr/moonraker/components/file_manager/file_manager.py\", line 977, in _process_uploaded_file\n    raise self.server.error(\"Unable to save file\", 500)\n\nmoonraker.utils.exceptions.ServerError: Unable to save file\n\n\nDuring handling of the above exception, another exception occurred:\n\n\nTraceback (most recent call last):\n\n  File \"/mr/moonraker/components/application.py\", line 1033, in post\n    raise tornado.web.HTTPError(\n\ntornado.web.HTTPError: HTTP 500: Internal Server Error (Unable to save file)\n"}})JSON";

constexpr const char* k_unable_to_save = "HTTP 500: Internal Server Error (Unable to save file)";

// Moonraker's reply when saving an upload fails: the given exceptions, oldest first, then its own two generic ones.
std::string save_failure(std::vector<std::string> exceptions)
{
    exceptions.emplace_back("moonraker.utils.exceptions.ServerError: Unable to save file");
    exceptions.emplace_back(std::string("tornado.web.HTTPError: ") + k_unable_to_save);
    std::string traceback;
    for (const std::string& exception : exceptions) {
        if (!traceback.empty())
            traceback += "\n\nDuring handling of the above exception, another exception occurred:\n\n\n";
        traceback += "Traceback (most recent call last):\n\n  File \"/mr/moonraker/app.py\", line 1, in post\n    save()\n\n" + exception + "\n";
    }
    return envelope(500, "Internal Server Error", traceback);
}

// Replies a print host can send instead of JSON: a proxy or login page, nothing, a cut-off body.
const std::vector<std::string> non_json_replies = {
    "<html><body>proxy login required</body></html>",
    "",
    "{\"err\":",
    "{\"detail\":{\"matlStationInfo\":{\"slotInfos\":[{\"slotId\":1,",
};

namespace http = boost::beast::http;
using boost::asio::ip::tcp;

// Exercise the Print Host over loopback, including its preflight and both POSTs.
struct MoonrakerUpload
{
    http::status upload_status = http::status::created;
    http::status start_status  = http::status::ok;
    std::string  upload_reply  = "{}";
    std::string  multipart;
    std::vector<std::string> starts;
    std::vector<std::string> errors;

    bool send(const std::string& plate, PrintHostPostUploadAction action = PrintHostPostUploadAction::StartPrint)
    {
        boost::asio::io_context io;
        tcp::acceptor acceptor(io, {boost::asio::ip::make_address("127.0.0.1"), 0});
        DynamicPrintConfig config;
        config.set_key_value("print_host", new ConfigOptionString("http://127.0.0.1:" + std::to_string(acceptor.local_endpoint().port())));
        config.set_key_value("printhost_apikey", new ConfigOptionString(""));
        config.set_key_value("printhost_cafile", new ConfigOptionString(""));
        config.set_key_value("printhost_ssl_ignore_revoke", new ConfigOptionBool(false));

        PrintHostUpload data;
        data.use_3mf = !plate.empty();
        if (data.use_3mf)
            data.extended_info["plateindex"] = plate;
        data.upload_path = data.use_3mf ? "job.gcode.3mf" : "job.gcode";
        data.post_action = action;
        const ScopedTemporaryFile file;
        boost::filesystem::ofstream(file.path()) << "; test upload\n";
        data.source_path = file.path();

        accept_next(acceptor);
        std::thread server([&] { io.run(); });
        const ScopeGuard stop([&] {
            io.stop();
            server.join();
        });
        return Moonraker(&config).upload(std::move(data), [](Http::Progress, bool&) {},
                                        [&](wxString error) { errors.push_back(error.ToStdString()); }, [](wxString, wxString) {});
    }

private:
    void accept_next(tcp::acceptor& acceptor)
    {
        acceptor.async_accept([this, &acceptor](boost::beast::error_code ec, tcp::socket socket) {
            if (ec)
                return;
            accept_next(acceptor);
            boost::beast::flat_buffer buffer;
            http::request<http::string_body> request;
            http::read(socket, buffer, request, ec);
            if (ec)
                return;
            http::response<http::string_body> reply{http::status::not_found, request.version()};
            if (request.target() == "/server/info") {
                reply.result(http::status::ok);
                reply.body() = R"({"result":{"klippy_state":"ready"}})";
            } else if (request.method() == http::verb::post && request.target() == "/server/files/upload") {
                multipart = request.body();
                reply.result(upload_status);
                reply.body() = upload_reply;
            } else if (request.method() == http::verb::post && request.target() == "/printer/print/start") {
                starts.push_back(request.body());
                reply.result(start_status);
                reply.body() = start_status == http::status::ok ? R"({"result":"ok"})" : "start rejected";
            }
            reply.keep_alive(false);
            reply.prepare_payload();
            http::write(socket, reply, ec);
        });
    }
};

} // namespace

TEST_CASE("The Moonraker print host starts the selected 3MF plate at the stored path", "[PrintHost][Moonraker][Regression]")
{
    const std::string plate = GENERATE("1", "7");
    CAPTURE(plate);
    MoonrakerUpload job;
    job.upload_reply = R"({"item":{"path":"folder/renamed job.gcode.3mf"},"print_started":false,"print_queued":false})";
    REQUIRE(job.send(plate));
    CHECK(job.errors.empty());
    CHECK_THAT(job.multipart, Catch::Matchers::ContainsSubstring("name=\"plateindex\"\r\n\r\n" + plate + "\r\n"));
    REQUIRE(job.starts.size() == 1);
    CHECK(nlohmann::json::parse(job.starts.front()) == nlohmann::json{{"filename", "folder/renamed job.gcode.3mf"}, {"plateindex", plate}});
}

TEST_CASE("The Moonraker print host starts plain G-code by filename alone", "[PrintHost][Moonraker]")
{
    MoonrakerUpload job;
    REQUIRE(job.send(""));
    CHECK_THAT(job.multipart, !Catch::Matchers::ContainsSubstring("plateindex"));
    REQUIRE(job.starts.size() == 1);
    CHECK(nlohmann::json::parse(job.starts.front()) == nlohmann::json{{"filename", "job.gcode"}});
}

TEST_CASE("The Moonraker print host only uploads when no print is requested", "[PrintHost][Moonraker]")
{
    MoonrakerUpload job;
    REQUIRE(job.send("7", PrintHostPostUploadAction::None));
    CHECK_THAT(job.multipart, Catch::Matchers::ContainsSubstring("name=\"print\"\r\n\r\nfalse\r\n"));
    CHECK(job.starts.empty());
}

TEST_CASE("The Moonraker print host skips a separate start for started or queued jobs", "[PrintHost][Moonraker]")
{
    MoonrakerUpload job;
    job.upload_reply = GENERATE(R"({"print_started":true})", R"({"print_queued":true})");
    REQUIRE(job.send("7"));
    CHECK_THAT(job.multipart, Catch::Matchers::ContainsSubstring("name=\"print\"\r\n\r\ntrue\r\n"));
    CHECK(job.starts.empty());
}

TEST_CASE("The Moonraker print host reports upload and fallback start failures", "[PrintHost][Moonraker]")
{
    MoonrakerUpload job;
    SECTION("upload rejected") {
        job.upload_status = http::status::forbidden;
        job.upload_reply  = "upload rejected";
        CHECK_FALSE(job.send("7"));
        CHECK(job.starts.empty());
        CHECK(job.errors == std::vector<std::string>{"HTTP 403: upload rejected"});
    }
    SECTION("start rejected") {
        job.start_status = http::status::bad_request;
        CHECK_FALSE(job.send("7"));
        CHECK(job.starts.size() == 1);
        CHECK(job.errors == std::vector<std::string>{"HTTP 400: start rejected"});
    }
}

TEST_CASE("A Klipper upload error shows its reason instead of a Python traceback", "[PrintHost][Regression]")
{
    const std::string msg = format_error(k_busy_file_403, "", 403);
    INFO("actual: " << msg);

    CHECK(msg == "HTTP 403: Forbidden (File is loaded, upload not permitted)");
    CHECK_THAT(msg, !Catch::Matchers::ContainsSubstring("Traceback"));
    CHECK_THAT(msg, !Catch::Matchers::ContainsSubstring("file_manager.py"));
}

TEST_CASE("The specific cause is recovered from a file endpoint's traceback", "[PrintHost]")
{
    SECTION("a plain detail")
    {
        const std::string body = moonraker_error(403, "Forbidden", "File is loaded, upload not permitted");
        CHECK(format_error(body, "", 403) == "HTTP 403: Forbidden (File is loaded, upload not permitted)");
    }

    SECTION("a detail whose own parentheses nest (a filename)")
    {
        const std::string detail = "Directory does not exist (/home/pi/gcodes/plate (1).gcode)";
        const std::string body   = moonraker_error(400, "Bad Request", detail);
        CHECK(format_error(body, "", 400) == "HTTP 400: Bad Request (" + detail + ")");
    }

    SECTION("a detail that contains the reason phrase")
    {
        const std::string body = moonraker_error(403, "Forbidden", "Forbidden zone: access denied");
        CHECK(format_error(body, "", 403) == "HTTP 403: Forbidden (Forbidden zone: access denied)");
    }

    SECTION("a detail that spans lines")
    {
        const std::string detail = "Move out of range\nX=250.000 Y=10.000";
        const std::string body   = moonraker_error(400, "Bad Request", detail);
        CHECK(format_error(body, "", 400) == "HTTP 400: Bad Request (" + detail + ")");
    }

    SECTION("a detail that only repeats the reason phrase is dropped")
    {
        const std::string body = moonraker_error(401, "Unauthorized", "Unauthorized");
        CHECK(format_error(body, "", 401) == "HTTP 401: Unauthorized");
    }
}

TEST_CASE("A full disk reported by Moonraker is named above the server's reason", "[PrintHost]")
{
    CHECK(format_error(k_disk_full_500, "", 500) ==
          std::string("The printer's storage is full. Delete old G-code files from the printer and try again.\n\n") + k_unable_to_save);
}

TEST_CASE("The cause of a failed save is named from the last OS error", "[PrintHost]")
{
    struct Case
    {
        const char*              name;
        std::vector<std::string> exceptions;
        const char*              expected;
    };

    // The exception lines Moonraker sent for each failure.
    const auto c = GENERATE(values<Case>({
        {"disk full, after a rename across disks",
         {"OSError: [Errno 18] Invalid cross-device link: '/tmp/a.mru' -> '/data/gcodes/cube.gcode'",
          "OSError: [Errno 28] No space left on device"},
         "storage is full"},
        {"no permission",
         {"PermissionError: [Errno 13] Permission denied: '/tmp/a.mru' -> '/data/gcodes/cube.gcode'",
          "PermissionError: [Errno 13] Permission denied: '/data/gcodes/cube.gcode'"},
         "not allowed to write"},
        {"no permission, after a rename across disks",
         {"OSError: [Errno 18] Invalid cross-device link: '/tmp/a.mru' -> '/data/gcodes/cube.gcode'",
          "PermissionError: [Errno 13] Permission denied: '/data/gcodes/cube.gcode'"},
         "not allowed to write"},
        {"read-only disk",
         {"OSError: [Errno 18] Invalid cross-device link: '/tmp/a.mru' -> '/data/gcodes/cube.gcode'",
          "OSError: [Errno 30] Read-only file system: '/data/gcodes/cube.gcode'"},
         "storage is read-only"},
        {"missing folder",
         {"FileNotFoundError: [Errno 2] No such file or directory: '/tmp/a.mru' -> '/data/gcodes/cube.gcode'",
          "FileNotFoundError: [Errno 2] No such file or directory: '/data/gcodes/cube.gcode'"},
         "folder for this file does not exist"},
        {"name too long",
         {"OSError: [Errno 36] File name too long: '/tmp/a.mru' -> '/data/gcodes/xxx.gcode'",
          "OSError: [Errno 36] File name too long: '/data/gcodes/xxx.gcode'"},
         "file name is too long"},
    }));

    DYNAMIC_SECTION(c.name)
    {
        const std::string msg = format_error(save_failure(c.exceptions), "", 500);
        CHECK_THAT(msg, Catch::Matchers::ContainsSubstring(c.expected));
        CHECK_THAT(msg, Catch::Matchers::EndsWith(std::string("\n\n") + k_unable_to_save));
    }
}

TEST_CASE("A failed save with no recognised cause keeps the server's reason alone", "[PrintHost]")
{
    const auto exceptions = GENERATE(values<std::vector<std::string>>({
        {},
        {"OSError: [Errno 18] Invalid cross-device link: '/tmp/a.mru' -> '/data/gcodes/cube.gcode'"},
        {"OSError: [Errno 28] No space left on device", "OSError: [Errno 5] Input/output error"},
        {"ValueError: bad [Errno 28] value"},
        {"OSError: [Errno 28 No space left on device"},
        {"OSError: [Errno 99999999999999999999] Unknown"},
        // Moonraker's own temporary file is gone, which says nothing about the G-code folder.
        {"FileNotFoundError: [Errno 2] No such file or directory: '/tmp/moonraker.upload-540615.mru'"},
    }));
    CHECK(format_error(save_failure(exceptions), "", 500) == k_unable_to_save);
}

TEST_CASE("An error number inside a file name is not taken as the cause", "[PrintHost]")
{
    const std::string msg = format_error(
        save_failure({"PermissionError: [Errno 13] Permission denied: '/data/gcodes/a: [Errno 28] No space.gcode'"}), "", 500);
    CHECK_THAT(msg, Catch::Matchers::ContainsSubstring("not allowed to write"));
    CHECK_THAT(msg, !Catch::Matchers::ContainsSubstring("storage is full"));
}

TEST_CASE("An unhandled exception shows its type and message", "[PrintHost]")
{
    const std::string frame = "Traceback (most recent call last):\n"
                              "  File \"/home/pi/moonraker/moonraker/components/file_manager/file_manager.py\", line 1, in write\n"
                              "    self._write(data)\n";

    SECTION("a one-line message")
    {
        const std::string body = envelope(500, "Internal Server Error", frame + "OSError: [Errno 28] No space left on device\n");
        CHECK(format_error(body, "", 500) == "HTTP 500: Internal Server Error (OSError: [Errno 28] No space left on device)");
    }

    SECTION("a message that spans lines")
    {
        const std::string body = envelope(500, "Internal Server Error", frame + "ServerError: Klippy request failed\n  see klippy.log\n");
        CHECK(format_error(body, "", 500) == "HTTP 500: Internal Server Error (ServerError: Klippy request failed\n  see klippy.log)");
    }

    SECTION("raised while handling an HTTPError with the same code")
    {
        const std::string traceback = frame + "tornado.web.HTTPError: HTTP 500: Internal Server Error (Database locked)\n\n"
                                              "During handling of the above exception, another exception occurred:\n\n" +
                                      frame + "OSError: [Errno 5] Input/output error\n";
        const std::string body      = envelope(500, "Internal Server Error", traceback);
        CHECK(format_error(body, "", 500) == "HTTP 500: Internal Server Error (OSError: [Errno 5] Input/output error)");
    }

    SECTION("a traceback with no header")
    {
        const std::string body = envelope(500, "Internal Server Error", "OSError: [Errno 5] Input/output error");
        CHECK(format_error(body, "", 500) == "HTTP 500: Internal Server Error (OSError: [Errno 5] Input/output error)");
    }
}

TEST_CASE("A reason already complete in message is shown unchanged", "[PrintHost]")
{
    SECTION("message is the whole reason, no trailing detail")
    {
        const std::string body = moonraker_error(503, "Klippy is not ready");
        CHECK(format_error(body, "", 503) == "HTTP 503: Klippy is not ready");
    }

    SECTION("a message that itself contains parentheses is not duplicated")
    {
        const std::string reason = "Requested blocks (0-5) are unavailable";
        const std::string body   = moonraker_error(400, reason);
        CHECK(format_error(body, "", 400) == "HTTP 400: " + reason);
    }
}

TEST_CASE("A Moonraker error with no usable detail shows just the reason phrase", "[PrintHost]")
{
    struct Case
    {
        const char* name;
        const char* body;
        unsigned status;
        const char* expected;
    };

    const auto c = GENERATE(
        Case{"an empty traceback", R"JSON({"error": {"code": 500, "message": "Internal Server Error", "traceback": ""}})JSON", 500,
             "HTTP 500: Internal Server Error"},
        Case{"a traceback of only whitespace", R"JSON({"error": {"code": 500, "message": "Internal Server Error", "traceback": "\n \n"}})JSON",
             500, "HTTP 500: Internal Server Error"});

    DYNAMIC_SECTION(c.name) { CHECK(format_error(c.body, "", c.status) == c.expected); }
}

TEST_CASE("A percent sign in the reason is not a format specifier", "[PrintHost]")
{
    const std::string body = moonraker_error(507, "Insufficient Storage", "disk 100% full");
    CHECK(format_error(body, "", 507) == "HTTP 507: Insufficient Storage (disk 100% full)");
}

TEST_CASE("Error bodies that are not a Moonraker envelope are left unchanged", "[PrintHost]")
{
    SECTION("OctoPrint's string-valued error member")
    {
        const std::string body = R"JSON({"error": "File not found"})JSON";
        CHECK(format_error(body, "", 404) == "HTTP 404: " + body);
    }

    SECTION("PrusaLink's top-level message, not under error")
    {
        const std::string body = R"JSON({"title": "Conflict", "message": "Printer is printing"})JSON";
        CHECK(format_error(body, "", 409) == "HTTP 409: " + body);
    }

    SECTION("a body that is not JSON")
    {
        const std::string html = "<html><head><title>502 Bad Gateway</title></head></html>";
        CHECK(format_error(html, "", 502) == "HTTP 502: " + html);
    }

    SECTION("an error object with no traceback")
    {
        const std::string body = R"JSON({"error": {"code": 500, "message": "Internal Server Error"}})JSON";
        CHECK(format_error(body, "", 500) == "HTTP 500: " + body);
    }

    SECTION("an error object whose traceback is null")
    {
        const std::string body = R"JSON({"error": {"code": 500, "message": "Internal Server Error", "traceback": null}})JSON";
        CHECK(format_error(body, "", 500) == "HTTP 500: " + body);
    }

    SECTION("an envelope whose reason phrase is empty")
    {
        const std::string body = envelope(403, "", "Traceback (most recent call last):\nOSError: denied\n");
        CHECK(format_error(body, "", 403) == "HTTP 403: " + body);
    }

    SECTION("a transport error with no HTTP status")
    {
        CHECK(format_error("", "curl:Could not connect", 0) == "curl:Could not connect");
    }
}

TEST_CASE("Free space is read from Moonraker's directory reply", "[PrintHost][FreeSpace]")
{
    CHECK(PrintHost::free_space_from_body(
              R"({"result":{"dirs":[],"files":[],"disk_usage":{"total":1048576,"used":4096,"free":1044480},"root_info":{"name":"gcodes","permissions":"rw"}}})") ==
          1044480u);
    // More than 32 bits, and a full disk.
    CHECK(PrintHost::free_space_from_body(R"({"result":{"disk_usage":{"free":609766666240}}})") == 609766666240u);
    CHECK(PrintHost::free_space_from_body(R"({"result":{"disk_usage":{"free":0}}})") == 0u);
}

TEST_CASE("A reply that does not state the free space gives none", "[PrintHost][FreeSpace]")
{
    const std::string body = GENERATE(as<std::string>{}, "", "<html>login</html>", "[]", "null", R"({"result":[]})", R"({"result":{}})",
                                      R"({"result":{"disk_usage":null}})", R"({"result":{"disk_usage":{"total":5}}})",
                                      R"({"result":{"disk_usage":{"free":"12"}}})", R"({"result":{"disk_usage":{"free":-1}}})",
                                      R"JSON({"error":{"code":400,"message":"Invalid root path (nope)"}})JSON");
    CAPTURE(body);
    CHECK_FALSE(PrintHost::free_space_from_body(body).has_value());
}

TEST_CASE("Only a file larger than the free space is warned about", "[PrintHost][FreeSpace]")
{
    CHECK(PrintHost::upload_too_large_message(999, 1000).empty());
    CHECK(PrintHost::upload_too_large_message(1000, 1000).empty());
    CHECK_FALSE(PrintHost::upload_too_large_message(1001, 1000).empty());
}

TEST_CASE("The size warning states both sizes and the next step", "[PrintHost][FreeSpace]")
{
    using Catch::Matchers::ContainsSubstring;

    const std::string msg = PrintHost::upload_too_large_message(48000000, 12000000).ToStdString();
    CHECK_THAT(msg, ContainsSubstring("needs 48.0 MB"));
    CHECK_THAT(msg, ContainsSubstring("only 12.0 MB free"));
    CHECK_THAT(msg, ContainsSubstring("Delete old G-code files"));

    // Sizes that differ by one byte must not read as equal.
    const std::string close = PrintHost::upload_too_large_message(12000001, 12000000).ToStdString();
    CHECK_THAT(close, ContainsSubstring("needs 12.1 MB"));
    CHECK_THAT(close, ContainsSubstring("only 12.0 MB free"));
}

TEST_CASE("The free space of each storage is asked for in the background", "[PrintHost][FreeSpace]")
{
    using namespace std::chrono_literals;

    SECTION("an answer is matched to its storage")
    {
        const PrintHostFreeSpace query(std::make_shared<StorageHost>(), {"broken", "gcodes", "usb"});
        CHECK(query.get("usb", 10s) == 100u);
        CHECK_FALSE(query.get("gcodes", 10s).has_value());
        CHECK_FALSE(query.get("broken", 10s).has_value());
        CHECK_FALSE(query.get("not asked for", 10s).has_value());
    }

    SECTION("a host that does not answer in time counts as unknown, and its late answer is harmless")
    {
        std::promise<void> release;
        {
            const PrintHostFreeSpace query(std::make_shared<StorageHost>(release.get_future().share()), {"usb"});
            CHECK_FALSE(query.get("usb", 10ms).has_value());
        }
        release.set_value();
    }
}

TEST_CASE("Print host error code is read from a JSON reply", "[PrintHost]")
{
    CHECK(PrintHost::get_err_code_from_body(R"({"err":0})") == 0);
    CHECK(PrintHost::get_err_code_from_body(R"({"err":2})") == 2);
    CHECK(PrintHost::get_err_code_from_body(R"({"status":"ok"})") == 0);
}

TEST_CASE("Print host error code reports a reply that is not JSON as an error", "[PrintHost]")
{
    const std::string body = GENERATE(from_range(non_json_replies));
    int err = 0;
    REQUIRE_NOTHROW(err = PrintHost::get_err_code_from_body(body));
    CHECK(err != 0);
}

TEST_CASE("Print host error code tolerates a wrongly typed err field", "[PrintHost]")
{
    const std::string body = GENERATE(as<std::string>{}, R"({"err":"busy"})", R"({"err":{"code":1}})", R"([1,2])");
    CHECK_NOTHROW(PrintHost::get_err_code_from_body(body));
}

TEST_CASE("Flashforge material slots are read from a well-formed reply", "[PrintHost][Flashforge]")
{
    const std::string body = R"({"code":0,"detail":{"hasMatlStation":true,"matlStationInfo":{"slotCnt":2,"slotInfos":[
        {"slotId":1,"hasFilament":true,"materialName":"PLA","materialColor":"#FFFFFF"},
        {"slotId":2,"hasFilament":false,"materialName":"","materialColor":""}]}}})";

    std::vector<FlashforgeMaterialSlot> slots;
    bool supports_station = false;
    REQUIRE(Flashforge::parse_material_slots(body, slots, &supports_station));
    CHECK(supports_station);
    REQUIRE(slots.size() == 2);
    CHECK(slots[0].slot_id == 1);
    CHECK(slots[0].has_filament);
    CHECK(slots[0].material_name == "PLA");
    CHECK(slots[0].material_color == "#FFFFFF");
    CHECK(slots[1].slot_id == 2);
    CHECK_FALSE(slots[1].has_filament);
}

TEST_CASE("Flashforge material slots accept numbers as strings and flags as numbers", "[PrintHost][Flashforge]")
{
    const std::string body = R"({"detail":{"matlStationInfo":{"slotInfos":[
        {"slotId":"3","hasFilament":1,"materialName":null,"materialColor":7}]}}})";

    std::vector<FlashforgeMaterialSlot> slots;
    REQUIRE_NOTHROW(Flashforge::parse_material_slots(body, slots, nullptr));
    REQUIRE(slots.size() == 1);
    CHECK(slots[0].slot_id == 3);
    CHECK(slots[0].has_filament);
    CHECK(slots[0].material_name.empty());
    CHECK(slots[0].material_color.empty());
}

TEST_CASE("Flashforge material slots skip entries that are not objects", "[PrintHost][Flashforge]")
{
    const std::string body = R"({"detail":{"matlStationInfo":{"slotInfos":[5,"slot",null,[],
        {"slotId":4,"hasFilament":true,"materialName":"PETG"}]}}})";

    std::vector<FlashforgeMaterialSlot> slots;
    REQUIRE_NOTHROW(Flashforge::parse_material_slots(body, slots, nullptr));
    REQUIRE(slots.size() == 1);
    CHECK(slots[0].slot_id == 4);
    CHECK(slots[0].material_name == "PETG");
}

TEST_CASE("Flashforge material slots tolerate slot info that is not a list", "[PrintHost][Flashforge]")
{
    const std::string body = GENERATE(as<std::string>{},
                                      R"({"detail":{"matlStationInfo":{"slotInfos":5}}})",
                                      R"({"detail":{"matlStationInfo":{"slotInfos":"none"}}})",
                                      R"({"detail":{"matlStationInfo":7}})",
                                      R"({"detail":"offline"})");

    std::vector<FlashforgeMaterialSlot> slots;
    bool ok = false;
    REQUIRE_NOTHROW(ok = Flashforge::parse_material_slots(body, slots, nullptr));
    CHECK(ok);
    CHECK(slots.empty());
}

TEST_CASE("Flashforge material slots reject a reply that is not JSON", "[PrintHost][Flashforge]")
{
    const std::string body = GENERATE(from_range(non_json_replies));
    std::vector<FlashforgeMaterialSlot> slots;
    bool ok = true;
    REQUIRE_NOTHROW(ok = Flashforge::parse_material_slots(body, slots, nullptr));
    CHECK_FALSE(ok);
    CHECK(slots.empty());
}

TEST_CASE("An upload that throws still finishes with an error", "[PrintHost][LifecycleEvents]")
{
    UploadEvents run(std::make_unique<ThrowingPrintHost>());

    CHECK_FALSE(run.uploaded);
    CHECK(run.errors == std::vector<std::string>{"reply could not be read"});
    CHECK(run.events == std::vector<LifecycleEvent>{LifecycleEvent::UploadStarted, LifecycleEvent::UploadFinished});
    CHECK(run.codes == std::vector<LifecycleEvtCode>{LifecycleEvtCode::Ok, LifecycleEvtCode::Error});
}

TEST_CASE("A successful upload finishes without an error", "[PrintHost][LifecycleEvents]")
{
    UploadEvents run(std::make_unique<TestPrintHost>());

    CHECK(run.uploaded);
    CHECK(run.errors.empty());
    CHECK(run.events == std::vector<LifecycleEvent>{LifecycleEvent::UploadStarted, LifecycleEvent::UploadFinished});
    CHECK(run.codes == std::vector<LifecycleEvtCode>{LifecycleEvtCode::Ok, LifecycleEvtCode::Ok});
}
