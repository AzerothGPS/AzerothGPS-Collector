"""AzerothGPS 1.4.8's records: an NPC's own info ("i") and a vendor's stock ("v") sent as the addon packs them, the
sighting's two faction fields, the upload's header with the addon's version and language, the app's own version in
the upload, and the record types the same as types.json (the addon's, field by field)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector import VERSION  # noqa: E402
from collector import collect as C  # noqa: E402
from collector import luaparse  # noqa: E402

SAVED = '''AzerothGPS_Collected = {
["v"] = 1,
["addon"] = "1.4.8",
["locale"] = "deDE",
["records"] = {
["231000:0:1:1:30"] = { ["t"] = "n", ["id"] = 231000, ["name"] = "Kirin Tor Quartermaster", ["cont"] = 0, ["x"] = 30.0,
  ["y"] = 40.0, ["prec"] = 5, ["react"] = 5, ["level"] = 30, ["first"] = 1, ["last"] = 2, ["n"] = 1, ["fg"] = "h",
  ["pf"] = "h" },
},
["npcinfo"] = {
["231000"] = { ["t"] = "i", ["id"] = 231000, ["name"] = "Kirin Tor Quartermaster", ["title"] = "Quartermaster",
  ["fg"] = "h", ["svc"] = "gvr", ["qo"] = { 121, -- [1]
  122, -- [2]
  }, ["lmin"] = 30, ["lmax"] = 30, ["first"] = 1, ["last"] = 2, ["n"] = 1, ["tags"] = { "abc123" } },
["5"] = { ["t"] = "i", ["id"] = 5 },
},
["vendors"] = {
["231000"] = { ["t"] = "v", ["id"] = 231000, ["name"] = "Kirin Tor Quartermaster", ["items"] = { 117, 159, 4540 },
  ["first"] = 1, ["last"] = 2, ["n"] = 1 },
},
}
'''


def _collected(tmp_path):
    p = tmp_path / "AzerothGPS.lua"
    p.write_text(SAVED, encoding="utf-8")
    return luaparse.load_savedvariables(p)["AzerothGPS_Collected"]


def test_npc_info_and_stock_go_as_the_addon_packs_them(tmp_path):
    got = _collected(tmp_path)
    s = C.Sender(tmp_path / "app")
    sent = []
    e = s.upload(got, "", "0123456789abcdef", now=100,
                 post=lambda path, body: sent.append(body) or {"ok": True, "id": "a" * 32})
    assert e["ok"] and e["records"] == 3  # (the "i" record with no name isn't sent)
    body = sent[0]
    assert body["data"].startswith("AGPSC3 1.4.8 deDE\n") and body["app"] == VERSION
    items = body["data"].split("\n", 1)[1].split(";")
    info = next(i for i in items if i.startswith("!i,"))
    assert info == "!i,4y8o,Kirin Tor Quartermaster,Quartermaster,h,gvr,,,3d/3e,,u,u,,1,2,1,abc123"
    assert next(i for i in items if i.startswith("!v,")) == "!v,4y8o,Kirin Tor Quartermaster,39/4f/3i4,1,2,1"
    sight = next(i for i in items if i.startswith("!n,")).split(",")
    assert sight[-2:] == ["h", "h"] and len(sight) == 20


def test_an_older_addons_data_keeps_its_old_header(tmp_path):
    got = _collected(tmp_path)
    del got["addon"]
    assert C.header(got, [{"_t": "o"}]) == C.HEADER2 and C.header(got, [{"id": 1}]) == C.HEADER
    got["addon"], got["locale"] = "1.4.8 bad", "deDE"
    assert C.header(got, []) == C.HEADER


def test_the_types_are_the_addons():
    spec = json.loads((Path(C.__file__).parent / "types.json").read_text(encoding="utf-8"))["types"]

    def plain(fields):
        return [f.rstrip("?") for f in fields]

    for t, (tbl, fields) in C.TYPES.items():
        assert spec[t]["table"] == tbl and plain(spec[t]["fields"]) == fields.split(), t
    assert plain(spec["n"]["fields"]) == C.SIGHTING.split() and spec["n"]["table"] == "records"
    assert set(spec) == set(C.TYPES) | {"n"} and spec["n"]["legacy"] == C.SIGHTING_LEGACY
    # (what can't be sent without: the fields the addon doesn't mark "?")
    for t, need in C.REQUIRED.items():
        assert set(need) == {f.split(":")[0] for f in spec[t]["fields"] if not f.endswith("?")}, t
