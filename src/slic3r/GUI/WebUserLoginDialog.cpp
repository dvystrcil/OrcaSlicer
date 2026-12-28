#include "WebUserLoginDialog.hpp"

#include <boost/asio/io_context.hpp>
#include <boost/asio/ip/tcp.hpp>
#include "slic3r/GUI/HttpServer.hpp"
#include <memory>
#include <boost/log/trivial.hpp>
#include "slic3r/GUI/GUI.hpp"
#include <exception>
#include <boost/filesystem/path.hpp>
#include "libslic3r/Utils.hpp"
#include <string.h>
#include "CloudProvider.hpp"
#include "I18N.hpp"
#include "ICloudServiceAgent.hpp"
#include "libslic3r/AppConfig.hpp"
#include "slic3r/GUI/wxExtensions.hpp"
#include "slic3r/GUI/GUI_App.hpp"
#include "slic3r/Utils/NetworkAgent.hpp"
#include "slic3r/Utils/CloudServerUrl.hpp"
#include "slic3r/Utils/OrcaCloudServiceAgent.hpp"
#include "libslic3r_version.h"

#include <algorithm>
#include <string>
#include <wx/panel.h>
#include <wx/gdicmn.h>
#include <wx/event.h>
#include <wx/log.h>
#include <wx/msgdlg.h>
#include <wx/app.h>
#include <wx/setup.h>
#include <wx/sizer.h>
#include <wx/string.h>
#include <wx/timer.h>
#include <wx/toolbar.h>
#include <wx/dialog.h>
#include <wx/display.h>
#include <wx/toplevel.h>
#include <wx/textdlg.h>
#include <wx/stattext.h>
#include <wx/textctrl.h>

#include <wx/webview.h>
#include <wx/utils.h>
#include <wx/wx.h>
#include <wx/fileconf.h>
#include <wx/file.h>
#include <wx/wfstream.h>

#include <boost/cast.hpp>
#include <boost/asio.hpp>
#include <boost/algorithm/string/replace.hpp>
#include <boost/lexical_cast.hpp>

#include <nlohmann/json.hpp>
#include "MainFrame.hpp"
#include <boost/dll.hpp>

#include <sstream>
#include <slic3r/GUI/Widgets/WebView.hpp>
#include <slic3r/GUI/Widgets/HyperLink.hpp> // ORCA
#include "slic3r/GUI/MsgDialog.hpp"
#include "slic3r/GUI/Widgets/Button.hpp"
#include "slic3r/GUI/Widgets/Label.hpp"
#include "slic3r/GUI/Widgets/StateColor.hpp"
#include "slic3r/GUI/Widgets/TextInput.hpp"

using namespace nlohmann;

