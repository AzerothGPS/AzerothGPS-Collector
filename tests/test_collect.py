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
