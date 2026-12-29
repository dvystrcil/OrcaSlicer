**Quality-First Slicer (QFS) @QFS_VERSION@**: a fork of [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer) @ORCA_VERSION@, built from tag `@TAG@`.

QFS is not an official OrcaSlicer release. Report problems to [dvystrcil/OrcaSlicer](https://github.com/dvystrcil/OrcaSlicer/issues), not to upstream OrcaSlicer.
The project's goals and decisions are in [quality-first-slicer](https://github.com/dvystrcil/quality-first-slicer#readme).

## What changed

@CHANGES@

## Download

This release is for **Linux x86_64** and **Windows x64**. There are no macOS or ARM builds.

### Linux

1. Download `@APPIMAGE@` and `@APPIMAGE@.sha256` into the same folder.
2. Check the download: `sha256sum -c @APPIMAGE@.sha256`
3. Make it executable: `chmod +x @APPIMAGE@`
4. Run it: `./@APPIMAGE@`

### Windows (first test version)

**The Windows version is new.** Its automatic tests pass, but it has had little or no use on real PCs. If you also use stock OrcaSlicer, back up `%APPDATA%\OrcaSlicer` first. Check the G-code before you print.

1. Download `@WINZIP@` and `@WINZIP@.sha256` into the same folder.
2. Check the download. In PowerShell, run `Get-FileHash @WINZIP@`. The result must be the same as in the `.sha256` file.
3. Unpack the zip into a new folder. Do not unpack it over stock OrcaSlicer.
4. Open the folder `QualityFirstSlicer` and start `orca-slicer.exe`.

- Windows can warn about an unknown publisher, because the program is not signed. If the checksum is right, choose "More info", then "Run anyway".
- There is no installer. To remove QFS, delete the folder. Your settings stay in `%APPDATA%\QualityFirstSlicer`, and browser data in `%LOCALAPPDATA%\QualityFirstSlicer`.
- Some pages need Microsoft's WebView2 Runtime. Windows 11 has it. On Windows 10, install it from [Microsoft](https://developer.microsoft.com/microsoft-edge/webview2/) if a page stays empty.

## What QFS adds to stock OrcaSlicer @ORCA_VERSION@

- **Outer-wall speed and acceleration caps per filament.** The filament's "Setting Overrides" page has an "Outer wall" group with two settings: a maximum outer-wall speed and a maximum outer-wall acceleration. The outer wall prints at the lower of the process value and the cap. Both settings are off by default, and when they are off the G-code does not change.
- **Custom dark-mode colours from a `theme.json` file.** Make the file from a VS Code theme with [theme-guide](https://github.com/dvystrcil/theme-guide) (`bin/vscode-theme-to-orca.py`, or its web page). Put it in the configuration folder (Help → Show Configuration Folder) and restart QFS. The colours show only in dark mode. On Linux, you turn dark mode on in Preferences: see the next item. The 3D view and icons stay stock.
- **Dark mode choice on Linux.** Preferences → General → "Dark mode" has three options: "Follow system" uses the light or dark mode of your desktop, "Light" and "Dark" always use that mode. The change is immediate, also in native windows such as the file picker, and QFS keeps it for the next start. "Follow system" is the default, so nothing changes until you choose. If your desktop theme has no dark or light version, native windows use GTK's own Adwaita theme.
- **You choose the cloud server. Signing in is optional.** QFS works without an account. The Login dialog starts with no server chosen, and QFS contacts no cloud server until you choose one:
  - **Your own server.** Run [orca-config-cloud](https://github.com/dvystrcil/orca-config-cloud#8-run-it-yourself-with-docker-compose), type its address in the Server field and click "Use". Use `https://` (`http://` is accepted only for `localhost` or `127.0.0.1`).
  - **OrcaCloud.** Click "Use OrcaCloud". OrcaCloud is a separate service. The QFS project does not run it.

  If you were signed in before this update, you stay signed in to the same server. Preset sync needs stealth mode off.
- **Clearer upload errors for Klipper printers.** When Moonraker cannot save an uploaded file, QFS names the cause and what to do: the printer's storage is full or read-only, a folder is missing, the permissions are wrong, or the file name is too long. The server's own message stays below it.
- **A warning before an upload that does not fit.** QFS asks a Klipper printer (Moonraker) for its free space before it uploads. If the G-code file is larger, QFS shows both sizes and lets you cancel or upload anyway. A printer that does not report its free space gets the upload as before.
- **Its own update check.** QFS looks for new QFS releases, not for new versions of stock OrcaSlicer. See [Update check](#update-check).
- **No contact with Bambu Lab at the start unless you have a Bambu Lab printer.** Stock OrcaSlicer asks Bambu Lab's server for updates at each start, whatever printer you use, unless stealth mode is on. See [Bambu Lab update check](#bambu-lab-update-check).
- **One network option per service.** Choose in Preferences → Online which services QFS may contact by itself. Each option says which server it uses and what QFS sends. See [Network access](#network-access).
- **Its own name in the About window.** Help → About shows the QFS version, says that QFS is a modified version of OrcaSlicer, and links to the place to report QFS problems.
- **A fix for a CLI crash.** The command line no longer crashes (segmentation fault) on a project whose presets leave out the filament diameter.

## Configuration folder

QFS keeps its **own configuration folder**, apart from stock OrcaSlicer, so you can run both on the same computer:

| System | QFS folder | Stock OrcaSlicer folder (not touched) |
|---|---|---|
| Linux | `~/.config/QualityFirstSlicer` | `~/.config/OrcaSlicer` |
| Windows | `%APPDATA%\QualityFirstSlicer` | `%APPDATA%\OrcaSlicer` |
| macOS | `~/Library/Application Support/QualityFirstSlicer` | `~/Library/Application Support/OrcaSlicer` |

- The first start shows the setup wizard. QFS does not copy your stock presets.
- To use your presets, export them from stock OrcaSlicer and import them in QFS. If they are on a cloud server, choose that server in the Login dialog and sign in.
- QFS keeps its own cloud sign-in. Signing in or out in QFS does not sign stock OrcaSlicer in or out.
- `--datadir <folder>` still chooses any other folder.

**Windows: files and web links.** QFS does not take over the file types (3MF, DRC, STL, STEP) or the `orcaslicer://` links of stock OrcaSlicer. To open them with QFS, turn them on in Preferences → Associate. If both programs have a file type turned on, stock OrcaSlicer takes it back at its next start, and QFS then turns its own option off. QFS up to 2.5.4-5 did take them over: to give them back, start stock OrcaSlicer once.

## Network access

Preferences → Online → "Network access" has one option for each service that QFS contacts by itself:

| Option | Server | What QFS sends | At first |
|---|---|---|---|
| **Stealth mode** | all of them | Nothing: it blocks every service below, whatever you select there, and logs you out of the cloud | Off |
| **Check for QFS updates** | `api.github.com` | The program name and version | On |
| **Update printer profiles** | `check-version.orcaslicer.com` | Printer vendor names, the versions of their profiles and the OrcaSlicer version | On |
| **Sync my presets** | The cloud server you chose | Your own printer, filament and process presets | Off, until you say yes after you log in |
| **Bambu Lab services** | `api.bambulab.com` or `api.bambulab.cn`, and `e.bambulab.com` | The versions of the configuration files and the network plug-in, the printer type and error codes | On only with a Bambu Lab printer |

- **An option covers what QFS does by itself.** What you ask for still runs, such as Help → Check for Updates.
- **While you are logged in**, QFS contacts your cloud server at each start, also with "Sync my presets" off: it renews the login and gets your plug-in and printer lists. Log out to stop that.
- **Plug-ins are not fully covered.** Python plug-ins and the Bambu network plug-in can make their own connections.
- **After the update**, stealth mode and preset sync keep the values you had.
- **"Update printer profiles" is the old setting "Update built-in presets automatically".** In earlier versions that setting did nothing. If you turned it off before, the automatic profile updates now stop. Turn it on to get them again.

## Update check

At each start, and when you choose Help → Check for Updates, QFS asks GitHub (`api.github.com`) for the list of QFS releases.

- **What it sends:** a normal web request that names the program and its OrcaSlicer version (`OrcaSlicer/@ORCA_VERSION@`). It sends no install ID and nothing about your computer. As with every web request, GitHub sees your IP address.
- **Stealth mode, or turning off [Check for QFS updates](#network-access),** stops the check at start. Help → Check for Updates still works.
- **Printer profile updates are separate.** They still come from OrcaSlicer's server (`check-version.orcaslicer.com`), which receives printer vendor names, installed profile versions and the OrcaSlicer version. The automatic check is off in stealth mode, and when [Update printer profiles](#network-access) is off.

## Bambu Lab update check

If you selected a Bambu Lab printer in the setup wizard, QFS asks Bambu Lab's server at each start for newer printer configuration files. The server is `api.bambulab.com`, or `api.bambulab.cn` if your region is China. Without a Bambu Lab printer, QFS does not make this check.

- **What it sends:** a normal web request with the version of the configuration files, and the program and its OrcaSlicer version (`OrcaSlicer/@ORCA_VERSION@`). It sends no device ID and no account details. As with every web request, Bambu Lab sees your IP address.
- **With the Bambu network plugin installed**, QFS sends a second request with the plugin version, to find a newer plugin. The plugin is Bambu Lab's own program and can make its own connections.
- **Stealth mode, or turning off [Bambu Lab services](#network-access),** stops these checks. If you turn the option on yourself, QFS makes them also without a Bambu Lab printer.

**Signing in to your own server or to OrcaCloud does not contact Bambu Lab.** Stock OrcaSlicer asks Bambu Lab's server for its privacy policy version at every sign-in, whatever cloud server you use. QFS asks only when you sign in to Bambu Lab's own cloud.

## Printers with old web servers

QFS makes its secure connections (`https://`) with OpenSSL 3.5. Earlier versions used OpenSSL 1.1.1, which gets no security fixes any more. Printers on plain `http://` are not affected.

- **TLS 1.0 and 1.1 do not work any more.** A printer or print server that has nothing newer cannot be reached over `https://`. Update its firmware or web server. If you cannot, use its `http://` address if it has one, but only on a network you trust: the connection is then not encrypted.
- **Servers without "secure renegotiation" (RFC 5746) do not work any more.** That is software from before about 2010. The same steps help.
- **Old keys still work.** QFS still accepts 1024-bit keys, so that printers on your own network stay reachable.

## Licence

QFS is OrcaSlicer with changes, and is distributed under the same licence: [GNU AGPL v3](https://github.com/dvystrcil/OrcaSlicer/blob/@TAG@/LICENSE.txt). The source for this build is the tag `@TAG@` in [dvystrcil/OrcaSlicer](https://github.com/dvystrcil/OrcaSlicer/tree/@TAG@).

QFS bundles third-party libraries. Their licence texts and notices are in the AppImage under `share/licenses/`, one folder per component, with a `README.txt` that explains the layout. To read them, unpack the AppImage: `./@APPIMAGE@ --appimage-extract 'share/licenses/*'`. The files are then in `squashfs-root/share/licenses/`. In the Windows zip they are in `QualityFirstSlicer\licenses\`. Where the source of the bundled libraries is:

- **Built for QFS:** the tag [`@TAG@`](https://github.com/dvystrcil/OrcaSlicer/tree/@TAG@). The `deps/` recipes pin each library's source, and `deps_src/` holds the vendored ones.
- **FFmpeg**, which is one of them: under the GNU LGPL 3 or later on Linux, because it contains OpenSSL there, and under the GNU LGPL 2.1 or later on Windows. The texts are in the folder `FFMPEG` of the licences.
- **From Ubuntu packages, Linux only** (for example libmspack, SQLite and zlib): `share/licenses/SYSTEM-PACKAGES.txt` names each source package, its version and its source page. The source of libmspack (GNU LGPL 2.1) is also attached to this release: the `libmspack_*` files.
- **From Microsoft, Windows only:** `WebView2Loader.dll` and the Visual C++ runtime are Microsoft's own files, under Microsoft's terms (folders `WebView2` and `MSVC-Runtime` of the licences).
- **`uv`**, a prebuilt program for installing Python packages: [astral-sh/uv](https://github.com/astral-sh/uv).

QFS makes use of facilities provided by the Open CASCADE Technology software (OCCT 7.6.1), under the GNU LGPL 2.1 with the Open CASCADE exception. Its licence, exception and notices are in the folder `OCCT` of the licences.

HarmonyOS Sans Fonts are used in QFS (copyright 2021 Huawei Device Co., Ltd.). The files are unmodified. Their licence agreement is in the folder `fonts/HarmonyOS_Sans` of the licences.