namespace Slic3r { namespace GUI {

#define NETWORK_OFFLINE_TIMER_ID 10001

BEGIN_EVENT_TABLE(ZUserLogin, wxDialog)
EVT_TIMER(NETWORK_OFFLINE_TIMER_ID, ZUserLogin::OnTimer)
END_EVENT_TABLE()

int ZUserLogin::web_sequence_id = 20000;

namespace {

int reserve_loopback_port()
{
    try {
        boost::asio::io_context       io_service;
        boost::asio::ip::tcp::acceptor acceptor(io_service, {boost::asio::ip::tcp::v4(), 0});
        return static_cast<int>(acceptor.local_endpoint().port());
    } catch (...) {
        return 0;
    }
}

std::string rewrite_loopback_url(std::string url, int port)
{
    if (port <= 0) {
        return url;
    }

    const std::string old_port = std::to_string(LOCALHOST_PORT);
    const std::string new_port = std::to_string(port);

    boost::replace_all(url, std::string(LOCALHOST_URL) + old_port, std::string(LOCALHOST_URL) + new_port);
    boost::replace_all(url, "http://127.0.0.1:" + old_port, "http://127.0.0.1:" + new_port);
    boost::replace_all(url, "http%3A%2F%2Flocalhost%3A" + old_port, "http%3A%2F%2Flocalhost%3A" + new_port);
    boost::replace_all(url, "http%3A%2F%2F127.0.0.1%3A" + old_port, "http%3A%2F%2F127.0.0.1%3A" + new_port);

    return url;
}

}

int ZUserLogin::ensure_loopback_port()
{
    if (m_loopback_port <= 0) {
        m_loopback_port = reserve_loopback_port();
    }
    int port = m_loopback_port > 0 ? m_loopback_port : LOCALHOST_PORT;
    wxGetApp().start_http_server(port, m_cloud_agent->get_id());
    return port;
}

ZUserLogin::ZUserLogin(std::shared_ptr<ICloudServiceAgent> cloud_agent, const std::string& provider)
    : wxDialog((wxWindow*) (wxGetApp().mainframe), wxID_ANY, "OrcaSlicer", wxDefaultPosition, wxDefaultSize,
               wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER), m_cloud_agent(cloud_agent)
{
    SetBackgroundColour(*wxWHITE);

    // Without the Bambu network plug-in there is no Bambu cloud agent, so check the plug-in first.
    // Otherwise the general message below hides the plug-in message and its download link.
    const auto bblnetwork_enabled   = wxGetApp().app_config->get_bool("installed_networking");
    const bool bambu_without_plugin = provider == BBL_CLOUD_PROVIDER && !bblnetwork_enabled;

    if (!m_cloud_agent && !bambu_without_plugin) {
        wxBoxSizer* m_sizer_main = new wxBoxSizer(wxVERTICAL);
        auto m_line_top = new wxPanel(this, wxID_ANY, wxDefaultPosition, wxSize(-1, 1));
        m_line_top->SetBackgroundColour(wxColour(166, 169, 170));
        m_sizer_main->Add(m_line_top, 0, wxEXPAND, 0);

        auto* m_message = new wxStaticText(this, wxID_ANY,
                                          _L("Cloud agent is not available. Please restart OrcaSlicer and try again."),
                                          wxDefaultPosition, wxDefaultSize, 0);
        m_message->SetForegroundColour(*wxBLACK);
        m_message->Wrap(FromDIP(360));
        m_sizer_main->Add(m_message, 0, wxALIGN_CENTER | wxALL, FromDIP(15));

        m_sizer_main->Add(0, 0, 1, wxBOTTOM, 10);
        SetSizer(m_sizer_main);
        m_sizer_main->SetSizeHints(this);
        Layout();
        Fit();
        CentreOnParent();
        wxGetApp().UpdateDlgDarkUI(this);
        return;
    }

    if (bambu_without_plugin) {

        SetBackgroundColour(*wxWHITE);

        wxBoxSizer* m_sizer_main = new wxBoxSizer(wxVERTICAL);
        auto m_line_top = new wxPanel(this, wxID_ANY, wxDefaultPosition, wxSize(-1, 1));
        m_line_top->SetBackgroundColour(wxColour(166, 169, 170));
        m_sizer_main->Add(m_line_top, 0, wxEXPAND, 0);

        auto* m_message = new wxStaticText(this, wxID_ANY, _L("Bambu Network plug-in not detected."), wxDefaultPosition, wxDefaultSize, 0);
        m_message->SetForegroundColour(*wxBLACK);
        m_message->Wrap(FromDIP(360));

        // ORCA standardized HyperLink
        auto m_download_hyperlink = new HyperLink(this, _L("Click here to download it."));
        m_download_hyperlink->Bind(wxEVT_LEFT_DOWN, [this](wxMouseEvent& event) {
            this->Close();
            wxGetApp().ShowDownNetPluginDlg();
        });
        m_sizer_main->Add(m_message, 0, wxALIGN_CENTER | wxALL, FromDIP(15));
        m_sizer_main->Add(m_download_hyperlink, 0, wxALIGN_CENTER | wxALL, FromDIP(10));
        m_sizer_main->Add(0, 0, 1, wxBOTTOM, 10);

        SetSizer(m_sizer_main);
        m_sizer_main->SetSizeHints(this);
        Layout();
        Fit();
        CentreOnParent();
    } else {
        // Get the login URL from the injected cloud service agent
        wxString strlang = wxGetApp().current_language_code_safe();
        strlang.Replace("_", "-");
        // Empty when no server is chosen: the web view then stays empty and hidden until one is.
        TargetUrl = wxString::FromUTF8(m_cloud_agent->get_cloud_login_url(strlang.ToStdString()));

        if (TargetUrl.empty())
            BOOST_LOG_TRIVIAL(info) << "login: no cloud server chosen";
        else
            BOOST_LOG_TRIVIAL(info) << "login url = " << TargetUrl.ToStdString();

        m_bbl_user_agent = wxString::Format("BBL-Slicer/v%s", wxGetApp().get_bbl_client_version());

        // Create the webview
        m_browser = WebView::CreateWebView(this, TargetUrl);
        if (m_browser == nullptr) {
            wxLogError("Could not init m_browser");
            return;
        }
        m_browser->Hide();
        m_browser->SetSize(0, 0);

        // The webview fills the dialog, so it follows the dialog when the user resizes it.
        // Plain SetSizer: the webview is still hidden and 0x0 here, so fitting would collapse the dialog;
        // the size is set explicitly below.
        auto* browser_sizer = new wxBoxSizer(wxVERTICAL);
        browser_sizer->Add(m_browser, 1, wxEXPAND);
        SetSizer(browser_sizer);

        // Connect the webview events
        Bind(wxEVT_WEBVIEW_NAVIGATING, &ZUserLogin::OnNavigationRequest, this, m_browser->GetId());
        Bind(wxEVT_WEBVIEW_NAVIGATED, &ZUserLogin::OnNavigationComplete, this, m_browser->GetId());
        Bind(wxEVT_WEBVIEW_LOADED, &ZUserLogin::OnDocumentLoaded, this, m_browser->GetId());
        Bind(wxEVT_WEBVIEW_ERROR, &ZUserLogin::OnError, this, m_browser->GetId());
        Bind(wxEVT_WEBVIEW_NEWWINDOW, &ZUserLogin::OnNewWindow, this, m_browser->GetId());
        Bind(wxEVT_WEBVIEW_TITLE_CHANGED, &ZUserLogin::OnTitleChanged, this, m_browser->GetId());
        Bind(wxEVT_WEBVIEW_FULLSCREEN_CHANGED, &ZUserLogin::OnFullScreenChanged, this, m_browser->GetId());
        Bind(wxEVT_WEBVIEW_SCRIPT_MESSAGE_RECEIVED, &ZUserLogin::OnScriptMessage, this, m_browser->GetId());

        wxBoxSizer* sizer = new wxBoxSizer(wxVERTICAL);
        add_server_row(sizer);
        sizer->Add(m_browser, 1, wxEXPAND);
        SetSizer(sizer);

        // UI
        SetTitle(_L("Login"));
        // Set a more sensible size for web browsing
        // The preferred size can exceed the work area (e.g. 840 DIP at 150% on a 1080p screen),
        // which would push the title bar off screen, so clamp it to the display the dialog is on.
        const wxRect work_area = wxDisplay(GetParent()).GetClientArea();
        const int    margin    = FromDIP(20);
        const wxSize max_size(std::max(1, work_area.GetWidth() - margin), std::max(1, work_area.GetHeight() - margin));

        const wxSize pSize = FromDIP(wxSize(650, 840));
        SetMinSize(wxSize(std::min(FromDIP(400), max_size.GetWidth()), std::min(FromDIP(400), max_size.GetHeight())));
        SetSize(wxSize(std::min(pSize.GetWidth(), max_size.GetWidth()), std::min(pSize.GetHeight(), max_size.GetHeight())));

        CentreOnParent();

        // Keep the whole dialog, title bar included, inside the work area.
        wxRect rect = GetRect();
        rect.x = std::max(work_area.GetLeft(), std::min(rect.x, work_area.GetRight() + 1 - rect.width));
        rect.y = std::max(work_area.GetTop(), std::min(rect.y, work_area.GetBottom() + 1 - rect.height));
        Move(rect.GetPosition());
    }
    wxGetApp().UpdateDlgDarkUI(this);
}

ZUserLogin::~ZUserLogin() {
    if (m_timer != NULL) {
        m_timer->Stop();
        delete m_timer;
        m_timer = NULL;
    }
}

void ZUserLogin::OnTimer(wxTimerEvent &event) {
    m_timer->Stop();

    if (m_networkOk == false)
    {
        ShowErrorPage();
    }
}

bool ZUserLogin::run() {
    m_timer = new wxTimer(this, NETWORK_OFFLINE_TIMER_ID);
    m_timer->Start(8000);

    if (this->ShowModal() == wxID_OK) {
        return true;
    } else {
        return false;
    }
}


void ZUserLogin::add_server_row(wxSizer* sizer)
{
    auto orca = std::dynamic_pointer_cast<OrcaCloudServiceAgent>(m_cloud_agent);
    if (!orca)
        return;

    auto* row = new wxBoxSizer(wxHORIZONTAL);
    // TRN Label of the field that holds the address of the cloud server to log in to.
    row->Add(new wxStaticText(this, wxID_ANY, _L("Server")), 0, wxALIGN_CENTER_VERTICAL | wxRIGHT, FromDIP(6));
    m_server_input = new ::TextInput(this, from_u8(orca->get_cloud_base_url()), "", "", wxDefaultPosition,
                                     wxSize(-1, FromDIP(30)), wxTE_PROCESS_ENTER);
#ifdef __WXOSX__
    m_server_input->GetTextCtrl()->OSXDisableAllSmartSubstitutions(); // no smart quotes or dashes in a URL
#endif
    m_server_input->SetToolTip(_L("Address of the cloud server, for example a self-hosted server. Plain http:// is allowed only for localhost."));
    row->Add(m_server_input, 1, wxALIGN_CENTER_VERTICAL | wxRIGHT, FromDIP(6));
    // TRN Button that switches the Login dialog to the cloud server typed in the field next to it.
    auto* use_button = new Button(this, _L_CONTEXT("Use", "Cloud server"));
    use_button->SetStyle(ButtonStyle::Confirm, ButtonType::Parameter);
    row->Add(use_button, 0, wxALIGN_CENTER_VERTICAL | wxRIGHT, FromDIP(6));
    // TRN Button that switches the Login dialog to OrcaCloud, the public cloud service of the OrcaSlicer project.
    auto* orca_cloud_button = new Button(this, _L("Use OrcaCloud"));
    orca_cloud_button->SetStyle(ButtonStyle::Regular, ButtonType::Parameter);
    row->Add(orca_cloud_button, 0, wxALIGN_CENTER_VERTICAL);

    m_server_input->Bind(wxEVT_TEXT_ENTER, [this](wxCommandEvent&) { use_typed_server(); });
    use_button->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) { use_typed_server(); });
    orca_cloud_button->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) { use_orca_cloud(); });

    sizer->Add(row, 0, wxEXPAND | wxALL, FromDIP(8));
    sizer->Add(new HyperLink(this, _L("How to run your own server"),
                             "https://github.com/dvystrcil/orca-config-cloud#8-run-it-yourself-with-docker-compose"),
               0, wxLEFT | wxRIGHT | wxBOTTOM, FromDIP(8));

    if (server_missing()) {
        m_choose_note = add_note(sizer,
            _L("Choose a cloud server to log in to. You can use this program without one.\n\n"
               "To use your own server, type its address and click \"Use\".\n"
               "To use OrcaCloud, click \"Use OrcaCloud\". It is a separate service that Quality-First Slicer (QFS) does not run."));
        m_choose_note->SetForegroundColour(StateColor::darkModeColorFor(wxColour("#262E30")));
    }

    // Preset sync is what a self-hosted server is for, and stealth mode turns it off. Say so,
    // but leave the choice to the user.
    if (wxGetApp().app_config->get_stealth_mode()) {
        Label* note = add_note(sizer, _L("Stealth mode is on: turn it off in Preferences to sync presets with the cloud."));
        note->SetForegroundColour(StateColor::darkModeColorFor(wxColour("#6B6B6B")));
    }
}

