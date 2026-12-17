"""After each upload that went, the app tells AzerothGPS (1.4.10 and up) by writing CollectorSeen.lua into each game
folder's AzerothGPS addon folder: { lastUpload, through, store }. `through` never passes a record that wasn't sent as
it is now. Never the saved files; a folder that can't be written is skipped and logged."""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector import collect as C  # noqa: E402
from collector import seen as S  # noqa: E402
from collector import server  # noqa: E402
from collector.config import Config  # noqa: E402

T = 1765000000


def rec(i, last, **more):
    return {"id": 231000 + i, "name": "Somebody", "cont": 0, "x": i * 100.0, "y": 0.0, "prec": 28, "level": 5,
            "first": last - 50, "last": last, "n": 1, **more}


def collected(**more):
    return {"v": 1, "sid": "abc123def",
            "records": {"a": rec(1, T - 300), "b": rec(2, T - 200), "c": rec(3, T - 100)}, **more}


def game_dir(tmp_path, name="_forever_", addon=True):
    g = tmp_path / name
    sv = g / "WTF" / "Account" / "ACCT" / "SavedVariables"
    sv.mkdir(parents=True)
    (sv / "AzerothGPS.lua").write_text("AzerothGPS_Collected = { }\n", encoding="utf-8")
    a = g / "Interface" / "AddOns" / "AzerothGPS"
    a.mkdir(parents=True)
    if addon:
        (a / "AzerothGPS.toc").write_text("## Title: AzerothGPS\nCollectorSeen.lua\n", encoding="utf-8")
        (a / "CollectorSeen.lua").write_text("if type(AzerothGPS_CollectorApp) ~= \"table\" then "
                                             "AzerothGPS_CollectorApp = {} end\n", encoding="utf-8")
    return g


def parse(text):
    m = re.search(r"^AzerothGPS_CollectorApp = \{ (.*?)(?:, stores = \{.*\})? \}$", text, re.M)  # (0.1.10's stores: test_every_account)
    assert m, text
    out = {}
    for part in m.group(1).split(", "):
        k, v = part.split(" = ")
        out[k] = v.strip('"') if v.startswith('"') else int(v)
    return out


def mark_sent(sender, data, keys, account="ACCT"):
    for k in keys:
        r = data["records"][k]
        sender.state["records"][C.sent_key(r)] = C.sent_mark(r)
        sender.marks(account)["records"][C.sent_key(r)] = C.sent_mark(r)


def test_through_is_the_newest_when_everything_went(tmp_path):
    data = collected()
    s = C.Sender(tmp_path)
    mark_sent(s, data, "abc")
    assert S.through(data, s.state["records"]) == T - 100


def test_through_stops_before_anything_not_sent(tmp_path):
    data = collected()
    s = C.Sender(tmp_path)
    mark_sent(s, data, "ac")  # (b, in between, still waits: a batch's limit)
    assert S.through(data, s.state["records"]) == T - 201
    # an NPC record seen again since it went (its mark changed) counts as sent: 0.1.11 never sends it again
    mark_sent(s, data, "abc")
    data["records"]["a"]["n"] = 2
    assert S.through(data, s.state["records"]) == T - 100
    # a typed record changed since it went holds `through` back: it goes again
    data["npcinfo"] = {"231001": {"id": 231001, "name": "Somebody", "first": T - 500, "last": T - 300, "n": 1}}
    s.state["records"]["i:231001"] = C.sent_mark(data["npcinfo"]["231001"])
    data["npcinfo"]["231001"]["n"] = 2
    assert S.through(data, s.state["records"]) == T - 301
    # nothing sent: no through
    assert S.through(data, {}) is None


def test_a_record_the_app_cant_send_holds_through_back(tmp_path):
    data = collected(objects={"mailbox:0:1:1": {"kind": "mailbox", "first": T - 400, "last": T - 400}})
    s = C.Sender(tmp_path)
    mark_sent(s, data, "abc")
    assert S.through(data, s.state["records"]) == T - 401  # (an old mailbox without its fields: never sent)


def test_typed_records_count_by_their_key(tmp_path):
    data = collected(npcinfo={"231001": {"id": 231001, "name": "Somebody", "first": T - 500, "last": T - 150, "n": 1}})
    s = C.Sender(tmp_path)
    mark_sent(s, data, "abc")
    assert S.through(data, s.state["records"]) == T - 151
    s.state["records"]["i:231001"] = C.sent_mark(data["npcinfo"]["231001"])
    assert S.through(data, s.state["records"]) == T - 100


