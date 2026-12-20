"""Every account with an AzerothGPS saved file is read and uploaded (0.1.10). 2026-12-16: a player's new game account
(12345678#1) got an AzerothGPS saved file; with no account set, 0.1.9 read only the first account alphabetically, so it
switched to the new, nearly empty account and stopped uploading the play account (#3: 2155 records waiting, the oldest
13 days, a day from AzerothGPS's 14-day sweep). Its CollectorSeen.lua then named #1's store, so the addon on #3 brought
its upload reminder back. Now: each account its own steady check and sent marks, one CollectorSeen.lua with every
account's store in `stores`, the top level the account saved last (for addons before AzerothGPS 1.4.14)."""

import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector import collect as C  # noqa: E402
from collector import seen as S  # noqa: E402
from collector import server  # noqa: E402
from collector.config import Config  # noqa: E402

T = 1765000000
PLAY, NEW = "12345678#3", "12345678#1"  # (the new account sorts first)


def saved(sid, recs, base=231000):
    rows = ",\n".join(
        f'["{k}"] = {{ ["id"] = {base + i}, ["name"] = "Somebody", ["cont"] = 0, ["x"] = {i * 100}.0, ["y"] = 0.0, '
        f'["prec"] = 28, ["level"] = 5, ["first"] = {last - 50}, ["last"] = {last}, ["n"] = 1 }}'
        for i, (k, last) in enumerate(recs.items(), 1))
    return f'AzerothGPS_Collected = {{\n["v"] = 1,\n["sid"] = "{sid}",\n["records"] = {{\n{rows}\n}},\n}}\n'


def put(g, acct, text, age=60):
    sv = g / "WTF" / "Account" / acct / "SavedVariables"
    sv.mkdir(parents=True, exist_ok=True)
    f = sv / "AzerothGPS.lua"
    f.write_text(text, encoding="utf-8")
    t = time.time() - age  # (steady: not written in the last STEADY seconds)
    os.utime(f, (t, t))
    return f


def game(tmp_path):
    g = tmp_path / "_forever_"
    a = g / "Interface" / "AddOns" / "AzerothGPS"
    a.mkdir(parents=True)
    (a / "AzerothGPS.toc").write_text("## Title: AzerothGPS\nCollectorSeen.lua\n", encoding="utf-8")
    put(g, PLAY, saved("playsid01", {"a": T - 300, "b": T - 200}))
    return g


def app_for(tmp_path, g, posts):
    app = server.App(Config(tmp_path / "app"), game_override=str(g))
    app.config.update(sendEvery="now")  # (each tick sends, as before 0.1.13: these check what goes, not when)
    app.known_games = lambda: [g]
    n = iter(range(1, 1000))

    def post(path, body):
        posts.append(body)
        return {"ok": True, "id": f"{next(n):032x}"}

    real = app.sender.upload
    app.sender.upload = lambda *a, **k: real(*a, **{**k, "post": post, "now": T + len(posts)})
    return app


def parse_top(text):
    m = re.search(r"^AzerothGPS_CollectorApp = \{ (.*?)(, stores = \{.*\})? \}$", text, re.M)
    assert m, text
    out = {}
    for part in m.group(1).split(", "):
        k, v = part.split(" = ")
        out[k] = v.strip('"') if v.startswith('"') else int(v)
    stores = {}
    for sid, body in re.findall(r'\["([^"]+)"\] = \{ ([^}]*) \}', m.group(2) or ""):
        stores[sid] = {k: int(v) for k, v in (p.split(" = ") for p in body.split(", "))}
    return out, stores


def test_a_new_account_sorting_first_doesnt_stop_the_play_accounts_uploads(tmp_path):
    g = game(tmp_path)
    posts = []
    app = app_for(tmp_path, g, posts)
    put(g, NEW, saved("newsid0001", {"z": T - 100}))  # (the new account's file, first alphabetically)
    assert app.config["account"] is None
    app.tick()
    app.tick()
    sent = "".join(b["data"] for b in posts)
    assert C.to36(231001) in sent and C.to36(231002) in sent  # (the play account's two records went)
    ov = app.state()["overview"]
    assert ov["pendingRecords"] == 0 and ov["records"] == 3  # (totals over both accounts)
    lines = {a["account"]: a for a in app.state()["accountLines"]}
    assert set(lines) == {PLAY, NEW} and lines[PLAY]["records"] == 2 and lines[PLAY]["pendingRecords"] == 0