Label* ZUserLogin::add_note(wxSizer* sizer, const wxString& text)
{
    auto* note = new Label(this, GetFont(), text);
    sizer->Add(note, 0, wxLEFT | wxRIGHT | wxBOTTOM, FromDIP(8));
    // Wrap to the width the dialog really has. It can be less than the size asked for: some Linux
    // desktops draw the window border inside it. Skip() lets the dialog lay out the new height.
    Bind(wxEVT_SIZE, [this, note](wxSizeEvent& event) {
        note->Wrap(std::max(1, GetClientSize().GetWidth() - 2 * FromDIP(8)));
        event.Skip();
    });
    return note;
}

bool ZUserLogin::server_missing() const
{
    auto orca = std::dynamic_pointer_cast<OrcaCloudServiceAgent>(m_cloud_agent);
    return orca && !orca->has_server();
}

void ZUserLogin::use_orca_cloud()
{
    switch_server(OrcaCloudServiceAgent::default_urls(), choose_orca_cloud);
}

void ZUserLogin::use_typed_server()
{
    if (!m_server_input)
        return;
    const CloudServerUrlResult result = normalize_cloud_server_url(into_u8(m_server_input->GetTextCtrl()->GetValue()));
    wxString message;
    switch (result.error) {
    case CloudServerUrlError::None: break;
    case CloudServerUrlError::Empty: message = _L("Enter the address of the cloud server."); break;
    case CloudServerUrlError::BadScheme: message = _L("The server address must start with https://."); break;
    case CloudServerUrlError::InsecureHttp:
        message = _L("Use https:// for this server. Plain http:// is allowed only for localhost and 127.0.0.1.");
        break;
    case CloudServerUrlError::NoHost: message = _L("The server address has no host name."); break;
    case CloudServerUrlError::NotABaseUrl:
        message = _L("Enter only the server address, without a query, a fragment, a user name or spaces.");
        break;
    }
    if (!result.ok()) {
        MessageDialog dlg(this, message, _L("Server"), wxOK | wxICON_WARNING);
        dlg.ShowModal();
        return;
    }
    const CloudServerUrls next = CloudServerUrls::all(result.url);
    // OrcaCloud's own address typed in the field is the choice of OrcaCloud: its API and login are
    // on other hosts than its web pages.
    if (!server_change_needs_sign_out(next, CloudServerUrls::all(OrcaCloudServiceAgent::default_urls().cloud))) {
        use_orca_cloud();
        return;
    }
    switch_server(next, [&next](AppConfig& config) { set_cloud_server_url(config, next.cloud); });
}

