"""AzerothGPS 1.4.16's caves' ways in ("!e", the addon's `caveways`): where a player went indoors or out with no way in
known near (a cave entrance the addon's data lacks). Uploaded with the rest, packed as the addon's V.PackTyped writes
it."""

from collector import collect as C


def test_a_cave_way_record_is_uploaded_as_the_addon_packs_it():
    got = {"caveways": {"in:0:-806:-422": {
        "kind": "in", "cont": 0, "x": -8057.5, "y": -4219.7, "z": 12.3, "map": 2548, "dir": 90, "at": "open",
        "first": 100, "last": 200, "n": 2, "sub": "Twilight Camp", "tags": ["ab12"]},
        "partial": {"kind": "out", "cont": 0, "first": 1, "last": 1, "n": 1}}}
    rows = C.typed_rows(got)
    assert [(t, r["kind"]) for t, _, r in rows] == [("e", "in")]  # (one lacking its spot: not sent)
    f = C.pack_typed("e", rows[0][2]).split(",")
    assert f[0] == "!e" and f[1] == "in" and f[2] == "0" and int(f[3], 36) == -80575 and int(f[4], 36) == -42197
    assert int(f[7], 36) == 90 and f[8] == "open" and f[9] == "" and f[13] == "Twilight Camp" and f[14] == "ab12"
    assert len(f) == 15


def test_the_upload_carries_them_with_the_typed_header(tmp_path):
    sender = C.Sender(tmp_path)
    got = {"addon": "1.4.16", "locale": "enUS", "caveways": {"k": {
        "kind": "in", "cont": 0, "x": 1.0, "y": 2.0, "at": "cave", "ck": 71446, "first": 1, "last": 2, "n": 1}}}
    recs, _ = sender.pending(got)
    assert [r["_t"] for r in recs] == ["e"]
    assert C.header(got, recs).startswith("AGPSC")
