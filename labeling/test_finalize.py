import json, math
import numpy as np
import pytest
import finalize as F
from score import scene_score, score

RULES = dict(status="draft", iou=.3, centre_m=10, scan_tolerance_m=dict(SC=30, SCW=54), bands_m=[["短", 0, 50], ["長", 50, 1e9]])
CELLS = [dict(id="r0c0", bounds=[0, 0, .01, .01]), dict(id="r0c1", bounds=[.01, 0, .02, .01])]
KX, KY = 111320, 110574


def task(mode="spotlight", code="SL", use="pilot"): return dict(scene="ICEYE_T_" + code, title="測試", mode=mode, use=use, cells=CELLS, image=dict(version="v1"))


def box(x, y, L=100, W=20, turn=0, kind="ship", sure=True):
    u, n = np.array([math.cos(math.radians(turn)), math.sin(math.radians(turn))]) * L / 2, np.array([-math.sin(math.radians(turn)), math.cos(math.radians(turn))]) * W / 2
    return dict(id="x", kind=kind, sure=sure, corners=[[(x + p[0]) / KX, (y + p[1]) / KY] for p in (-u + n, u + n, u - n, -u - n)], length_m=L, width_m=W)


def dot(x, y, **k): return dict(box(x, y, 2, 2, **k), point=[x / KX, y / KY], length_m=None, width_m=None)
def doc(*b, done=("r0c0", "r0c1")): return dict(scene="", boxes=list(b), cells={c: dict(done=True) for c in done})
def run(a, b, V=None, t=None): S = F.analyse(t or task(), [a, b], RULES); return S, (lambda: F.settle(S, V or {}))
def todo(S): return [q["key"] for q in S["items"] if not q["auto"]]


def test_agreed_boxes_are_averaged_without_review():
    S, go = run(doc(box(300, 300, 100, 20, 10)), doc(box(304, 302, 90, 24, 200))); assert todo(S) == []  # 200 度和 20 度是同一方向
    (b,), audit, _ = go(); c, turn, L, W = F.axis(b, S["f"]); assert np.allclose(c, [302, 301], atol=.05) and abs(turn - 15) < .2 and abs(L - 95) < .1 and abs(W - 22) < .1
    assert (b["kind"], b["sure"], b["length_m"], b["source"]) == ("ship", True, 95.0, ["A1", "B1"]) and audit[0]["方式"] == "自動"


def test_direction_average_crosses_the_180_degree_line():
    _, go = run(doc(box(300, 300, turn=178)), doc(box(300, 300, turn=4))); S, _ = run(doc(), doc()); turn = F.axis(go()[0][0], S["f"])[1]; assert abs(turn - 1) < .2


def test_every_kind_of_disagreement_needs_a_decision():
    cases = [(doc(box(300, 300)), doc(), ["A1"]), (doc(), doc(box(300, 300, kind="other")), ["B1"]), (doc(box(300, 300)), doc(box(300, 300, kind="other")), ["A1+B1"]), (doc(box(300, 300)), doc(box(300, 300, sure=False)), ["A1+B1"]),
             (doc(box(300, 300, 60, 60, 0)), doc(box(300, 300, 62, 60, 88)), ["A1+B1"]), (doc(box(300, 300)), doc(box(300, 300), box(300, 308)), ["A1+B1", "B2"]), (doc(box(300, 300, 400, 300, kind="ignore")), doc(), ["A1"])]
    for a, b, want in cases:
        S, go = run(a, b); assert todo(S) == want
        with pytest.raises(ValueError, match="還沒決定"): go()


def test_both_unsure_or_both_other_is_automatic():
    S, go = run(doc(box(300, 300, sure=False), box(900, 300, kind="other")), doc(box(300, 300, sure=False), box(900, 300, kind="other", sure=False))); assert todo(S) == []
    assert [(b["kind"], b["sure"]) for b in go()[0]] == [("ship", False), ("other", True)]


def test_decisions_are_applied_and_checked():
    a, b = doc(box(300, 300)), doc(box(300, 300, sure=False))
    for v, want in dict(ship=[("ship", True)], unsure=[("ship", False)], other=[("other", True)], drop=[]).items(): assert [(q["kind"], q["sure"]) for q in run(a, b, {"A1+B1": dict(verdict=v)})[1]()[0]] == want
    with pytest.raises(ValueError): run(a, b, {"A1+B1": dict(verdict="split"), "A1": dict(verdict="ship")})[1]()
    out, _, close = run(a, b, {"A1+B1": dict(verdict="split"), "A1": dict(verdict="ship"), "B1": dict(verdict="ship")})[1](); assert [q["source"] for q in out] == [["A1"], ["B1"]] and len(close) == 1
    for bad in ({"A1+B1": dict(verdict="tank")}, {"A1+B1": dict(verdict="ship"), "A9": dict(verdict="ship")}):
        with pytest.raises(ValueError): run(a, b, bad)[1]()


def test_different_shapes_need_a_chosen_box():
    a, b = doc(box(300, 300, 100, 20, 0)), doc(box(300, 300, 100, 20, 90)); assert todo(run(a, b)[0]) == ["A1+B1"]
    with pytest.raises(ValueError, match="哪一個框"): run(a, b, {"A1+B1": dict(verdict="ship")})[1]()
    assert run(a, b, {"A1+B1": dict(verdict="ship", shape="B1")})[1]()[0][0]["corners"] == b["boxes"][0]["corners"]