void ZUserLogin::switch_server(const CloudServerUrls& next, const std::function<void(AppConfig&)>& save_choice)
{
    auto orca = std::dynamic_pointer_cast<OrcaCloudServiceAgent>(m_cloud_agent);
    if (!orca || !m_server_input)
        return;

    AppConfig* config = wxGetApp().app_config;
    if (!server_change_needs_sign_out(orca->current_urls(), next)) {
        // Same servers: keep the session and the page.
        save_choice(*config);
        config->save();
        m_server_input->GetTextCtrl()->ChangeValue(from_u8(orca->get_cloud_base_url()));
        return;
    }

    // The session's access and refresh tokens were issued by the old server and must never be
    // sent to the new one, so sign out before the URLs change. This is the app's normal sign-out
    // (it also tells the old server and resets the cloud pane). The agent call after it wipes a
    // stored token too when no session is live; any logout request it makes still goes to the
    // old server, since the URLs change only after it.
    if (m_cloud_agent->is_user_login())
        wxGetApp().request_user_logout(ORCA_CLOUD_PROVIDER, /*user_initiated=*/true);
    m_cloud_agent->user_logout(/*request=*/true);

    save_choice(*config);
    config->save();

    // The agent reads the URLs only when it is created; read them again so the new server
    // takes effect without a restart.
    orca->configure_urls(config);
    m_server_input->GetTextCtrl()->ChangeValue(from_u8(orca->get_cloud_base_url()));
    BOOST_LOG_TRIVIAL(info) << "login: cloud server set to " << orca->get_cloud_base_url();
    if (m_choose_note)
        m_choose_note->Hide();
    reload_login_page();
}