def test_an_upload_writes_collector_seen_in_each_game_with_azerothgps(tmp_path):
    live = game_dir(tmp_path / "one")
    other = game_dir(tmp_path / "two")
    bare = game_dir(tmp_path / "three", addon=False)  # (no AzerothGPS there: nothing written)
    app = server.App(Config(tmp_path / "app"), game_override=str(live))
    app.known_games = lambda: [live, other, live, bare, None]
    app.stores = {"ACCT": collected()}
    app.sender.upload = lambda *a, **k: (mark_sent(app.sender, app.stores["ACCT"], "abc")
                                         or {"at": T + 0.6, "ok": True, "records": 3})
    saved_before = (live / "WTF" / "Account" / "ACCT" / "SavedVariables" / "AzerothGPS.lua").read_bytes()
    app.upload()
    for g in (live, other):
        f = g / "Interface" / "AddOns" / "AzerothGPS" / "CollectorSeen.lua"
        assert parse(f.read_text(encoding="utf-8")) == {"lastUpload": T, "through": T - 100, "store": "abc123def"}
        assert sorted(p.name for p in f.parent.iterdir()) == ["AzerothGPS.toc", "CollectorSeen.lua"]  # (no temp file)
    assert not (bare / "Interface" / "AddOns" / "AzerothGPS" / "CollectorSeen.lua").exists()
    # never the saved file
    assert (live / "WTF" / "Account" / "ACCT" / "SavedVariables" / "AzerothGPS.lua").read_bytes() == saved_before


def test_a_failed_upload_writes_nothing(tmp_path):
    live = game_dir(tmp_path)
    app = server.App(Config(tmp_path / "app"), game_override=str(live))
    app.known_games = lambda: [live]
    app.stores = {"ACCT": collected()}
    stub = (live / "Interface" / "AddOns" / "AzerothGPS" / "CollectorSeen.lua").read_bytes()
    app.sender.upload = lambda *a, **k: {"at": T, "ok": False, "code": "network: OSError"}
    app.upload()
    app.sender.upload = lambda *a, **k: None  # (nothing to send)
    app.upload()
    assert (live / "Interface" / "AddOns" / "AzerothGPS" / "CollectorSeen.lua").read_bytes() == stub


def test_a_folder_that_cant_be_written_is_skipped_and_logged(tmp_path, monkeypatch):
    one = game_dir(tmp_path / "one")
    two = game_dir(tmp_path / "two")
    real = S.write

    def write(folder, text):
        if folder.parent.parent.parent == one:
            raise PermissionError(13, "Access is denied")
        real(folder, text)

    monkeypatch.setattr(S, "write", write)
    done = S.tell_addon([one, two], collected(), {}, T, tmp_path / "app")
    assert done == [two / "Interface" / "AddOns" / "AzerothGPS"]
    assert "couldn't write" in (tmp_path / "app" / S.LOG).read_text(encoding="utf-8")
    # nothing sent yet: lastUpload and the store only
    assert parse((two / "Interface" / "AddOns" / "AzerothGPS" / S.FILE).read_text(encoding="utf-8")) == {
        "lastUpload": T, "store": "abc123def"}


def test_the_write_is_whole_or_not_at_all(tmp_path, monkeypatch):
    folder = game_dir(tmp_path) / "Interface" / "AddOns" / "AzerothGPS"
    before = (folder / S.FILE).read_bytes()

    def fail(src, dst):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(S.os, "replace", fail)
    try:
        S.write(folder, S.content(T, T - 5, "abc"))
    except PermissionError:
        pass
    assert (folder / S.FILE).read_bytes() == before
    assert sorted(p.name for p in folder.iterdir()) == ["AzerothGPS.toc", S.FILE]  # (the temp file gone)


def test_a_bad_store_id_is_left_out():
    assert S.store_id({"sid": 'x" } os.exit() --'}) is None
    assert S.store_id({"sid": 5}) is None and S.store_id({}) is None
    assert parse(S.content(T, None, None)) == {"lastUpload": T}


def test_the_addons_install_check_reads_it_as_the_apps():
    # (AzerothGPS's install-addon keeps an app-written CollectorSeen.lua: an assignment with a lastUpload, line-initial)
    text = S.content(T, T - 5, "abc")
    assert re.search(r"^\s*AzerothGPS_CollectorApp\s*=\s*\{[^}]*\blastUpload\s*=\s*\d", text, re.M)
