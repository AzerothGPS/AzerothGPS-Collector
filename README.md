# AzerothGPS Collector

A small Windows app for players who chose **Collector** in AzerothGPS (Options > General > Data volunteer). It
sends what your game collected to azerothgps.com by itself, so you don't have to upload it on the website.

- **On by default**: installing the app is the opt-in, so "Send my collected data automatically" starts on. Turn it off, or use the pause switch, any time.
- **What's sent**: each NPC's id, name, title, level, type and how it reacts to you, where and when you saw it, what
  its windows showed when you opened them (rares and bosses too); crafting stations, mailboxes, meeting stones,
  portals and where they took you; spots where your route suddenly turned back; and your Report a Problem reports. **Never** your account, character names,
  chat, guild, realm, items or finds. An anonymous install id (random, made on first start) and, only if you type one,
  a name to thank on the website.
- **Reads only** the collected part of AzerothGPS's saved file (`WTF\Account\<account>\SavedVariables\AzerothGPS.lua`),
  and only when the game isn't writing it. It never changes anything in your game folder.
- **Every upload is listed** with its id and a Delete button (or delete one on azerothgps.com/contribute).
- **Updates itself** when it starts (a switch turns that off): it reads this repo's latest release and checks the new
  version against the release's SHA256SUMS before using it. An installed copy runs the new Setup exe silently; a
  portable copy swaps in the new zip and keeps the previous version to fall back on.

## Download

From [Releases](https://github.com/AzerothGPS/AzerothGPS-Collector/releases):

- **`AzerothGPS-Collector-Setup-<version>.exe`**: the installer. It installs the app for your Windows account (no admin
  needed) in `%LOCALAPPDATA%\Programs\AzerothGPS Collector`, with a Start menu shortcut, an optional desktop shortcut and
  an uninstaller in Apps & features. Installing over an older version keeps your settings.
- **`AzerothGPS-Collector-<version>.zip`**: the portable copy. Unzip it anywhere and run `AzerothGPS Collector.exe`.

Your settings and upload log are kept in `%LOCALAPPDATA%\AzerothGPS Collector`, apart from the app itself.

**The app is not code-signed.** Windows SmartScreen may say "Windows protected your PC" the first time: choose
**More info**, then **Run anyway**. Each release lists the SHA-256 of both downloads in `SHA256SUMS` if you want to
check them.

## Build

Windows and Python 3.14: `pip install -r requirements-build.txt`, then `python tools/build_exe.py`
(dist\AzerothGPS Collector\AzerothGPS Collector.exe). Tests: `python -m pytest tests`.
The installer: [Inno Setup 6](https://jrsoftware.org/isinfo.php), then
`ISCC /DAppVersion=<version> tools\installer.iss` (dist\AzerothGPS-Collector-Setup-<version>.exe).

Releases are built by GitHub Actions (`.github/workflows/release.yml`) when a `v<version>` tag is pushed.
