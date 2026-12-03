"""Closing to the tray, starting with WoW Forever, the installed copy's version in Apps & features, the build's
self-test. Registry tests use a key of their own under HKCU\\Software\\AzerothGPS-Collector-Tests (removed after),
never the real Run or Uninstall keys."""

import os
import subprocess
import sys
import threading
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collector import VERSION, game, selftest, startup, waiter, window  # noqa: E402
from collector import __main__ as M  # noqa: E402
from collector import selfupdate as U  # noqa: E402
from collector.config import Config  # noqa: E402
from collector.server import App  # noqa: E402

windows_only = pytest.mark.skipif(os.name != "nt", reason="the Windows registry")


@pytest.fixture
def scratch_key():
    import winreg
    base = r"Software\AzerothGPS-Collector-Tests"
    key = base + "\\" + uuid.uuid4().hex
    yield key

    def drop(k):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, k, 0, winreg.KEY_ALL_ACCESS) as h:
                while True:
                    try:
                        drop(k + "\\" + winreg.EnumKey(h, 0))
                    except OSError:
                        break
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, k)
        except OSError:
            pass
    drop(key)
    if not _has_subkeys(base):
        drop(base)


def _has_subkeys(k):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, k) as h:
            winreg.EnumKey(h, 0)
            return True
    except OSError:
        return False


# ---- closing to the tray ----

def test_settings_saved_from_many_threads_at_once_all_land(tmp_path):
    # The window's close, the sender and the local API save at the same moment: one save failing (Windows refuses to
    # replace a file another save is replacing) made the window's close end the app instead of going to the tray.
    config = Config(tmp_path)
    errors = []

    def saver(i):
        for n in range(40):
            try:
                config.update(**{f"k{i}": n})
            except Exception as e:  # noqa: BLE001
                errors.append(e)
    threads = [threading.Thread(target=saver, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    again = Config(tmp_path)
    assert all(again.values.get(f"k{i}") == 39 for i in range(8))


def test_closing_the_window_always_goes_to_the_tray_until_quit():
    assert window.to_tray(True, quitting=False, ending=False)  # (whatever else: an update waiting, a failed save)
    assert not window.to_tray(True, quitting=True, ending=False)  # (the tray's Quit)
    assert not window.to_tray(True, quitting=False, ending=True)  # (Windows signing out)
    assert not window.to_tray(False, quitting=False, ending=False)  # ("Close to the system tray" off)


def test_a_failing_detail_of_the_window_is_written_down_not_fatal():
    seen = []

    def boom():
        raise PermissionError("in use")
    assert window.guarded("saving the window's place", boom, seen.append) is False
    assert seen == ["saving the window's place"]
    assert window.guarded("fine", lambda: None, seen.append) is True and len(seen) == 1


def test_a_second_start_shows_the_running_apps_window(tmp_path):
    app = App(Config(tmp_path))
    assert app.handle("POST", "/api/show", {}) == {"ok": False}  # (no window yet)
    shown = []
    app.show_window = lambda: shown.append(1)
    assert app.handle("POST", "/api/show", {}) == {"ok": True} and shown == [1]


# ---- the installed copy's version in Apps & features ----

@windows_only
def test_the_installed_copys_entry_in_apps_and_features_says_this_version(tmp_path, scratch_key):
    import winreg
    app = tmp_path / "Programs"
    app.mkdir()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, scratch_key) as k:
        winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, "0.1.1")
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "AzerothGPS Collector")
    assert not U.heal_uninstall_entry(app, scratch_key)  # (not an installed copy: left alone)
    (app / "unins000.exe").write_bytes(b"u")
    assert U.heal_uninstall_entry(app, scratch_key)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, scratch_key) as k:
        assert winreg.QueryValueEx(k, "DisplayVersion")[0] == VERSION
        assert winreg.QueryValueEx(k, "DisplayName")[0] == "AzerothGPS Collector"
    assert not U.heal_uninstall_entry(app, scratch_key)  # (already right)
    assert not U.heal_uninstall_entry(app, scratch_key + "\\none")  # (no entry: none made)


