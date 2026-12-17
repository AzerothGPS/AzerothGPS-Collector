import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector import collect as C  # noqa: E402
from collector import selfupdate as U  # noqa: E402
from collector.config import Config  # noqa: E402

SAVED = '''AzerothGPSDB = {
["settings"] = { ["gps"] = { ["size"] = 400 } },
["chars"] = { ["Somebody-Realm"] = { ["stops"] = {} } },
}
AzerothGPS_Collected = {
["v"] = 1,
["records"] = {
["31839:0:290:32:60"] = { ["id"] = 31839, ["name"] = "Kirin Tor Guard", ["cont"] = 0, ["x"] = 5803.4, ["y"] = 652.1,
  ["z"] = 640.5, ["prec"] = 28, ["react"] = 2, ["level"] = 60, ["first"] = 1764600000, ["last"] = 1764600100, ["n"] = 3,
  ["tags"] = { "abc123" } },
["1257:0:1:1:30"] = { ["id"] = 1257, ["name"] = "Keldric", ["cont"] = 0, ["x"] = 30.0, ["y"] = 40.0, ["prec"] = 10,
  ["react"] = 5, ["level"] = 30, ["first"] = 1, ["last"] = 2, ["n"] = 1 },
},
["objects"] = { ["mailbox:0:1:1"] = { ["kind"] = "mailbox" } },
["reports"] = { { ["kind"] = "route", ["text"] = "Through the wall", ["debug"] = "AzerothGPS debug log", ["at"] = 5 } },
}
'''


def game(tmp_path):
    g = tmp_path / "_forever_"
    sv = g / "WTF" / "Account" / "ACCT" / "SavedVariables"
    sv.mkdir(parents=True)
    (g / "Interface" / "AddOns").mkdir(parents=True)
    (sv / "AzerothGPS.lua").write_text(SAVED, encoding="utf-8")
    return g


def test_only_the_collected_part_is_read_and_packed_as_the_addon_does(tmp_path):
    g = game(tmp_path)
    assert C.accounts(g) == ["ACCT"]
    got = C.read(C.saved_file(g, "ACCT"))
    assert set(got) == {"v", "records", "objects", "reports"}  # (nothing of AzerothGPSDB)
    r = got["records"]["31839:0:290:32:60"]
    assert C.pack(r) == "okf,0,18s2,515,4xx,s,2,1o,t6li2o,t6li5g,3,Kirin Tor Guard,abc123"  # (the addon's and the page's)


def test_only_new_or_changed_records_go_again_and_a_failure_waits(tmp_path):
    got = C.read(C.saved_file(game(tmp_path), "ACCT"))
    s = C.Sender(tmp_path / "app")
    sent = []
    ok = lambda path, body: sent.append((path, body)) or {"ok": True, "id": "a" * 32}  # noqa: E731
    e = s.upload(got, "A Player", "0123456789abcdef", now=100, post=ok)
    assert e["ok"] and e["records"] == 2 and e["reports"] == 1
    body = sent[0][1]
    assert body["data"].startswith(C.HEADER) and body["install"] == "0123456789abcdef"
    assert "Somebody" not in json.dumps(body) and "ACCT" not in json.dumps(body)  # (no names, no account)
    assert s.upload(got, "", "x", now=101, post=ok) is None  # (nothing new)
    got["records"]["1257:0:1:1:30"]["n"] = 2  # (seen again: 0.1.11, an NPC record already sent never goes again)
    assert s.upload(got, "", "x", now=150, post=ok) is None
    got["records"]["1258:0:9:9:30"] = dict(got["records"]["1257:0:1:1:30"], id=1258, x=900.0, y=900.0)  # (a new one)
    fail = lambda path, body: {"ok": False, "code": "slow-down"}  # noqa: E731
    e = s.upload(got, "", "x", now=200, post=fail)
    assert not e["ok"] and s.upload(got, "", "x", now=210, post=ok) is None  # (waiting after the failure)
    e = s.upload(got, "", "x", now=200 + C.RETRY_AFTER, post=ok)
    assert e["ok"] and e["records"] == 1
    ov = C.overview(got, C.Sender(tmp_path / "app"))
    assert ov["npcs"] == 3 and ov["guards"] == 1 and ov["objects"] == 1 and ov["uploads"] == 2 and ov["pendingRecords"] == 0