void ZUserLogin::reload_login_page()
{
    wxString strlang = wxGetApp().current_language_code_safe();
    strlang.Replace("_", "-");
    TargetUrl   = wxString::FromUTF8(m_cloud_agent->get_cloud_login_url(strlang.ToStdString()));
    m_networkOk = false;
    if (m_timer)
        m_timer->Start(8000, wxTIMER_ONE_SHOT);
    load_url(TargetUrl);
}

void ZUserLogin::load_url(wxString &url)
{
    m_browser->LoadURL(url);
    m_browser->SetFocus();
    UpdateState();
}


/**
 * Method that retrieves the current state from the web control and updates
 * the GUI the reflect this current state.
 */
void ZUserLogin::UpdateState()
{
    // SetTitle(m_browser->GetCurrentTitle());
}

void ZUserLogin::OnIdle(wxIdleEvent &WXUNUSED(evt))
{
    if (m_browser->IsBusy()) {
        wxSetCursor(wxCURSOR_ARROWWAIT);
    } else {
        wxSetCursor(wxNullCursor);
    }
}

// void ZUserLogin::OnClose(wxCloseEvent& evt)
//{
//    this->Hide();
//}

/**
 * Callback invoked when there is a request to load a new page (for instance
 * when the user clicks a link)
 */
void ZUserLogin::OnNavigationRequest(wxWebViewEvent &evt)
{
    //wxLogMessage("%s", "Navigation request to '" + evt.GetURL() + "'(target='" + evt.GetTarget() + "')");

    UpdateState();
}

/**
 * Callback invoked when a navigation request was accepted
 */
void ZUserLogin::OnNavigationComplete(wxWebViewEvent &evt)
{
    // wxLogMessage("%s", "Navigation complete; url='" + evt.GetURL() + "'");
    // Some web views report the empty start page too. Keep the note on how to choose visible.
    if (!server_missing()) {
        m_browser->Show();
        Layout();
    }
    UpdateState();
}

/**
 * Callback invoked when a page is finished loading
 */