def test_a_second_start_while_setup_runs_doesnt_start_another_setup(tmp_path, monkeypatch):
    staged = tmp_path / "data" / "update" / "0.2.0"
    staged.mkdir(parents=True)
    (staged / "AzerothGPS-Collector-Setup-0.2.0.exe").write_bytes(b"setup")
    started = []
    monkeypatch.setattr(U.sys, "frozen", True, raising=False)
    monkeypatch.setattr(U.os, "name", "nt")
    monkeypatch.setattr(U.subprocess, "Popen", lambda *a, **k: started.append(a[0]))
    folder = tmp_path / "data"
    assert U.apply(staged, folder) and U.apply(staged, folder)
    assert len(started) == 1 and "/relaunch=1" in started[0]
    assert U.setup_running(folder)
    assert not U.setup_running(folder, now=__import__("time").time() + U.SETUP_WAIT + 1)  # (it failed: tried again)


# ---- starting with WoW Forever ----

def test_the_client_is_found_by_wow_forevers_exe_name():
    assert "Wow.exe" in game.GAME_EXES


def test_the_helper_starts_the_app_each_time_wow_starts_and_ends_when_turned_off():
    seen = iter([False, True, True, False, False, True, True])
    wanted = iter([True] * 7 + [False])
    starts = []
    n = waiter.watch(lambda: next(seen), lambda: starts.append(1), lambda: next(wanted), sleep=lambda s: None)
    assert n == 2 and len(starts) == 2


def test_the_helper_starts_the_app_at_once_when_wow_already_runs():
    wanted = iter([True, False])
    assert waiter.watch(lambda: True, lambda: None, lambda: next(wanted), sleep=lambda s: None) == 1


