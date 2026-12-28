import itertools, json, math, random
from pathlib import Path
import pytest
import scan_agreement as sa, score as sc
LON, LAT = 10.0, 0.0; KX, KY = 111320.0, 110574.0
ll = lambda x, y: [LON + x / KX, LAT + y / KY]; RULES = dict(status="draft", frozen_at=None, iou=.3, centre_m=10, scan_tolerance_m=dict(SC=30, SCW=54), bands_m=[["短", 0, 50], ["長", 50, 1e9]])


def bx(x, y, length=100, width=20, kind="ship", sure=True, **k): return dict(kind=kind, sure=sure, length_m=length, corners=[ll(x + a * length / 2, y + b * width / 2) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))], **k)
def dot(x, y, kind="ship", sure=True): return dict(bx(x, y, 2, 2, kind, sure), point=ll(x, y), length_m=None)
def cell(i, x, size=1000): return dict(id=f"c{i}", bounds=[*ll(x, 0), *ll(x + size, size)])
def task(mode="spotlight", n=2, use="pilot", code="SL"): return dict(scene=f"ICEYE_T_{code}", title="T", mode=mode, use=use, cells=[cell(i, i * 1000) for i in range(n)])
def ref(*b, done=("c0", "c1")): return dict(scene="", boxes=list(b), cells={c: dict(done=True) for c in done})
def run(r, d, t=None, **k): return sc.scene_score(t or task(), r, d, RULES, **k)


def test_box_rules_iou_or_centre():
    r = ref(bx(500, 500)); near = lambda d: run(r, [d])["命中"]
    assert near(bx(545, 500)) == 1 and near(bx(560, 500)) == 0           # IoU 0.38、0.25
    assert near(bx(505, 505, 10, 4)) == 1 and near(bx(500, 512, 100, 4)) == 0  # 中心 7 公尺；12 公尺且框不重疊


def test_duplicates_unsure_other_and_ignore():
    r = ref(bx(200, 200), bx(500, 500, sure=False), bx(700, 700, kind="other"), bx(1500, 500, 400, 400, kind="ignore"), bx(1500, 500))
    q = run(r, [bx(200, 200), bx(203, 200), bx(500, 500), bx(502, 500), bx(700, 700), bx(1500, 600)])
    assert [q[k] for k in sc.COUNTS] == [1, 0, 2, 2, 1, 0, 1] and q["確定的船"] == 1
    assert q["面積"] == pytest.approx(2 - .16, abs=1e-3)  # 不評分區從分母扣除


def test_only_finished_cells_and_borders():
    r = ref(bx(500, 500), bx(1003, 300), bx(1500, 500), done=("c0",)); q = run(r, [bx(1500, 500), bx(998, 300), bx(500, 500)])
    assert (q["命中"], q["漏檢"], q["誤報"], q["配到格外的船"], q["完成格"]) == (1, 0, 0, 1, 1) and q["面積"] == pytest.approx(1, abs=1e-3)
    assert run(ref(bx(998, 300), done=("c0",)), [bx(1002, 300)])["命中"] == 1  # 偵測中心剛好落在格外，仍可配到格內的船


def test_footprint_reduces_area():
    fp = dict(type="Polygon", coordinates=[[ll(0, 0), ll(1500, 0), ll(1500, 1000), ll(0, 1000), ll(0, 0)]]); assert run(ref(), [], footprint=fp)["面積"] == pytest.approx(1.5, abs=1e-3)


def test_scan_uses_centres_per_scene_type():
    for code, yes, no in (("SC", 29, 31), ("SCW", 53, 55)):
        t = task("scan", code=code); r = ref(dot(500, 500)); assert run(r, [dict(point=ll(500 + yes, 500))], t)["命中"] == 1 and run(r, [dict(point=ll(500 + no, 500))], t)["命中"] == 0
    assert run(ref(dot(500, 500)), [bx(520, 500)], task("scan", code="SC"))["命中"] == 1  # 偵測器給框時取中心


def test_matching_is_optimal():
    random.seed(3); rule = dict(RULES, tol=30)
    for _ in range(200):
        R, D = ([sc.item(dot(random.random() * 90, random.random() * 90), sc.planar((LON, LAT))) for _ in range(random.randint(1, 4))] for _ in range(2)); best = (0, 0)
        for k in range(1, min(len(R), len(D)) + 1):
            for a in itertools.combinations(range(len(R)), k):
                for b in itertools.permutations(range(len(D)), k):
                    q = [R[i]["centre"].distance(D[j]["centre"]) for i, j in zip(a, b)]
                    if max(q) <= 30: best = min(best, (-k, sum(q)))
        m = sc.match(R, D, rule, True); assert len(m) == -best[0] and sum(R[i]["centre"].distance(D[j]["centre"]) for i, j in m) == pytest.approx(best[1])


