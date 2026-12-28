import json, math
import pytest
from agreement import compare
from label_app import make

CELLS = [dict(id="r0c0", bounds=[0, 0, .01, .01], zone="外海", sea=1), dict(id="r0c1", bounds=[.01, 0, .02, .01], zone="外海", sea=1)]


def ship(x, y, length=100, kind="ship", sure=True):
    a, b = length / 111320 / 2, 10 / 110574
    return dict(id=f"{x}{y}", kind=kind, sure=sure, corners=[[x - a, y - b], [x + a, y - b], [x + a, y + b], [x - a, y + b]], length_m=length, width_m=20)


def doc(*b, done=("r0c0", "r0c1")): return dict(scene="ICEYE_T", rev=0, boxes=list(b), cells={c: dict(done=True, seconds=5) for c in done})


def test_agreement_counts_matches_and_misses():
    r = compare(doc(ship(.002, .002), ship(.006, .006, 20)), doc(ship(.00205, .002), ship(.015, .005)), CELLS)
    assert [len(r[k]) for k in ("matched", "only_a", "only_b")] == [1, 1, 1] and r["only_a"] == [20]


def test_unsure_ignored_and_unfinished_are_not_scored():
    a = doc(ship(.002, .002, sure=False), ship(.006, .006), ship(.015, .005))
    b = doc(ship(.006, .006, 400, "ignore"), done=("r0c0",))
    r = compare(a, b, CELLS)
    assert [len(r[k]) for k in ("matched", "only_a", "only_b")] == [0, 0, 0] and r["skipped"] == 2


def test_each_box_matches_once():
    r = compare(doc(ship(.002, .002)), doc(ship(.002, .002), ship(.00201, .002)), CELLS)
    assert len(r["matched"]) == 1 and len(r["only_b"]) == 1


@pytest.fixture
def client(tmp_path):
    class One: scenes = {}
    (tmp_path / "tasks.json").write_text(json.dumps([dict(scene="ICEYE_T", order=1, title="測試", time="2026-01-01", mode="spotlight", cells=CELLS)]), encoding="utf-8")
    c = make(tmp_path / "tasks.json", tmp_path / "labels", catalog=One()).test_client(); c.folder = tmp_path / "labels"; return c


def test_save_load_and_keep_previous(client):
    u = "/api/label/a/ICEYE_T"
    assert client.get(u).json["saved"] is None
    assert client.put(u, json=doc(ship(.002, .002))).json["rev"] == 1
    assert client.put(u, json={**doc(), "rev": 1}).json["rev"] == 2
    assert client.get("/api/label/A/ICEYE_T").json["saved"]["boxes"] == []
    assert len(json.loads((client.folder / "A/ICEYE_T.bak").read_text(encoding="utf-8"))["boxes"]) == 1
    assert client.get("/api/label/B/ICEYE_T").json["saved"] is None  # 看不到對方
    t = client.get("/api/label/A/tasks").json[0]; assert (t["done"], t["total"], t["ships"]) == (2, 2, 0)


def test_stale_and_bad_documents_are_refused(client):
    u = "/api/label/A/ICEYE_T"; client.put(u, json=doc())
    assert client.put(u, json=doc(ship(.002, .002))).status_code == 409
    bad = ship(.1, .1); bad["corners"][0] = [999, 0]
    for d in (doc(bad), doc(ship(.1, .1, kind="tank")), doc(done=("r9c9",)), {**doc(), "scene": "X"}): assert client.put(u, json={**d, "rev": 1}).status_code == 400
    assert client.put("/api/label/..%2Fx/ICEYE_T", json=doc()).status_code == 404 and client.put("/api/label/A/ICEYE_NO", json=doc()).status_code == 404
    assert client.put(u, json={**doc(), "rev": 1}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_import_checks_and_never_overwrites_local_labels(tmp_path):
    from import_labels import load
    t = tmp_path / "tasks.json"; t.write_text(json.dumps([dict(scene="ICEYE_T", title="測試", image=dict(version="v1"), cells=CELLS)]), encoding="utf-8"); s = tmp_path / "labels"; f = tmp_path / "in.json"
    def send(rev, who="b", version="v1", box=()): f.write_text(json.dumps(dict(who=who, scenes=[{**doc(*box), "rev": rev, "image_version": version}])), encoding="utf-8"); load(f, t, s)
    saved = lambda who="B": json.loads((s / who / "ICEYE_T.json").read_text(encoding="utf-8"))
    send(2, box=[ship(.002, .002)]); assert saved()["rev"] == 2 and saved()["who"] == "B"
    send(1); assert saved()["rev"] == 2  # 舊檔不蓋新檔
    send(3); assert saved()["rev"] == 3
    (s / "A").mkdir(); (s / "A/ICEYE_T.json").write_text(json.dumps(doc()), encoding="utf-8")
    for bad in (dict(who="a"), dict(who="../x"), dict(version="v0")):
        with pytest.raises(SystemExit): send(9, **bad)
    with pytest.raises(ValueError): send(9, box=[ship(.1, .1, kind="tank")])
    assert saved()["rev"] == 3 and "imported" not in saved("A")


def test_point_scenes_accept_centres_only():
    import pytest
    from label_app import check
    cells = [dict(id="r0c0"), dict(id="r0c1")]; dot = dict(ship(0, 0), point=[0.001, 0.001], length_m=None, width_m=None); task = lambda p: dict(scene="ICEYE_T", cells=cells, point=p)
    check(doc(dot), task(True)); check(doc(ship(0, 0, kind="ignore")), task(True)); check(doc(ship(0, 0)), task(False))
    for bad, p in ((ship(0, 0), True), (dot, False), (dict(dot, point=[200, 0]), True), (dict(dot, kind="ignore"), True)):
        with pytest.raises(ValueError): check(doc(bad), task(p))