def test_the_same_npc_on_two_accounts_goes_once(tmp_path):
    # the same NPCs seen on both accounts, each with its own last-seen time: sent once, by the first account (0.1.11:
    # 0.1.10 sent each account's copy, a duplicate on the site)
    g = game(tmp_path)
    put(g, NEW, saved("newsid0001", {"a": T - 250, "b": T - 200}))
    posts = []
    app = app_for(tmp_path, g, posts)
    for _ in range(4):
        app.tick()
    assert len(posts) == 1 and posts[0]["data"].count(";") == 1  # (one upload, its two records, then nothing new)
    assert app.state()["overview"]["pendingRecords"] == 0
    # both accounts' CollectorSeen entries count them as sent (AzerothGPS lets go of them on each)
    _, stores = parse_top((g / "Interface" / "AddOns" / "AzerothGPS" / S.FILE).read_text(encoding="utf-8"))
    assert stores["playsid01"]["through"] == T - 200


def test_a_typed_record_on_two_accounts_goes_once_and_again_when_it_changes(tmp_path):
    info = '["npcinfo"] = {{ ["231009"] = {{ ["id"] = 231009, ["name"] = "Vendor", ["title"] = "{}", ["first"] = 1, ["last"] = {}, ["n"] = 1 }} }},\n'
    g = game(tmp_path)
    put(g, PLAY, saved("playsid01", {"a": T - 300}).replace('["records"]', info.format("Food", T - 10) + '["records"]'))
    put(g, NEW, saved("newsid0001", {"q": T - 300}, base=232000).replace(
        '["records"]', info.format("Food", T - 10) + '["records"]'))
    posts = []
    app = app_for(tmp_path, g, posts)
    for _ in range(3):
        app.tick()
    sent = "".join(b["data"] for b in posts)
    assert sent.count("!i,") == 1  # (the same NPC info, as it is, from both accounts: once)
    put(g, NEW, saved("newsid0001", {"q": T - 300}, base=232000).replace(
        '["records"]', info.format("Drink", T - 5) + '["records"]'))
    app.tick()
    assert "".join(b["data"] for b in posts).count("!i,") == 2  # (it changed: goes again)


def test_older_sent_marks_count_for_every_account(tmp_path):
    # sent.json from 0.1.9 (one account's marks, top level): nothing already sent goes again
    g = game(tmp_path)
    app = server.App(Config(tmp_path / "app"), game_override=str(g))
    data = C.read(C.saved_file(g, PLAY))
    for r in data["records"].values():
        app.sender.state["records"][C.sent_key(r)] = C.sent_mark(r)
    app.sender.save()
    posts = []
    app = app_for(tmp_path, g, posts)
    app.tick()
    assert posts == []


def test_collector_seen_keeps_every_accounts_store(tmp_path):
    g = game(tmp_path)
    posts = []
    app = app_for(tmp_path, g, posts)
    app.tick()  # (the play account alone)
    put(g, NEW, saved("newsid0001", {"z": T - 100}, base=232000))
    app.tick()  # (then the new one: saved last, so the top level)
    text = (g / "Interface" / "AddOns" / "AzerothGPS" / S.FILE).read_text(encoding="utf-8")
    top, stores = parse_top(text)
    assert top["store"] == "newsid0001" and top["through"] == T - 100
    assert stores["playsid01"]["through"] == T - 200 and stores["newsid0001"]["through"] == T - 100
    assert stores["playsid01"]["lastUpload"] == T + 1  # (0.1.11: nothing left to send, so told at the next upload too)
    # AzerothGPS's install-addon still reads it as the app's (a top-level lastUpload, before any "}")
    assert re.search(r"^\s*AzerothGPS_CollectorApp\s*=\s*\{[^}]*\blastUpload\s*=\s*\d", text, re.M)
    # a new start of the app keeps the stores it wrote
    posts2 = []
    app2 = app_for(tmp_path, g, posts2)
    put(g, PLAY, saved("playsid01", {"a": T - 300, "b": T - 200, "c": T - 50}))
    app2.tick()
    top, stores = parse_top((g / "Interface" / "AddOns" / "AzerothGPS" / S.FILE).read_text(encoding="utf-8"))
    assert top["store"] == "playsid01" and set(stores) == {"playsid01", "newsid0001"}


def test_the_lua_it_writes_loads(tmp_path):
    lupa = __import__("pytest").importorskip("lupa")
    text = S.content(T, T - 5, "abc", {"abc": {"lastUpload": T, "through": T - 5}, "def": {"lastUpload": T - 9}})
    lua = lupa.LuaRuntime()
    lua.execute(text)
    t = lua.eval("AzerothGPS_CollectorApp")
    assert t.lastUpload == T and t.store == "abc" and t.stores["abc"].through == T - 5 and t.stores["def"].through is None