def test_totals_missing_scenes_and_freeze():
    a, b = task(), dict(task("scan", code="SC")); refs = {a["scene"]: ref(), b["scene"]: ref(dot(500, 500))}; f = dict(name="X", scenes={a["scene"]: [bx(500, 500)], b["scene"]: []}); r = sc.score([a, b], refs, f, RULES)
    assert r["模式"]["聚束"]["召回率"] is None and r["模式"]["聚束"]["精確率"] == 0 and r["模式"]["掃描（只看位置）"]["召回率"] == 0 and r["模式"]["掃描（只看位置）"]["精確率"] is None and "無法計算" in sc.text(r["模式"]["聚束"])
    with pytest.raises(ValueError, match="缺少"): sc.score([a, b], refs, dict(name="X", scenes={}), RULES)
    t = [dict(a, use="test")]
    for bad in (RULES, dict(RULES, status="frozen")):
        with pytest.raises(ValueError, match="凍結"): sc.score(t, refs, f, bad)
    sc.score(t, refs, f, dict(RULES, status="frozen", frozen_at="2027-02-01"))


@pytest.mark.parametrize("case", json.loads((Path(__file__).parent / "score_examples.json").read_text(encoding="utf-8")), ids=lambda c: c["name"])
def test_hand_worked_examples(case):
    """預期值由手算得出，和輸入一起放在 score_examples.json，供審查者獨立核對。"""
    s = case["task"]["scene"]; r = sc.score([case["task"]], {s: case["reference"]}, dict(name="虛構", scenes={s: case["detections"]}), RULES)["各景"][s]
    assert {k: r[k] for k in case["expected"]} == pytest.approx(case["expected"], rel=1e-6)


# ---- 掃描一致性 ----
def scan(a, b, code="SC", decide=None):
    t = task("scan", code=code); d = [ref(*a), ref(*b)]; both = {"c0", "c1"}; A, B = (sa.points(q, t, both) for q in d); p, g = sa.candidates(A, B, sa.nominal(t["scene"])); return dict(task=t, docs=d, both=both, A=A, B=B, pairs=p, groups=g)


def test_candidates_list_every_pair_and_group():
    s = scan([dot(300, 300), dot(400, 300)], [dot(310, 300), dot(420, 300), dot(900, 900)]); assert s["pairs"] == [(0, 0), (0, 1), (1, 0), (1, 1)] and len(s["groups"]) == 1 and len(s["groups"][0]) == 4


def test_decisions_are_checked():
    s = scan([dot(300, 300), dot(400, 300, "other")], [dot(310, 300), dot(402, 300), dot(900, 900)]); k = s["task"]["scene"]; ev = lambda *v: sa.evaluate([s], {k: [dict(zip(("a", "b", "verdict", "reason"), q)) for q in v]})
    r = ev((0, 0, "same"), (0, 1, "different"), (1, 0, "different"), (1, 1, "same"))["景"][0]; assert (r["確認對數"], r["類別分歧"], r["未配對的船"], r["中心差"]) == (1, 1, [0, 1], [10.0])
    r = ev((0, 0, "unclear"), (0, 1, "different"), (1, 0, "different"), (1, 1, "different"))["景"][0]; assert (r["確認對數"], r["歧義對數"], r["未配對的船"]) == (0, 1, [0, 2])
    for bad in ([(0, 0, "same")], [(0, 0, "same"), (0, 1, "same"), (1, 0, "different"), (1, 1, "different")], [(0, 0, "same"), (0, 1, "different"), (1, 0, "different"), (1, 1, "different"), (0, 2, "different", " ")]):
        with pytest.raises(ValueError): ev(*bad)
    assert ev((0, 0, "different"), (0, 1, "different"), (1, 0, "different"), (1, 1, "different"), (0, 2, "same", "兩人都說是同一個"))["景"][0]["補提"] == 1


def test_tolerance_rules():
    a, b = "X_SC", "Y_SCW"; assert sa.tolerance({a: [5] * 19, b: []})[2] == {a: (30, "無"), b: (54, "無")}  # 不足 20 對
    assert sa.tolerance({a: [5] * 40, b: []})[0].startswith("配對不足")  # 有一景沒有共同目標
    how, p, t = sa.tolerance({a: [15 * 1.5] * 15, b: [27 * 1.5] * 15}); assert p == pytest.approx(1.5) and t == {a: (22.5, "無"), b: (40.5, "無")}
    assert sa.tolerance({a: [3] * 15, b: [3] * 15})[2] == {a: (15, "下限"), b: (27, "下限")} and sa.tolerance({a: [45] * 15, b: [81] * 15})[2] == {a: (45, "無"), b: (60, "上限")}


def test_digest_detects_changes():
    d = ref(dot(1, 1)); e = ref(dot(1, 2)); assert sa.digest([d]) != sa.digest([e]) and sa.digest([d]) == sa.digest([dict(d, saved="x")])
