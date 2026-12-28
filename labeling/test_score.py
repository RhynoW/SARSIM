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
    assert [q[k] for k in sc.COUNTS] == [1, 0, 2, 2, 1, 0, 1, 1, 0, 0] and q["確定的船"] == 1
    assert q["面積"] == pytest.approx(2 - .16, abs=1e-3)  # 不評分區從分母扣除


def test_only_finished_cells_and_borders():
    r = ref(bx(500, 500), bx(1003, 300), bx(1500, 500), done=("c0",)); q = run(r, [bx(1500, 500), bx(998, 300), bx(500, 500)])
    assert (q["命中"], q["漏檢"], q["誤報"], q["配到格外的船"], q["完成格"]) == (1, 0, 0, 1, 1) and q["面積"] == pytest.approx(1, abs=1e-3)
    assert run(ref(bx(998, 300), done=("c0",)), [bx(1002, 300)])["命中"] == 1  # 偵測中心剛好落在格外，仍可配到格內的船


def area(x0, x1): return dict(type="Polygon", coordinates=[[ll(x, y) for x, y in ((x0, -1000), (x1, -1000), (x1, 2000), (x0, 2000), (x0, -1000))]])


def test_points_outside_the_image_never_count():
    """影像只涵蓋格子的一半：影像外的船和偵測，對命中、漏檢、誤報都沒有貢獻。"""
    r = run(ref(bx(200, 500), bx(800, 500), bx(700, 200, sure=False)), [bx(200, 500), bx(800, 500), bx(900, 900), bx(700, 200)], task(n=1), footprint=area(0, 500)); assert [r[k] for k in sc.COUNTS] == [1, 0, 0, 0, 0, 0, 0, 0, 0, 3] and r["確定的船"] == 1 and r["面積"] == pytest.approx(.5, abs=1e-3)
    q = lambda fp: run(ref(bx(998, 300), done=("c0",)), [bx(1002, 300)], footprint=fp); assert q(area(0, 1500))["命中"] == 1 and (q(area(0, 1000))["命中"], q(area(0, 1000))["漏檢"]) == (0, 1)  # 格外但在影像內仍可配對
    assert run(ref(), [], footprint=area(0, 1500))["面積"] == pytest.approx(1.5, abs=1e-3)


def test_duplicate_of_a_hit_ship_beats_unsure_and_outer():
    """同時符合已命中的船、不確定目標與格外的船：先列為重複誤報。"""
    t = task("scan", code="SC"); r = ref(dot(990, 500), dot(995, 520, sure=False), dot(1010, 500), done=("c0",)); q = run(r, [dict(point=ll(*p)) for p in ((990, 500), (993, 508), (985, 545))], t)
    assert [q[k] for k in ("命中", "漏檢", "誤報", "誤報中屬於重複偵測", "其中也靠近不確定目標", "落在不確定目標", "配到格外的船")] == [1, 0, 1, 1, 1, 1, 0]
    assert "誤報中屬於重複偵測 1（其中也靠近不確定目標 1）" in sc.text(dict(q, **sc.rates(q)))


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
    a, b = task(), dict(task("scan", code="SC")); refs = {a["scene"]: ref(), b["scene"]: ref(dot(500, 500))}; f = dict(name="X", scenes={a["scene"]: [bx(500, 500)], b["scene"]: []}); fp = {t["scene"]: area(0, 2000) for t in (a, b)}; r = sc.score([a, b], refs, f, RULES, fp)
    assert r["模式"]["聚束"]["召回率"] is None and r["模式"]["聚束"]["精確率"] == 0 and r["模式"]["掃描（只看位置）"]["召回率"] == 0 and r["模式"]["掃描（只看位置）"]["精確率"] is None and "無法計算" in sc.text(r["模式"]["聚束"])
    with pytest.raises(ValueError, match="缺少"): sc.score([a, b], refs, dict(name="X", scenes={}), RULES)
    t = [dict(a, use="test")]
    for bad in (RULES, dict(RULES, status="frozen")):
        with pytest.raises(ValueError, match="凍結"): sc.score(t, refs, f, bad)
    ok = dict(RULES, status="frozen", frozen_at="2027-02-01"); refs = {k: dict(v, final=True) for k, v in refs.items()}; sc.score(t, refs, f, ok, fp)
    with pytest.raises(ValueError, match="影像範圍"): sc.score(t, refs, f, ok)
    with pytest.raises(ValueError, match="影像範圍"): sc.score([a, b], refs, f, RULES, {a["scene"]: fp[a["scene"]]})


@pytest.mark.parametrize("case", json.loads((Path(__file__).parent / "score_examples.json").read_text(encoding="utf-8")), ids=lambda c: c["name"])
def test_hand_worked_examples(case):
    """預期值由手算得出，和輸入一起放在 score_examples.json，供審查者獨立核對。"""
    s = case["task"]["scene"]; r = sc.score([case["task"]], {s: case["reference"]}, dict(name="虛構", scenes={s: case["detections"]}), RULES)["各景"][s] if "footprint" not in case else sc.score([case["task"]], {s: case["reference"]}, dict(name="虛構", scenes={s: case["detections"]}), RULES, {s: case["footprint"]})["各景"][s]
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


def test_tolerance_uses_only_pairs_both_readers_are_sure_of():
    """25 對確認，其中 6 對有一方不確定：只剩 19 對，不足 20；不確定的對距離大，也不影響容差。"""
    def ev(vague):
        A = [dot(10 + 38 * i, 300) for i in range(25)]; s = scan(A, [dot(10 + 38 * i + (25 if i < vague else 12), 300, sure=i >= vague) for i in range(25)]); k = s["task"]["scene"]; return sa.evaluate([s], {k: [dict(a=a, b=b, verdict="same" if a == b else "different") for a, b in s["pairs"]]})
    r = ev(6); assert (r["合計確認對數"], r["合計用於容差的對數"], r["正規化第95百分位"]) == (25, 19, None) and r["景"][0]["含不確定的對數"] == 6 and len(r["景"][0]["稽核"]) > 25
    r = ev(5); assert r["合計用於容差的對數"] == 20 and r["正規化第95百分位"] == pytest.approx(.8) and r["景"][0]["含不確定的中心差"] == [25.0] * 5


def test_tolerance_rules():
    a, b = "X_SC", "Y_SCW"; assert sa.tolerance({a: [5] * 19, b: []})[2] == {a: (30, "無"), b: (54, "無")}  # 不足 20 對
    assert sa.tolerance({a: [5] * 40, b: []})[0].startswith("配對不足")  # 有一景沒有共同目標
    how, p, t = sa.tolerance({a: [15 * 1.5] * 15, b: [27 * 1.5] * 15}); assert p == pytest.approx(1.5) and t == {a: (22.5, "無"), b: (40.5, "無")}
    assert sa.tolerance({a: [3] * 15, b: [3] * 15})[2] == {a: (15, "下限"), b: (27, "下限")} and sa.tolerance({a: [45] * 15, b: [81] * 15})[2] == {a: (45, "無"), b: (60, "上限")}


def test_digest_detects_changes():
    d = ref(dot(1, 1)); e = ref(dot(1, 2)); assert sa.digest([d]) != sa.digest([e]) and sa.digest([d]) == sa.digest([dict(d, saved="x")])