def many(n, name="Kirin Tor Guard"):
    return {"v": 1, "records": {f"r{i}": {"id": 1000 + i, "name": name, "cont": 0, "x": 10.0 * i, "y": 5.0 * i,
                                          "z": 1.5, "prec": 28, "react": 2, "level": 60, "first": 1764600000 + i,
                                          "last": 1764600100 + i, "n": 3} for i in range(n)}}


def sends(tmp_path, got):
    s = C.Sender(tmp_path / "app")
    bodies = []
    ok = lambda path, body: bodies.append(body) or {"ok": True, "id": "a" * 32}  # noqa: E731
    while s.upload(got, "A Player", "0123456789abcdef", now=100 + len(bodies), post=ok):
        assert len(bodies) < 100
    return bodies


def test_a_large_pending_set_goes_in_one_upload_under_the_byte_cap(tmp_path):
    # 0.1.11: 0.1.10 sent at most 400 records an upload, so the site's 20 uploads a day held a second account's
    # thousands back; now an upload is filled to BODY_BUDGET bytes
    bodies = sends(tmp_path, many(3000))
    assert len(bodies) == 1 and bodies[0]["data"].count(";") == 2999
    assert C.body_size(bodies[0]) <= C.BODY_BUDGET


def test_a_set_over_the_cap_splits_and_every_record_goes_once(tmp_path):
    got = many(12000)
    bodies = sends(tmp_path, got)
    assert len(bodies) >= 2
    lines = [ln for b in bodies for ln in b["data"].split("\n", 1)[1].split(";")]
    assert len(lines) == len(set(lines)) == 12000
    assert all(C.body_size(b) <= C.BODY_BUDGET for b in bodies)
    assert C.body_size(bodies[0]) > C.BODY_BUDGET - 200  # (filled, not a fixed count)


def test_the_body_never_passes_the_servers_512_kb(tmp_path):
    # names and reports outside ASCII grow as JSON escapes them (one character, six bytes): counted as sent
    got = many(9000, name="Ünterwürfel Kälteschläger")
    big = "Ä" * 6000
    got["reports"] = [{"kind": "route", "text": "Ö" * 500, "debug": big, "version": "1.4.14", "at": i} for i in range(25)]
    bodies = sends(tmp_path, got)
    assert sum(len(b["reports"]) for b in bodies) == 25 and all(len(b["reports"]) <= 20 for b in bodies)
    for b in bodies:
        assert C.body_size(b) <= C.BODY_BUDGET < C.SERVER_MAX == 512 * 1024
        assert len(json.dumps(b).encode("utf-8")) == C.body_size(b)
    assert sum(b["data"].count(";") + 1 for b in bodies if "\n" in b["data"] and b["data"].split("\n", 1)[1]) == 9000


def test_an_npc_seen_again_after_it_went_isnt_sent_again_but_a_changed_typed_record_is(tmp_path):
    got = C.read(C.saved_file(game(tmp_path), "ACCT"))
    got["npcinfo"] = {"231001": {"id": 231001, "name": "Somebody", "title": "Food", "first": 1, "last": 10, "n": 1}}
    s = C.Sender(tmp_path / "app")
    ok = lambda path, body: {"ok": True, "id": "a" * 32}  # noqa: E731
    assert s.upload(got, "", "x", now=100, post=ok)["records"] == 3
    r = got["records"]["31839:0:290:32:60"]
    r["n"], r["last"] = 9, r["last"] + 500  # (the same guard seen again later)
    assert s.pending(got)[0] == []
    got["npcinfo"]["231001"].update(title="Drink", last=20, n=2)
    assert [x["_t"] for x in s.pending(got)[0]] == ["i"]


