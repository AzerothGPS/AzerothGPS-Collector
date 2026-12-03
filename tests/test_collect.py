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
    got["records"]["1257:0:1:1:30"]["n"] = 2  # (seen again)
    fail = lambda path, body: {"ok": False, "code": "slow-down"}  # noqa: E731
    e = s.upload(got, "", "x", now=200, post=fail)
    assert not e["ok"] and s.upload(got, "", "x", now=210, post=ok) is None  # (waiting after the failure)
    e = s.upload(got, "", "x", now=200 + C.RETRY_AFTER, post=ok)
    assert e["ok"] and e["records"] == 1
    ov = C.overview(got, C.Sender(tmp_path / "app"))
    assert ov["npcs"] == 2 and ov["guards"] == 1 and ov["objects"] == 1 and ov["uploads"] == 2 and ov["pendingRecords"] == 0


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
