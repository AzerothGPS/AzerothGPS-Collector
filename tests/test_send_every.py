"""Settings' "Send at most every" (0.1.13). A player asked for fewer uploads: every logout, reload or character swap
rewrites AzerothGPS's saved file, and the app sent each one at once, so swapping characters a lot used up the site's
6 uploads an hour and 20 a day. Now a send starts at most every 15 minutes (the default), 1 hour, right away (as
before) or when the game closes; or sooner once a number of records wait (300 by default; 0 is off). Send Now sends at
once. The site's limits, its slow-down and the uploads' size filling are as they were."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector import server  # noqa: E402
from collector.config import Config  # noqa: E402

T = 1_800_000_000.0


def recs(n, base=500000):
    return {f"k{base + i}": {"id": base + i, "name": "Somebody", "cont": 0, "x": i * 100.0, "y": 0.0, "level": 5,
                      "first": 1, "last": 2, "n": 1} for i in range(n)}


def make_app(tmp_path, n=5, **settings):
    app = server.App(Config(tmp_path / "app"))
    if settings:
        app.config.update(**settings)
    app.stores = {"ACCT": {"records": recs(n)}}
    app.refresh = lambda: None  # (the stores above stand for the saved file)
    app.known_games = lambda: []
    posts = []

    def post(path, body):
        posts.append(body)
        return {"ok": True, "id": f"{len(posts):032x}"}

    real = app.sender.upload
    app.sender.upload = lambda *a, **kw: real(*a, post=post, **kw)
    return app, posts


def tick_at(app, monkeypatch, t):
    monkeypatch.setattr(server.time, "time", lambda: t)
    app.tick()


def add(app, n, base):
    app.stores["ACCT"]["records"].update(recs(n, base))


def test_the_default_is_15_minutes_and_300_records(tmp_path):
    app, _ = make_app(tmp_path)
    assert app.send_every() == "15m" and app.send_early_at() == 300
    s = app.state()
    assert s["sendEvery"] == "15m" and s["sendEarlyAt"] == 300


def test_right_away_sends_each_change_at_once(tmp_path, monkeypatch):
    app, posts = make_app(tmp_path, sendEvery="now")
    tick_at(app, monkeypatch, T)
    add(app, 2, 600000)
    tick_at(app, monkeypatch, T + 30)
    assert len(posts) == 2


def test_15_minutes_and_1_hour_wait_from_the_last_send(tmp_path, monkeypatch):
    for every, gap in (("15m", 15 * 60), ("1h", 3600)):
        app, posts = make_app(tmp_path / every, sendEvery=every)
        tick_at(app, monkeypatch, T)  # (nothing sent before: the first send goes at once)
        assert len(posts) == 1
        add(app, 2, 600000)  # (a character swap)
        tick_at(app, monkeypatch, T + 30)
        add(app, 2, 700000)  # (another)
        tick_at(app, monkeypatch, T + gap - 30)
        assert len(posts) == 1
        assert app.state()["sendStatus"].startswith("Next send in about ")
        tick_at(app, monkeypatch, T + gap)
        assert len(posts) == 2  # (both swaps in one upload)
        assert posts[1]["data"].count(";") == 3


def test_the_status_line_says_when_and_how_many(tmp_path, monkeypatch):
    app, _ = make_app(tmp_path, sendEvery="15m")
    tick_at(app, monkeypatch, T)
    add(app, 4, 600000)
    monkeypatch.setattr(server.time, "time", lambda: T + 5 * 60)
    assert app.state()["sendStatus"] == "Next send in about 10 min (4 records waiting)"
    app.config.update(paused=True)
    assert app.state()["sendStatus"] == ""


def test_the_wait_is_kept_over_a_restart(tmp_path, monkeypatch):
    app, posts = make_app(tmp_path, sendEvery="1h")
    tick_at(app, monkeypatch, T)
    again, posts2 = make_app(tmp_path, n=8)  # (the same app folder: its upload log)
    assert again.send_started == T
    tick_at(again, monkeypatch, T + 60)
    assert posts2 == []


def test_sooner_when_enough_records_wait(tmp_path, monkeypatch):
    app, posts = make_app(tmp_path, sendEvery="1h", sendEarlyAt=10)
    tick_at(app, monkeypatch, T)
    add(app, 9, 600000)
    tick_at(app, monkeypatch, T + 60)
    assert len(posts) == 1
    add(app, 1, 700000)  # (10 waiting)
    tick_at(app, monkeypatch, T + 90)
    assert len(posts) == 2


def test_zero_or_blank_turns_the_early_send_off(tmp_path, monkeypatch):
    app, posts = make_app(tmp_path, sendEvery="1h")
    app.handle("POST", "/api/settings", {"sendEarlyAt": ""})
    assert app.config["sendEarlyAt"] == 0
    tick_at(app, monkeypatch, T)
    add(app, 5000, 600000)
    tick_at(app, monkeypatch, T + 60)
    assert len(posts) == 1
    assert app.handle("POST", "/api/settings", {"sendEarlyAt": "300"})["sendEarlyAt"] == 300
    assert "error" in app.handle("POST", "/api/settings", {"sendEarlyAt": -1})
    assert "error" in app.handle("POST", "/api/settings", {"sendEarlyAt": "lots"})
    assert app.config["sendEarlyAt"] == 300


def test_when_i_close_the_game_waits_for_the_client_to_end(tmp_path, monkeypatch):
    app, posts = make_app(tmp_path, sendEvery="exit")
    running = [True]
    app.wow_running = lambda: running[0]
    tick_at(app, monkeypatch, T)
    tick_at(app, monkeypatch, T + 5 * 3600)
    assert posts == []
    assert app.state()["sendStatus"] == "Sends when you close the game (5 records waiting)"
    running[0] = False
    tick_at(app, monkeypatch, T + 5 * 3600 + 30)
    assert len(posts) == 1


def test_the_game_check_is_the_read_only_client_lookup(tmp_path, monkeypatch):
    app, _ = make_app(tmp_path)
    monkeypatch.setenv("AGPS_COLLECTOR_FAKE_WOW", "1")
    assert app.wow_running() is True
    monkeypatch.setenv("AGPS_COLLECTOR_FAKE_WOW", "0")
    assert app.wow_running() is False


def test_send_now_ignores_the_wait(tmp_path, monkeypatch):
    app, posts = make_app(tmp_path, sendEvery="exit")
    app.wow_running = lambda: True
    monkeypatch.setattr(server.time, "time", lambda: T)
    r = app.handle("POST", "/api/send", {})
    assert r["entry"]["ok"] and len(posts) == 1
    assert app.handle("POST", "/api/send", {})["entry"] is None  # (nothing new left)


def test_send_now_still_keeps_the_sites_limit(tmp_path, monkeypatch):
    app, posts = make_app(tmp_path, sendEvery="now")
    app.sender.retry_at = T + 600  # (the site said to slow down)
    monkeypatch.setattr(server.time, "time", lambda: T)
    assert app.handle("POST", "/api/send", {})["entry"] is None
    assert posts == []


def test_a_send_keeps_going_until_every_batch_went(tmp_path, monkeypatch):
    from collector import collect
    monkeypatch.setattr(collect.batch, "__defaults__", (2000,))  # (small uploads: several batches)
    app, posts = make_app(tmp_path, n=60, sendEvery="1h")
    for i in range(10):
        tick_at(app, monkeypatch, T + 30 * i)
    assert len(posts) > 1 and not any(app.waiting())
    assert app.sending is False


def test_an_older_settings_file_still_loads_with_the_defaults(tmp_path):
    folder = tmp_path / "app"
    folder.mkdir()
    old = {"autoUpload": True, "autoUploadV2": True, "paused": False, "credit": "Someone", "install": "abc",
           "autoUpdate": True, "startDefaulted": True}  # (0.1.12's keys)
    (folder / "config.json").write_text(json.dumps(old), encoding="utf-8")
    c = Config(folder)
    assert c["credit"] == "Someone" and c["install"] == "abc"
    assert c["sendEvery"] == "15m" and c["sendEarlyAt"] == 300
    app = server.App(c)
    assert app.send_every() == "15m" and app.send_early_at() == 300


def test_a_strange_saved_value_falls_back_to_the_default(tmp_path):
    app, _ = make_app(tmp_path)
    app.config.values.update(sendEvery="weekly", sendEarlyAt="many")
    assert app.send_every() == "15m" and app.send_early_at() == 300
    assert "error" not in app.handle("POST", "/api/settings", {"sendEvery": "1h"})
    assert Config(tmp_path / "app")["sendEvery"] == "1h"
