"""AzerothGPS 1.4.11's guide NPCs ("!g", the addon's `guidenpcs`, item 279): a guide step named an NPC the addon's data
has nowhere near the step's point, and its real spot once the player targeted or talked to it. Uploaded with the rest,
packed as the addon's V.PackTyped writes it."""

from collector import collect as C


def test_a_guide_npc_record_is_uploaded_as_the_addon_packs_it():
    got = {"guidenpcs": {"craven drok:1:89:-216": {
        "kind": "seen", "id": 5639, "cont": 1, "x": 1787.5, "y": -4307.6, "map": 1454, "nx": 1806.9, "ny": -4321.1,
        "prec": 10, "first": 100, "last": 200, "n": 2, "name": "Craven Drok", "guide": "rxp", "sub": "Cleft of Shadow"},
        "partial": {"kind": "missing", "cont": 1, "name": "Nobody"}}}
    rows = C.typed_rows(got)
    assert [(t, r["name"]) for t, _, r in rows] == [("g", "Craven Drok")]  # (one lacking its point: not sent)
    text = C.pack_typed("g", rows[0][2])
    f = text.split(",")
    assert f[0] == "!g" and f[1] == "seen" and int(f[2], 36) == 5639 and f[14] == "Craven Drok" and f[15] == "rxp"
    assert len(f) == 17 and int(f[4], 36) == 17875 and int(f[7], 36) == 18069