def test_an_update_must_match_its_checksum(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("AzerothGPS Collector/AzerothGPS Collector.exe", b"exe")
    blob = buf.getvalue()
    name = "AzerothGPS-Collector-0.2.0.zip"
    good = f"{hashlib.sha256(blob).hexdigest()}  {name}\n"
    monkeypatch.setattr(U, "REPO", "Owner/Repo")
    rel = {"tag_name": "v0.2.0", "assets": [{"name": name, "browser_download_url": "https://x/" + name},
                                            {"name": "SHA256SUMS", "browser_download_url": "https://x/SHA256SUMS"}]}

    def get(sums):
        def g(url, limit):
            if "api.github.com" in url:
                return json.dumps(rel).encode()
            return blob if url.endswith(".zip") else sums.encode()
        return g

    config = Config(tmp_path / "app")
    st = U.check(config, force=True, get=get(good))
    assert st["state"] == "ready" and (Path(st["path"]) / "AzerothGPS Collector" / "AzerothGPS Collector.exe").is_file()
    st = U.check(config, force=True, get=get("0" * 64 + "  " + name))
    assert st["state"] == "failed"
    monkeypatch.setattr(U, "REPO", "")
    assert U.check(config, force=True)["state"] == "off"  # (AGPS_COLLECTOR_REPO set blank: no check)


def test_updates_come_from_the_public_repo():
    assert U.DEFAULT_REPO == "AzerothGPS/AzerothGPS-Collector"
    assert U.ASSET.match("AzerothGPS-Collector-0.1.0.zip")  # (the name the release workflow gives the zip)
    assert U.SETUP.match("AzerothGPS-Collector-Setup-0.1.1.exe")  # (and the Setup exe)
    assert not U.ASSET.match("AzerothGPS-Collector-Setup-0.1.1.exe") and not U.SETUP.match("AzerothGPS-Collector-0.1.1.zip")


def test_an_installed_copy_updates_with_the_setup_exe(tmp_path, monkeypatch):
    app = tmp_path / "Programs"
    app.mkdir()
    assert not U.installed(app)
    (app / "unins000.exe").write_bytes(b"u")
    assert U.installed(app)
    setup, name = b"setup exe", "AzerothGPS-Collector-Setup-0.2.0.exe"
    sums = f"{hashlib.sha256(b'zip').hexdigest()}  AzerothGPS-Collector-0.2.0.zip\n" \
           f"{hashlib.sha256(setup).hexdigest()}  {name}\n"
    zipped = {"name": "AzerothGPS-Collector-0.2.0.zip", "browser_download_url": "https://x/AzerothGPS-Collector-0.2.0.zip"}
    summed = {"name": "SHA256SUMS", "browser_download_url": "https://x/SHA256SUMS"}
    with_setup = {"tag_name": "v0.2.0", "assets": [zipped, summed, {"name": name, "browser_download_url": "https://x/" + name}]}
    monkeypatch.setattr(U, "REPO", "Owner/Repo")
    monkeypatch.setattr(U, "installed", lambda folder=None: True)

    def get(rel, body=setup):
        def g(url, limit):
            if "api.github.com" in url:
                return json.dumps(rel).encode()
            return sums.encode() if url.endswith("SHA256SUMS") else body if url.endswith(".exe") else b"zip"
        return g

    config = Config(tmp_path / "app")
    st = U.check(config, force=True, get=get({"tag_name": "v0.2.0", "assets": [zipped, summed]}))
    assert st["state"] == "available"  # (no Setup exe in the release: not swapped in from the zip)
    st = U.check(config, force=True, get=get(with_setup, b"tampered"))
    assert st["state"] == "failed"
    st = U.check(config, force=True, get=get(with_setup))
    assert st["state"] == "ready" and (Path(st["path"]) / name).read_bytes() == setup
    assert U._setup_exe(Path(st["path"])).name == name
    assert U.pending(config.folder) == Path(st["path"])  # (Check for Updates staged it: used at the next start)
    st = U.check(config, get=get(with_setup))
    assert st["state"] == "ready" and st["version"] == "0.2.0"
    assert U.pending(config.folder, setup=False) is None  # (a zip copy doesn't take a Setup exe)
    old = config.folder / "update" / "0.0.9"
    old.mkdir()
    U.pending(config.folder)
    assert not old.exists()  # (older versions left behind are cleared)


TYPED_SAVED = '''AzerothGPS_Collected = {
["records"] = {},
["objects"] = {
["anvil:0:112:14"] = { ["t"] = "o", ["kind"] = "anvil", ["oid"] = 1685, ["cont"] = 0, ["x"] = 2254.0, ["y"] = 293.0,
  ["z"] = 40.5, ["prec"] = 60, ["map"] = 1420, ["first"] = 1764600000, ["last"] = 1764600100, ["n"] = 2,
  ["name"] = "Anvil", ["sub"] = "Brill" },
["mailbox:0:1:1"] = { ["kind"] = "mailbox", ["cont"] = 0, ["x"] = 30.0, ["y"] = 40.0, ["first"] = 1, ["last"] = 1, ["n"] = 1 },
},
["notable"] = {
["rare:61:0:-496:6"] = { ["kind"] = "rare", ["id"] = 61, ["cont"] = 0, ["x"] = -9900.5, ["y"] = 120.0, ["prec"] = 40,
  ["level"] = -1, ["cls"] = "rare", ["first"] = 1764600000, ["last"] = 1764600000, ["n"] = 1, ["name"] = "Thuros Lightfingers" },
["kill:1144:0:1:1"] = { ["kind"] = "kill", ["id"] = 1144, ["cont"] = 0, ["prec"] = 60, ["first"] = 1, ["last"] = 1, ["n"] = 1,
  ["name"] = "Hogger" },
},
["links"] = {
["portal:0:-450:43:1:483:125"] = { ["kind"] = "portal", ["c1"] = 0, ["x1"] = -8990.0, ["y1"] = 860.0, ["c2"] = 1,
  ["x2"] = 9660.0, ["y2"] = 2510.0, ["z2"] = 1330.2, ["m2"] = 89, ["first"] = 1, ["last"] = 1, ["n"] = 1,
  ["name"] = "Portal to Darnassus" },
},
["flips"] = {
["0:221:29"] = { ["cont"] = 0, ["x"] = 2210.0, ["y"] = 293.0, ["map"] = 1420, ["zb"] = 20.3, ["za"] = 40.0, ["dc"] = 0,
  ["dx"] = 2500.0, ["dy"] = 293.0, ["dz"] = 30.0, ["why"] = "r", ["first"] = 1764600000, ["last"] = 1764600000,
  ["n"] = 1, ["legs"] = "1pg:85a:5k/1n6:85a:5l", ["sub"] = "Brill", ["tags"] = { "abc123" } },
},
}
'''


def test_objects_rares_portals_and_route_flips_are_packed_as_the_addon_does_and_counted(tmp_path):
    # (AzerothGPS 1.4.6's data volunteers: typed records, uploads headed AGPSC2; the same text as the addon's
    # V.PackTyped and the website's page give, so the website takes them)
    path = tmp_path / "AzerothGPS.lua"
    path.write_text(TYPED_SAVED, encoding="utf-8")
    got = C.read(path)
    s = C.Sender(tmp_path / "app")
    sent = []
    ok = lambda p, body: sent.append(body) or {"ok": True, "id": "b" * 32}  # noqa: E731
    e = s.upload(got, "", "0123456789abcdef", now=100, post=ok)
    assert e["ok"] and e["records"] == 5  # (the old mailbox with no precision or name waits)
    data = sent[0]["data"]
    assert data.startswith(C.HEADER2)
    items = set(data[len(C.HEADER2):].split(";"))
    assert "!o,anvil,1at,0,he4,29e,b9,1o,13g,t6li2o,t6li5g,2,Anvil,Brill" in items
    assert "!u,rare,1p,0,-24e5,xc,,14,,-1,rare,,t6li2o,t6li2o,1,Thuros Lightfingers," in items
    assert "!l,portal,0,-1xd8,6mw,,,1,22jc,jd8,a9i,2h,1,1,1,Portal to Darnassus" in items
    assert "!f,0,h1w,29e,,13g,5n,b4,0,jag,29e,8c,r,t6li2o,t6li2o,1,1pg:85a:5k/1n6:85a:5l,Brill,abc123" in items
    assert s.upload(got, "", "x", now=101, post=ok) is None  # (nothing new)
    ov = C.overview(got, s)
    assert (ov["objects"], ov["portals"], ov["bosses"], ov["rares"], ov["flips"]) == (2, 1, 1, 1, 1)
    assert ov["pendingRecords"] == 0


SPOTS_SAVED = '''AzerothGPS_Collected = {
["records"] = {
["275164:0:-1:3:-1"] = { ["t"] = "n", ["id"] = 275164, ["cont"] = 0, ["x"] = -10.0, ["y"] = 70.5, ["z"] = 640.5,
  ["zsrc"] = "floor", ["io"] = "in", ["prec"] = 5, ["map"] = 125, ["react"] = 2, ["level"] = -1, ["first"] = 1764600000,
  ["last"] = 1764600100, ["n"] = 3, ["name"] = "Arcane Sentry", ["zone"] = "Dalaran", ["sub"] = "Krasus' Landing",
  ["pvp"] = true, ["cls"] = "elite", ["rings"] = 12 },
["1257:0:1:1:30"] = { ["id"] = 1257, ["name"] = "Keldric", ["cont"] = 0, ["x"] = 30.0, ["y"] = 40.0, ["prec"] = 10,
  ["react"] = 5, ["level"] = 30, ["first"] = 1, ["last"] = 2, ["n"] = 1 },
},
}
'''


def test_npc_sightings_with_their_place_are_packed_typed_as_the_addon_does(tmp_path):
    # (AzerothGPS 1.4.6's spots: the map id, zone, subzone, the floor height and its source, indoors; "!n", the same
    # text as the addon's V.PackTyped and the website's page; an older addon's plain record as before)
    path = tmp_path / "AzerothGPS.lua"
    path.write_text(SPOTS_SAVED, encoding="utf-8")
    got = C.read(path)
    s = C.Sender(tmp_path / "app")
    sent = []
    ok = lambda p, body: sent.append(body) or {"ok": True, "id": "c" * 32}  # noqa: E731
    e = s.upload(got, "", "0123456789abcdef", now=100, post=ok)
    assert e["ok"] and e["records"] == 2
    data = sent[0]["data"]
    assert data.startswith(C.HEADER2)
    items = set(data[len(C.HEADER2):].split(";"))
    assert "!n,5wbg,0,-2s,jl,4xx,floor,in,5,3h,2,-1,t6li2o,t6li5g,3,Arcane Sentry,Dalaran,Krasus' Landing" in items
    assert "yx,0,8c,b4,,a,5,u,1,2,1,Keldric" in items
    assert s.upload(got, "", "x", now=101, post=ok) is None  # (nothing new)
    assert C.overview(got, s)["npcs"] == 2


# ---- the site's upload limits: which one, and the wait it asked for ----

def slowed(**extra):
    return lambda path, body: dict({"ok": False, "code": "slow-down"}, **extra)


def test_the_sites_retry_after_is_the_wait_and_the_note_names_the_limit(tmp_path):
    got = C.read(C.saved_file(game(tmp_path), "ACCT"))
    s = C.Sender(tmp_path / "app")
    ok = lambda path, body: {"ok": True, "id": "a" * 32}  # noqa: E731
    e = s.upload(got, "", "x", now=1000, post=slowed(limit="hour", max=6, retry_after=1380))
    assert (e["code"], e["limit"], e["max"], e["retry_at"]) == ("slow-down", "hour", 6, 2380)
    assert s.backoff == C.RETRY_AFTER  # (the app's own backoff is the fallback only)
    assert s.upload(got, "", "x", now=2379, post=ok) is None  # (still waiting)
    assert C.upload_note(s.failed, now=1000) == {
        "kind": "warn", "text": "Upload limit: 6 an hour from your connection. Trying again in 23 min."}
    assert C.upload_note(s.failed, now=2300)["text"].endswith("Trying again in 2 min.")  # (counts down)
    assert C.upload_note(s.failed, now=2400)["text"].endswith("Trying again shortly.")
    assert s.upload(got, "", "x", now=2380, post=ok)["ok"]
    assert s.failed is None and C.upload_note(s.failed) is None


def test_the_day_site_and_old_server_notes(tmp_path):
    got = C.read(C.saved_file(game(tmp_path), "ACCT"))
    s = C.Sender(tmp_path / "app")
    s.upload(got, "", "x", now=0, post=slowed(limit="day", max=20, retry_after=5 * 3600))
    assert C.upload_note(s.failed, now=0) == {
        "kind": "warn", "text": "Daily upload limit: 20 a day from your connection. Trying again in 5 h."}
    s.retry_at = 0
    s.upload(got, "", "x", now=0, post=slowed(limit="site", max=2000, retry_after=3 * 3600))
    assert C.upload_note(s.failed, now=0)["text"] == "The site's daily upload limit is full. Trying again in 3 h."
    s.retry_at = 0
    s.backoff = 240
    s.upload(got, "", "x", now=0, post=slowed())  # (an old server: no limit, no retry_after)
    assert s.retry_at == 240 and s.backoff == 480
    assert C.upload_note(s.failed, now=0) == {"kind": "warn",
                                               "text": "Server asked to slow down. Trying again in 4 min."}
    s.retry_at = 0
    s.upload(got, "", "x", now=0, post=slowed(limit="hour", retry_after=600))  # (no "max": the site's own 6)
    assert C.upload_note(s.failed, now=0)["text"] == "Upload limit: 6 an hour from your connection. Trying again in 10 min."
    assert C.upload_note(s.failed, now=0, auto=False)["text"] == (
        "Upload limit: 6 an hour from your connection. Send Now works again in 10 min.")


def test_a_real_failure_stays_an_error(tmp_path):
    got = C.read(C.saved_file(game(tmp_path), "ACCT"))
    s = C.Sender(tmp_path / "app")
    s.upload(got, "", "x", now=0, post=lambda path, body: {"ok": False, "code": "server"})
    assert C.upload_note(s.failed, now=0) == {"kind": "error", "text": "Upload failed (server). Trying again in 1 min."}
    assert s.backoff == 2 * C.RETRY_AFTER


def test_a_strange_retry_after_falls_back_to_the_backoff():
    for bad in (None, True, 0, -5, "60", float("nan")):
        assert C.server_wait({"retry_after": bad}) is None, bad
    assert C.server_wait({"retry_after": 10 ** 9}) == C.LONGEST_WAIT
    assert C.server_wait({"retry_after": 90}) == 90.0


def test_wait_text():
    assert [C.wait_text(t) for t in (1, 59, 60, 61, 1380, 3599, 3600, 5400, 5 * 3600, 86399)] == [
        "1 min", "1 min", "1 min", "2 min", "23 min", "1 h", "1 h", "1 h 30 min", "5 h", "24 h"]


def test_the_retry_after_header_counts_when_the_body_has_none(monkeypatch):
    import email.message
    import urllib.error

    def refuse(req, timeout=None):
        headers = email.message.Message()
        headers["Retry-After"] = "120"
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", headers,
                                     io.BytesIO(b'{"ok": false, "code": "slow-down"}'))
    monkeypatch.setattr(C.urllib.request, "urlopen", refuse)
    assert C.http_post("/api/collect", {}) == {"ok": False, "code": "slow-down", "retry_after": 120}


