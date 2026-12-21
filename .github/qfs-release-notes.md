**Quality-First Slicer (QFS) @QFS_VERSION@**: a fork of [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer) @ORCA_VERSION@, built from tag `@TAG@`.

QFS is not an official OrcaSlicer release. Report problems to [dvystrcil/OrcaSlicer](https://github.com/dvystrcil/OrcaSlicer/issues), not to upstream OrcaSlicer.
The project's goals and decisions are in [quality-first-slicer](https://github.com/dvystrcil/quality-first-slicer#readme).

## Download

This release is for **Linux x86_64 only**. There are no Windows, macOS or ARM builds.

1. Download `@APPIMAGE@` and `@APPIMAGE@.sha256` into the same folder.
2. Check the download: `sha256sum -c @APPIMAGE@.sha256`
3. Make it executable: `chmod +x @APPIMAGE@`
4. Run it: `./@APPIMAGE@`

## What QFS adds to stock OrcaSlicer @ORCA_VERSION@

- **Outer-wall speed and acceleration caps per filament.** The filament's "Setting Overrides" page has an "Outer wall" group with two settings: a maximum outer-wall speed and a maximum outer-wall acceleration. The outer wall prints at the lower of the process value and the cap. Both settings are off by default, and when they are off the G-code does not change.
- **Custom dark-mode colours from a `theme.json` file.** Make the file from a VS Code theme with [theme-guide](https://github.com/dvystrcil/theme-guide) (`bin/vscode-theme-to-orca.py`, or its web page). Put it in the configuration folder (Help → Show Configuration Folder) and restart QFS. The colours show only in dark mode. On Linux, dark mode follows your desktop's GTK theme: there is no "Enable dark Mode" setting in Preferences. The 3D view and icons stay stock.
- **A Server field in the Login dialog, for a self-hosted cloud.** You can sync presets with your own [orca-config-cloud](https://github.com/dvystrcil/orca-config-cloud) server in place of OrcaCloud:
  1. Open the Login dialog.
  2. Type your server's URL in the Server field. Use `https://` (`http://` is accepted only for `localhost` or `127.0.0.1`).
  3. Click "Use". QFS reloads the login page from your server.
  4. Sign in.
  To go back to OrcaCloud, click "Reset to OrcaCloud". Preset sync needs stealth mode off.
- **A fix for a CLI crash.** The command line no longer crashes (segmentation fault) on a project whose presets leave out the filament diameter.

## Configuration folder

<!-- TODO(director): when https://github.com/dvystrcil/OrcaSlicer/issues/19 is in this release, replace this section with the QFS folder name, and remove this comment. -->
This release uses the **same configuration folder as stock OrcaSlicer**. A separate QFS folder is planned in [#19](https://github.com/dvystrcil/OrcaSlicer/issues/19).
Presets and settings you change in QFS also change in stock OrcaSlicer. Back up the folder (Help → Show Configuration Folder) before you run QFS for the first time.

## Licence

QFS is OrcaSlicer with changes, and is distributed under the same licence: [GNU AGPL v3](https://github.com/dvystrcil/OrcaSlicer/blob/@TAG@/LICENSE.txt). The source for this build is the tag `@TAG@` in [dvystrcil/OrcaSlicer](https://github.com/dvystrcil/OrcaSlicer/tree/@TAG@).