void ZUserLogin::OnDocumentLoaded(wxWebViewEvent &evt)
{
    // Only notify if the document is the main frame, not a subframe
    wxString tmpUrl = evt.GetURL();
    std::string strHost = m_cloud_agent->get_cloud_service_host();

    if (tmpUrl.StartsWith("file://") || tmpUrl.Contains(strHost)) {
        m_networkOk = true;
        // wxLogMessage("%s", "Document loaded; url='" + evt.GetURL() + "'");
    }

    UpdateState();
}

/**
 * On new window, we veto to stop extra windows appearing
 */
void ZUserLogin::OnNewWindow(wxWebViewEvent &evt)
{
    wxString flag = " (other)";

    if (evt.GetNavigationAction() == wxWEBVIEW_NAV_ACTION_USER) { flag = " (user)"; }

    // wxLogMessage("%s", "New window; url='" + evt.GetURL() + "'" + flag);

    // If we handle new window events then just load them in this window as we
    // are a single window browser
    m_browser->LoadURL(evt.GetURL());

    UpdateState();
}

void ZUserLogin::OnTitleChanged(wxWebViewEvent &evt)
{
    // SetTitle(evt.GetString());
    // wxLogMessage("%s", "Title changed; title='" + evt.GetString() + "'");
}

void ZUserLogin::OnFullScreenChanged(wxWebViewEvent &evt)
{
    // wxLogMessage("Full screen changed; status = %d", evt.GetInt());
    ShowFullScreen(evt.GetInt() != 0);
}