def test_ignore_area_covers_ships_only_when_kept():
    a, b = doc(box(300, 300, 400, 300, kind="ignore")), doc(box(300, 300))
    out, audit, _ = run(a, b, {"A1": dict(verdict="keep")})[1](); assert [q["kind"] for q in out] == ["ignore"] and audit[-1]["判定"].startswith("在不評分區內")
    with pytest.raises(ValueError, match="B1"): run(a, b, {"A1": dict(verdict="drop")})[1]()
    assert [q["kind"] for q in run(a, b, {"A1": dict(verdict="drop"), "B1": dict(verdict="ship")})[1]()[0]] == ["ship"]
    S, go = run(a, doc(box(310, 300, 400, 300, kind="ignore"), box(300, 300))); assert todo(S) == ["B2"] and len(go()[0]) == 2  # 兩人都畫：自動保留，裡面的船不必決定


def test_only_cells_finished_by_both_count():
    a, b = doc(box(300, 300), box(1500, 300)), doc(box(300, 300), done=("r0c0",)); S, go = run(a, b); assert S["both"] == {"r0c0"} and todo(S) == []
    assert [(q["sure"], q["how"]) for q in go()[0]] == [(True, "自動"), (False, "自動")]


def test_scan_points_use_midpoint_and_review_ambiguous():
    t = task("scan", "SC"); S, go = run(doc(dot(300, 300)), doc(dot(320, 300)), t=t); assert todo(S) == [] and np.allclose(go()[0][0]["point"], [310 / KX, 300 / KY], atol=1e-8) and go()[0][0]["length_m"] is None
    assert todo(run(doc(dot(300, 300)), doc(dot(335, 300)), t=t)[0]) == ["A1", "B1"] and todo(run(doc(dot(300, 300)), doc(dot(320, 300), dot(280, 300)), t=t)[0])[0].startswith("A1+")


def store(folder, a, b, use="pilot"):
    (folder / "tasks.json").write_text(json.dumps([task(use=use)]), encoding="utf-8")
    for w, d in (("A", a), ("B", b)): (folder / "labels" / w).mkdir(parents=True, exist_ok=True); (folder / "labels" / w / "ICEYE_T_SL.json").write_text(json.dumps(d), encoding="utf-8")


def test_build_writes_once_and_scores(tmp_path):
    store(tmp_path, doc(box(300, 300), box(700, 300)), doc(box(300, 300))); raw = (tmp_path / "labels/A/ICEYE_T_SL.json").read_bytes(); tasks, docs = F.load("", ["A", "B"], RULES, folder=tmp_path)
    j = dict(format="final-review/1", set="", who=["A", "B"], digest=F.digest(tasks, docs, RULES), locked="t", decisions={"ICEYE_T_SL": {}})
    with pytest.raises(ValueError): F.build(j, RULES, tmp_path)
    assert not (tmp_path / "labels_final").exists(); j["decisions"]["ICEYE_T_SL"]["A2"] = dict(verdict="ship"); F.build(j, RULES, tmp_path); d = json.loads((tmp_path / "labels_final/ICEYE_T_SL.json").read_text(encoding="utf-8")); assert d["final"] and (tmp_path / "labels/A/ICEYE_T_SL.json").read_bytes() == raw
    r = scene_score(task(), d, [box(300, 300)], RULES); assert (r["命中"], r["漏檢"], r["誤報"], r["完成格"]) == (1, 1, 0, 2)
    with pytest.raises(ValueError, match="不覆蓋"): F.build(j, RULES, tmp_path)


def test_changed_labels_or_rules_invalidate_decisions(tmp_path):
    a = doc(box(300, 300), box(900, 300)); store(tmp_path, a, a); tasks, docs = F.load("", ["A", "B"], RULES, folder=tmp_path); j = dict(format="final-review/1", set="", who=["A", "B"], digest=F.digest(tasks, docs, RULES), locked="t", decisions={})
    with pytest.raises(ValueError, match="變過"): F.build(j, dict(RULES, iou=.5), tmp_path)
    store(tmp_path, dict(a, boxes=a["boxes"][::-1]), a)  # 只改順序，編號就會指到別的框
    with pytest.raises(ValueError, match="變過"): F.build(j, RULES, tmp_path)


def test_loading_guards(tmp_path):
    store(tmp_path, doc(), doc(done=("r0c0",)))
    with pytest.raises(ValueError, match="1 格沒標完"): F.load("", ["A", "B"], RULES, folder=tmp_path)
    F.load("", ["A", "B"], RULES, True, tmp_path)
    for who in (["A", "A"], ["A", "C"]):
        with pytest.raises(ValueError): F.load("", who, RULES, True, tmp_path)
    store(tmp_path, doc(), doc(), "test")
    with pytest.raises(ValueError, match="凍結"): F.load("", ["A", "B"], RULES, folder=tmp_path)


def test_test_scenes_are_scored_with_final_reference_only():
    t = task(use="test"); r = dict(RULES, status="frozen", frozen_at="t"); fp = {t["scene"]: dict(type="Polygon", coordinates=[[[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]]])}; found = dict(name="n", scenes={t["scene"]: []})
    with pytest.raises(ValueError, match="定稿"): score([t], {t["scene"]: doc()}, found, r, fp)
    assert score([t], {t["scene"]: dict(doc(), final=True)}, found, r, fp)["各景"][t["scene"]]["誤報"] == 0
