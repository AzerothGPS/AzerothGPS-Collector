# AzerothGPS Collector

A small Windows app for players who chose **Collector** in AzerothGPS (Options > General > Data volunteer). It
sends what your game collected to azerothgps.com by itself, so you don't have to upload it on the website.

- **On by default**: installing the app is the opt-in, so "Send my collected data automatically" starts on. Turn it off, or use the pause switch, any time.
- **What's sent**: each NPC's id, name, title, level, type and how it reacts to you, where and when you saw it, what
  its windows showed when you opened them (rares and bosses too); crafting stations, libraries, barbers, guild vaults,
  mailboxes, meeting stones, portals and where they took you; spots where your route suddenly turned back; and your Report a Problem reports. **Never** your account, character names,
  chat, guild, realm, items or finds. An anonymous install id (random, made on first start) and, only if you type one,
  a name to thank on the website.
- **Reads only** the collected part of AzerothGPS's saved file (`WTF\Account\<account>\SavedVariables\AzerothGPS.lua`),
  and only when the game isn't writing it. In your game folder it writes only one small file,
  `Interface\AddOns\AzerothGPS\CollectorSeen.lua`, after each upload: AzerothGPS (1.4.10 and up) then knows your
  data was sent, skips the upload reminder and lets go of what's been sent. It never changes your saved files.
- **Sends in batches**: every logout, reload or character swap saves your data again, so the app waits between
  uploads. Overview > Sending > "Send at most every": Right away, 15 minutes (the default), 1 hour, or When I close
  the game (it sends once WoW Forever's client has exited). "Or sooner when this many records are waiting" (300 by
  default; blank or 0 turns it off) sends early. The line below says when the next send is and how many records wait;
  Send Now sends at once. The site still allows 6 uploads an hour and 20 a day from one connection.
- **Every upload is listed** with its id and a Delete button (or delete one on azerothgps.com/contribute).
- **Starts with WoW Forever**: a small helper waits at sign-in and starts the app in the tray when the game starts.
  Settings > Start the app: When WoW Forever starts (the default), When Windows starts, or Off. Closing the window
  leaves the app in the tray, by the clock; right-click its icon to quit.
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
(dist\AzerothGPS Collector\AzerothGPS Collector.exe; the built app then checks it has all its parts, `--self-test`,
and the build fails if it doesn't). Tests: `python -m pytest tests`.
The installer: [Inno Setup 6](https://jrsoftware.org/isinfo.php), then
`ISCC /DAppVersion=<version> tools\installer.iss` (dist\AzerothGPS-Collector-Setup-<version>.exe).

Releases are built by GitHub Actions (`.github/workflows/release.yml`) when a `v<version>` tag is pushed.