void ZUserLogin::OnScriptMessage(wxWebViewEvent &evt)
{
    wxString str_input = evt.GetString();

    try {
        json j = json::parse(into_u8(str_input));
        wxString strCmd = j["command"];
        
        if (m_cloud_agent && strCmd == "get_login_cmd") {
            // Return login config (backend_url, apikey, pkce)
            // WebView handles provider selection internally
            std::string login_cmd = m_cloud_agent->build_login_cmd();
            m_loopback_port       = 0;
            try {
                json cfg = json::parse(login_cmd);
                if (cfg.contains("pkce")) {
                    const auto& pkce = cfg["pkce"];
                    if (pkce.contains("loopback_port")) {
                        if (pkce["loopback_port"].is_number_integer()) {
                            m_loopback_port = pkce["loopback_port"].get<int>();
                        } else if (pkce["loopback_port"].is_string()) {
                            m_loopback_port = std::stoi(pkce["loopback_port"].get<std::string>());
                        }
                    }

                    if (m_loopback_port <= 0 && pkce.contains("redirect_uri") && pkce["redirect_uri"].is_string()) {
                        const std::string redirect_uri = pkce["redirect_uri"].get<std::string>();
                        const char*       prefixes[]   = {"localhost:", "127.0.0.1:"};
                        for (const char* prefix : prefixes) {
                            auto start = redirect_uri.find(prefix);
                            if (start == std::string::npos)
                                continue;
                            start += strlen(prefix);
                            auto        end      = redirect_uri.find('/', start);
                            std::string port_str = redirect_uri.substr(start, end - start);
                            try {
                                m_loopback_port = std::stoi(port_str);
                            } catch (...) {
                                m_loopback_port = 0;
                            }
                            break;
                        }
                    }
                }
            } catch (...) {
                m_loopback_port = 0;
            }
            wxString str_js = wxString::FromUTF8("window.postMessage(") + wxString::FromUTF8(login_cmd.c_str()) +
                              wxString::FromUTF8(", '*')");
            this->RunScript(str_js);
            return;
        }

        if (strCmd == "autotest_token")
        {
            m_AutotestToken = j["data"]["token"];
        }
        if (strCmd == "user_ticket_login") {
            auto* agent = wxGetApp().getAgent();
            if (!agent || !m_cloud_agent || !j.contains("data") || !j["data"].is_object() || !j["data"].contains("ticket")) {
                wxMessageBox(_L("Login failed. Please try again."), _L("Login"), wxICON_WARNING);
                return;
            }

            const auto  provider = m_cloud_agent->get_id();
            std::string ticket   = j["data"]["ticket"].get<std::string>();

            unsigned int token_http_code = 0;
            std::string  token_body;
            int          token_result = agent->get_my_token(ticket, &token_http_code, &token_body, provider);
            if (token_result != 0) {
                BOOST_LOG_TRIVIAL(warning) << "embedded_login: get_my_token failed, http_code=" << token_http_code;
                wxMessageBox(_L("Login failed. Please try again."), _L("Login"), wxICON_WARNING);
                return;
            }

            std::string access_token;
            std::string refresh_token;
            std::string expires_in_str;
            std::string refresh_expires_in_str;
            try {
                json token_j = json::parse(token_body);
                if (token_j.contains("accessToken"))
                    access_token = token_j["accessToken"].get<std::string>();
                if (token_j.contains("refreshToken"))
                    refresh_token = token_j["refreshToken"].get<std::string>();
                if (token_j.contains("expiresIn"))
                    expires_in_str = std::to_string(token_j["expiresIn"].get<double>());
                if (token_j.contains("refreshExpiresIn"))
                    refresh_expires_in_str = std::to_string(token_j["refreshExpiresIn"].get<double>());
            } catch (...) {
                wxMessageBox(_L("Login failed. Please try again."), _L("Login"), wxICON_WARNING);
                return;
            }

            if (access_token.empty()) {
                wxMessageBox(_L("Login failed. Please try again."), _L("Login"), wxICON_WARNING);
                return;
            }

            unsigned int profile_http_code = 0;
            std::string  profile_body;
            int          profile_result = agent->get_my_profile(access_token, &profile_http_code, &profile_body, provider);
            if (profile_result != 0) {
                BOOST_LOG_TRIVIAL(warning) << "embedded_login: get_my_profile failed, http_code=" << profile_http_code;
                wxMessageBox(_L("Login failed. Please try again."), _L("Login"), wxICON_WARNING);
                return;
            }

            std::string user_id;
            std::string user_name;
            std::string user_account;
            std::string user_avatar;
            try {
                json user_j = json::parse(profile_body);
                if (user_j.contains("uidStr"))
                    user_id = user_j["uidStr"].get<std::string>();
                if (user_j.contains("name"))
                    user_name = user_j["name"].get<std::string>();
                if (user_j.contains("avatar"))
                    user_avatar = user_j["avatar"].get<std::string>();
                if (user_j.contains("account"))
                    user_account = user_j["account"].get<std::string>();
            } catch (...) {
                BOOST_LOG_TRIVIAL(warning) << "embedded_login: profile JSON parse failed";
            }

            json login_j;
            login_j["command"]                   = "user_login";
            login_j["data"]["autotest_token"]    = m_AutotestToken;
            login_j["data"]["refresh_token"]     = refresh_token;
            login_j["data"]["token"]             = access_token;
            login_j["data"]["expires_in"]        = expires_in_str;
            login_j["data"]["refresh_expires_in"] = refresh_expires_in_str;
            login_j["data"]["user"]["uid"]       = user_id;
            login_j["data"]["user"]["name"]      = user_name;
            login_j["data"]["user"]["account"]   = user_account;
            login_j["data"]["user"]["avatar"]    = user_avatar;
            std::string message_json = login_j.dump();

            // End modal dialog first to unblock event loop before processing callbacks
            EndModal(wxID_OK);

            // Handle message after modal dialog ends to avoid deadlock
            // Use wxTheApp->CallAfter to ensure it runs after modal loop exits
            wxTheApp->CallAfter([message_json, provider]() { wxGetApp().handle_script_message(message_json, provider); });
        }
        else if (strCmd == "user_login") {
            j["data"]["autotest_token"] = m_AutotestToken;
            std::string message_json = j.dump();

            // End modal dialog first to unblock event loop before processing callbacks
            EndModal(wxID_OK);

            // Handle message after modal dialog ends to avoid deadlock
            // Use wxTheApp->CallAfter to ensure it runs after modal loop exits
            const auto provider = m_cloud_agent->get_id();
            wxTheApp->CallAfter([message_json, provider]() { wxGetApp().handle_script_message(message_json, provider); });
        }
        else if (strCmd == "get_localhost_url") {
            int loopback_port = ensure_loopback_port();
            std::string sequence_id = j["sequence_id"].get<std::string>();
            CallAfter([this, sequence_id] {
                json ack_j;
                ack_j["command"] = "get_localhost_url";
                int loopback_port = m_loopback_port > 0 ? m_loopback_port : LOCALHOST_PORT;
                ack_j["response"]["base_url"] = std::string(LOCALHOST_URL) + std::to_string(loopback_port);
                ack_j["response"]["result"] = "success";
                ack_j["sequence_id"] = sequence_id;
                wxString str_js = wxString::Format("window.postMessage(%s)", ack_j.dump());
                this->RunScript(str_js);
            });
        }
        else if (strCmd == "thirdparty_login") {
            if (j["data"].contains("url")) {
                std::string jump_url = j["data"]["url"].get<std::string>();
                int loopback_port = ensure_loopback_port();
                jump_url = rewrite_loopback_url(jump_url, loopback_port);
                CallAfter([jump_url] {
                    wxString url = wxString::FromUTF8(jump_url);
                    wxLaunchDefaultBrowser(url);
                    });
            }
        }
        else if (strCmd == "new_webpage") {
            if (j["data"].contains("url")) {
                std::string jump_url = j["data"]["url"].get<std::string>();
                CallAfter([jump_url] {
                    wxString url = wxString::FromUTF8(jump_url);
                    wxLaunchDefaultBrowser(url);
                    });
            }
            return;
        }
    } catch (std::exception &e) {
        wxMessageBox(e.what(), _L("parse json failed"), wxICON_WARNING);
        Close();
    }
}