def test_the_helper_stays_small():
    code = ("import sys; from collector import waiter; "
            "print(sorted(m for m in sys.modules if m.startswith(('webview', 'clr', 'collector.server', "
            "'collector.window', 'http.server'))))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"


@windows_only
def test_start_the_app_defaults_to_when_wow_starts_once(tmp_path, scratch_key):
    config = Config(tmp_path)
    assert M.start_default(config, scratch_key)
    assert startup.mode(scratch_key) == "wow" and "--wait-for-wow" in startup.entry(scratch_key)
    assert config["startDefaulted"]
    startup.set_mode("off", scratch_key)  # (the player turned it off)
    assert not M.start_default(Config(tmp_path), scratch_key)
    assert startup.mode(scratch_key) == "off"


@windows_only
def test_an_existing_choice_is_kept_by_the_default(tmp_path, scratch_key):
    startup.set_mode("windows", scratch_key)
    config = Config(tmp_path)
    assert not M.start_default(config, scratch_key)
    assert startup.mode(scratch_key) == "windows" and config["startDefaulted"]


@windows_only
def test_the_start_the_app_setting(tmp_path, scratch_key, monkeypatch):
    monkeypatch.setattr(startup, "RUN_KEY", scratch_key)
    app = App(Config(tmp_path))
    helpers = []
    app.start_waiter = lambda: helpers.append(1)
    assert app.state()["startMode"] == "off"
    assert app.handle("POST", "/api/settings", {"startMode": "wow"})["startMode"] == "wow"
    assert helpers == [1]  # (the helper starts now, not only at the next sign-in)
    assert app.handle("POST", "/api/settings", {"startMode": "windows"})["startMode"] == "windows"
    assert startup.entry(scratch_key).endswith("--tray")
    assert app.handle("POST", "/api/settings", {"startMode": "sometimes"})["startMode"] == "windows"
    assert app.handle("POST", "/api/settings", {"startMode": "off"})["startMode"] == "off"
    assert startup.entry(scratch_key) is None
    assert app.config["startDefaulted"]  # (the player chose: never defaulted again)


def test_a_run_from_source_or_another_data_folder_leaves_the_run_key_alone(monkeypatch):
    monkeypatch.setattr(startup, "TEST_KEY", None)
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert not M.own_start(type("A", (), {"data_dir": None})())
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert not M.own_start(type("A", (), {"data_dir": "elsewhere"})())


# ---- the build's self-test ----

def test_the_self_test_knows_every_module():
    files = {p.stem for p in (ROOT / "collector").glob("*.py")} - {"__init__"}
    assert set(selftest.MODULES) == files


def test_the_self_test_passes_and_says_the_version(tmp_path):
    out = tmp_path / "self-test.json"
    rc = subprocess.run([sys.executable, str(ROOT / "AzerothGPS Collector.pyw"), "--self-test", str(out)],
                        cwd=tmp_path, timeout=120).returncode
    import json
    result = json.loads(out.read_text(encoding="utf-8"))
    assert rc == 0 and result["ok"] and result["version"] == VERSION, result


def test_settings_saved_with_a_bom_are_still_the_players_settings(tmp_path):
    # Notepad and Windows PowerShell write a BOM: read as unreadable, the defaults came back (sending on again).
    (tmp_path / "config.json").write_text('{"autoUpload": false, "paused": true, "autoUploadV2": true}',
                                          encoding="utf-8-sig")
    config = Config(tmp_path)
    assert config["autoUpload"] is False and config["paused"] is True


# ---- only WoW Forever's client counts, not retail's ----

FOREVER = r"C:\Program Files (x86)\World of Warcraft\_forever_\Wow.exe"
RETAIL = r"C:\Program Files (x86)\World of Warcraft\_retail_\Wow.exe"


def test_retail_wow_doesnt_count_as_wow_forever():
    assert game.is_forever_client(FOREVER)  # (no game folder set: the default install, a _forever_ folder)
    assert game.is_forever_client(r"D:\Games\World of Warcraft\_FOREVER_\WowB.exe")
    assert not game.is_forever_client(RETAIL)
    assert not game.is_forever_client(r"C:\Program Files (x86)\World of Warcraft\_classic_\Wow.exe")
    assert not game.is_forever_client(None)  # (Windows wouldn't say where it is)


def test_with_a_game_folder_set_only_a_client_inside_it_counts():
    mine = r"E:\WoW\_forever_"
    assert game.is_forever_client(r"e:\wow\_forever_\Wow.exe", mine)
    assert game.is_forever_client(r"E:\WoW\_forever_\Wow.exe", mine + "\\")
    assert not game.is_forever_client(FOREVER, mine)  # (another copy's _forever_)
    assert not game.is_forever_client(r"E:\WoW\_retail_\Wow.exe", mine)


def test_the_helper_counts_a_client_by_its_folder(monkeypatch, tmp_path):
    from collector import procs
    monkeypatch.delenv("AGPS_COLLECTOR_FAKE_WOW", raising=False)
    monkeypatch.delenv("AGPS_COLLECTOR_WOW_EXE", raising=False)
    monkeypatch.setattr(game.os, "name", "nt")
    running = {11: RETAIL}
    monkeypatch.setattr(procs, "find_all", lambda exe: list(running) if exe == "Wow.exe" else [])
    monkeypatch.setattr(procs, "image_path", lambda pid: running.get(pid))
    assert game.wow_pid() is None  # (retail only)
    running[12] = FOREVER
    assert game.wow_pid() == 12
    assert game.wow_pid(r"E:\WoW\_forever_") is None  # (the app is set to another copy)
    import json
    (tmp_path / "config.json").write_text(json.dumps({"game": r"E:\WoW\_forever_"}), encoding="utf-8")
    assert waiter.game_folder(str(tmp_path)) == r"E:\WoW\_forever_"
    assert waiter.game_folder(str(tmp_path / "none")) is None


@windows_only
def test_a_process_path_comes_from_windows_without_admin():
    from collector import procs
    me = procs.image_path(os.getpid())
    assert me and Path(me).name.lower() == Path(sys.executable).name.lower()
    assert procs.find_all(Path(me).name)