def test_the_apps_state_carries_the_upload_note(tmp_path):
    from collector.server import App
    app = App(Config(tmp_path))
    assert app.state()["uploadNote"] is None
    app.sender.failed = {"ok": False, "code": "slow-down", "limit": "day", "max": 20, "retry_at": 4e9}
    up = app.state()["uploadNote"]
    assert up["kind"] == "warn" and up["text"].startswith("Daily upload limit: 20 a day from your connection. Trying again in ")


# ---- the Overview's "Update available" and Update And Relaunch ----

def fake_release(version="9.9.9", sums_ok=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("AzerothGPS Collector/AzerothGPS Collector.exe", b"exe")
    blob, name = buf.getvalue(), f"AzerothGPS-Collector-{version}.zip"
    sums = f"{hashlib.sha256(blob).hexdigest() if sums_ok else '0' * 64}  {name}\n"
    rel = {"tag_name": "v" + version, "assets": [{"name": name, "browser_download_url": "https://x/" + name},
                                               {"name": "SHA256SUMS", "browser_download_url": "https://x/SHA256SUMS"}]}

    def get(url, limit):
        if "api.github.com" in url:
            return json.dumps(rel).encode()
        return blob if url.endswith(".zip") else sums.encode()
    return get


def wait_for(cond, seconds=5.0):
    import time
    end = time.time() + seconds
    while time.time() < end and not cond():
        time.sleep(0.02)
    return cond()


def test_checks_come_every_few_hours_and_a_newer_version_stays_shown_between_them(tmp_path, monkeypatch):
    assert U.EVERY <= 6 * 3600
    monkeypatch.setattr(U, "REPO", "Owner/Repo")
    config = Config(tmp_path / "app")
    config.update(autoUpdate=False)
    assert U.check(config, get=fake_release()) == {"state": "available", "version": "9.9.9"}
    assert config["updateLatest"] == "9.9.9"
    assert U.check(config, get=fake_release()) == {"state": "available", "version": "9.9.9"}  # (cached: no request)
    config.update(updateLatest=U.VERSION)
    assert U.check(config)["state"] == "recent"  # (this version is the newest: nothing to show)


def test_update_and_relaunch_downloads_checks_installs_and_quits(tmp_path, monkeypatch):
    from collector.server import App
    monkeypatch.setattr(U, "REPO", "Owner/Repo")
    config = Config(tmp_path / "app")
    config.update(autoUpdate=False)
    app = App(config)
    app.check_updates(get=fake_release())
    assert app.state()["update"] == {"state": "available", "version": "9.9.9"} and app.state()["updateJob"] is None
    applied, quit_ = [], []
    app.update_now(get=fake_release(), apply=lambda path, folder: applied.append(path) or True,
                   later=lambda: quit_.append(1))
    assert wait_for(lambda: quit_ == [1])
    assert app.update_job == {"state": "installing", "version": "9.9.9"}
    assert (applied[0] / "AzerothGPS Collector" / "AzerothGPS Collector.exe").is_file()  # (checked, unpacked)


def test_a_download_that_fails_its_checksum_is_never_run(tmp_path, monkeypatch):
    from collector.server import App
    monkeypatch.setattr(U, "REPO", "Owner/Repo")
    config = Config(tmp_path / "app")
    app = App(config)
    app.update_state = {"state": "available", "version": "9.9.9"}
    applied = []
    app.update_now(get=fake_release(sums_ok=False), apply=lambda path, folder: applied.append(path) or True,
                   later=lambda: None)
    assert wait_for(lambda: (app.update_job or {}).get("state") == "failed")
    assert app.update_job["why"] == "the download didn't match its checksum" and applied == []

    def offline(url, limit):
        raise OSError("down")
    app.update_now(get=offline, apply=lambda path, folder: True, later=lambda: None)  # (Try Again)
    assert wait_for(lambda: (app.update_job or {}).get("why") == "no connection")


def test_from_source_it_says_it_cant_install(tmp_path, monkeypatch):
    from collector.server import App
    monkeypatch.setattr(U, "REPO", "Owner/Repo")
    app = App(Config(tmp_path / "app"))
    app.update_now(get=fake_release(), later=lambda: None)  # (the real apply: not the built app, nothing run)
    assert wait_for(lambda: (app.update_job or {}).get("state") == "failed")
    assert "isn't the built app" in app.update_job["why"]


def test_the_download_reports_its_progress(monkeypatch):
    class Resp:
        headers = {"Content-Length": str(600 * 1024)}

        def __init__(self):
            self.left = 600 * 1024

        def read(self, n):
            n = min(n, self.left)
            self.left -= n
            return b"x" * n

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(U.urllib.request, "urlopen", lambda req, timeout=None: Resp())
    seen = []
    assert len(U._get("https://x/a.zip", U.MAX_ZIP, lambda done, total: seen.append((done, total)))) == 600 * 1024
    assert seen[-1] == (600 * 1024, 600 * 1024) and len(seen) == 3