void ZUserLogin::RunScript(const wxString &javascript)
{
    // Remember the script we run in any case, so the next time the user opens
    // the "Run Script" dialog box, it is shown there for convenient updating.
    m_javascript = javascript;

    if (!m_browser) return;

    WebView::RunScript(m_browser, javascript);
}
#if wxUSE_WEBVIEW_IE
void ZUserLogin::OnRunScriptObjectWithEmulationLevel(wxCommandEvent &WXUNUSED(evt))
{
    wxWebViewIE::MSWSetModernEmulationLevel();
    RunScript("function f(){var person = new Object();person.name = 'Foo'; \
    person.lastName = 'Bar';return person;}f();");
    wxWebViewIE::MSWSetModernEmulationLevel(false);
}

void ZUserLogin::OnRunScriptDateWithEmulationLevel(wxCommandEvent &WXUNUSED(evt))
{
    wxWebViewIE::MSWSetModernEmulationLevel();
    RunScript("function f(){var d = new Date('10/08/2017 21:30:40'); \
    var tzoffset = d.getTimezoneOffset() * 60000; return \
    new Date(d.getTime() - tzoffset);}f();");
    wxWebViewIE::MSWSetModernEmulationLevel(false);
}

void ZUserLogin::OnRunScriptArrayWithEmulationLevel(wxCommandEvent &WXUNUSED(evt))
{
    wxWebViewIE::MSWSetModernEmulationLevel();
    RunScript("function f(){ return [\"foo\", \"bar\"]; }f();");
    wxWebViewIE::MSWSetModernEmulationLevel(false);
}
#endif

/**
 * Callback invoked when a loading error occurs
 */
void ZUserLogin::OnError(wxWebViewEvent &evt)
{
#define WX_ERROR_CASE(type) \
    case type: category = #type; break;

    wxString category;
    switch (evt.GetInt()) {
        WX_ERROR_CASE(wxWEBVIEW_NAV_ERR_CONNECTION);
        WX_ERROR_CASE(wxWEBVIEW_NAV_ERR_CERTIFICATE);
        WX_ERROR_CASE(wxWEBVIEW_NAV_ERR_AUTH);
        WX_ERROR_CASE(wxWEBVIEW_NAV_ERR_SECURITY);
        WX_ERROR_CASE(wxWEBVIEW_NAV_ERR_NOT_FOUND);
        WX_ERROR_CASE(wxWEBVIEW_NAV_ERR_REQUEST);
        WX_ERROR_CASE(wxWEBVIEW_NAV_ERR_USER_CANCELLED);
        WX_ERROR_CASE(wxWEBVIEW_NAV_ERR_OTHER);
    }

    if( evt.GetInt()==wxWEBVIEW_NAV_ERR_CONNECTION )
    {
        if(m_timer!=NULL)
            m_timer->Stop();

        if (m_networkOk==false)
            ShowErrorPage();
    }

    // wxLogMessage("%s", "Error; url='" + evt.GetURL() + "', error='" +
    // category + " (" + evt.GetString() + ")'");

    // Show the info bar with an error
    // m_info->ShowMessage(_L("An error occurred loading ") + evt.GetURL() +
    // "\n" + "'" + category + "'", wxICON_ERROR);

    UpdateState();
}

void ZUserLogin::OnScriptResponseMessage(wxCommandEvent &WXUNUSED(evt))
{
    // if (!m_response_js.empty())
    //{
    //    RunScript(m_response_js);
    //}

    // RunScript("This is a message to Web!");
    // RunScript("postMessage(\"AABBCCDD\");");
}

bool  ZUserLogin::ShowErrorPage()
{
    wxString ErrortUrl = file_url_from_path(boost::filesystem::path(resources_dir()) / "web/login/error.html");
    load_url(ErrortUrl);

    return true;
}


}} // namespace Slic3r::GUI
