import io, json, sys, time
import numpy as np, pytest, trimesh
from flask import Flask
from PIL import Image
import web

FAKE = """import sys,json,numpy as np,trimesh
from pathlib import Path
d=Path(sys.argv[1]); assert len(sys.argv)>2
if '{fail}'=='yes': print('boom: out of memory',file=sys.stderr); sys.exit(3)
m=trimesh.creation.box((1,.2,.3)); print(json.dumps(dict(text='x',done=.5)),flush=True)
A=[a for a in sys.argv[2:] if not a.startswith('--')]; n=len(A); (d/'bow.txt').write_text(''.join(a for a in sys.argv if a.startswith('--')))
for k in range(n): np.savez(d/f'mesh_{k:02}.npz',v=m.vertices.astype('float32')*(1+k),f=m.faces.astype('int32'),c=np.full((8,3),128,'uint8'))
print(json.dumps(dict(text='y',done=1,chosen=n-1,candidates=[dict(photo=k,match=[.9]*n,mean=.9,triangles=12,extent=[1,.2,.3+.1*(n-1-k)]) for k in range(n)])))"""


def make(tmp_path, fail="no"):
    s = tmp_path / "fake.py"; s.write_text(FAKE.replace("{fail}", fail), encoding="utf8"); a = Flask("t"); a.register_blueprint(web.blueprint(tmp_path / "models", [sys.executable, str(s)], tmp_path / "examples", tmp_path / "fleet.json")); return a.test_client()


def photo(size=(200, 100), kind="PNG"): b = io.BytesIO(); Image.new("RGB", size, (90, 90, 90)).save(b, kind); b.seek(0); return b
def post(c, *p, name="測試船", **k): return c.post("/api/sim/models", data=dict(k, name=name, photos=[(x, "../../a.png") for x in p]))


def wait(c, i):
    for _ in range(200):
        m = c.get(f"/api/sim/models/{i}").json
        if m["state"] in ("ready", "failed"): return m
        time.sleep(.05)
    raise AssertionError(m)


def test_photo_to_image(tmp_path):
    c = make(tmp_path); r = post(c, photo(), photo(kind="JPEG")); assert r.status_code == 202; i = r.json["id"]; m = wait(c, i); assert m["state"] == "ready" and m["photos"] == 2 and m["name"] == "測試船"
    b = c.get(f"/api/sim/models/{i}/mesh.bin").data; nv, nf = np.frombuffer(b[:8], "<u4"); assert (nv, nf) == (8, 12) and len(b) == 8 + 8 * 12 + 12 * 12 + 24
    assert c.post(f"/api/sim/models/{i}/shots", json={}).status_code == 400                         # 未設尺寸
    assert c.post(f"/api/sim/models/{i}/pose", json=dict(turn=np.eye(3).tolist(), dims=[60, 12, 18])).json["dims"] == [60, 12, 18]
    s = c.post(f"/api/sim/models/{i}/shots", json=dict(incidence=40, heading=30)); assert s.status_code == 200, s.json; s = s.json["id"]
    for k in ("image", "parts"): assert c.get(f"/api/sim/models/{i}/shots/{s}/{k}").data[:4] == b"\x89PNG"
    j = json.loads(c.get(f"/api/sim/models/{i}/shots/{s}/json").data); assert j["incidence"] == 40 and "模擬" in j["note"]
    import rasterio
    with rasterio.io.MemoryFile(c.get(f"/api/sim/models/{i}/shots/{s}/tif").data) as f, f.open() as d: assert list(d.shape) == j["shape"] and "模擬" in d.tags()["NOTE"]
    v = trimesh.load(io.BytesIO(c.get(f"/api/sim/models/{i}/model.obj").data), file_type="obj"); assert np.allclose(v.extents, (60, 12, 18), atol=.01)
    assert c.delete(f"/api/sim/models/{i}").status_code == 200 and c.get(f"/api/sim/models/{i}").status_code == 404


def test_bad_input_is_rejected(tmp_path):
    c = make(tmp_path); assert post(c).status_code == 400 and post(c, io.BytesIO(b"not an image")).status_code == 400 and post(c, photo((20, 20))).status_code == 400 and post(c, *[photo() for _ in range(9)]).status_code == 400
    i = post(c, photo()).json["id"]; wait(c, i); u = f"/api/sim/models/{i}"; E = np.eye(3).tolist()
    for t, d in (([[2, 0, 0], [0, 1, 0], [0, 0, 1]], [9, 9, 9]), ([[-1, 0, 0], [0, 1, 0], [0, 0, 1]], [9, 9, 9]), ("x", [9, 9, 9]), (E, [0, 9, 9]), (E, [9, 9]), (E, [9, 9, float("nan")]), (E, ["9", 9, 9])): assert c.post(u + "/pose", json=dict(turn=t, dims=d)).status_code == 400
    c.post(u + "/pose", json=dict(turn=E, dims=[20, 5, 6]))
    for q in (dict(incidence=5), dict(nope=1), dict(looks=1e9), dict(range_res="1"), dict(draft=6)): assert c.post(u + "/shots", json=q).status_code == 400, q
    assert c.get("/api/sim/models/..%2f..%2fx").status_code == 404 and c.get(u + "/shots/../../meta.json/image").status_code == 404
    assert c.post("/api/sim/models", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_failure_is_reported_and_queue_survives(tmp_path):
    c = make(tmp_path, "yes"); a = wait(c, post(c, photo()).json["id"]); assert a["state"] == "failed" and "記憶體" in a["text"]; assert wait(c, post(c, photo()).json["id"])["state"] == "failed"


def test_interrupted_build_is_marked(tmp_path):
    d = tmp_path / "models/abcdefabcdef"; d.mkdir(parents=True); (d / "meta.json").write_text(json.dumps(dict(id="abcdefabcdef", name="n", created=1, state="running", photos=1)), encoding="utf8"); assert make(tmp_path).get("/api/sim/models/abcdefabcdef").json["state"] == "failed"


def test_known_length_runs_all_the_way_to_an_image(tmp_path):
    c = make(tmp_path); i = post(c, photo(), length="100", width="25").json["id"]; wait(c, i)
    for _ in range(200):
        m = c.get(f"/api/sim/models/{i}").json
        if m["shots"]: break
        time.sleep(.05)
    assert m["dims"] == [100, 25, 30] and c.get(f"/api/sim/models/{i}/shots/{m['shots'][0]['id']}/image").status_code == 200
    assert post(c, photo(), length="abc").status_code == 400 and post(c, photo(), length="nan").status_code == 400 and post(c, photo(), width="5000").status_code == 400


def test_choose_another_photo(tmp_path):
    c = make(tmp_path); i = post(c, photo(), photo()).json["id"]; assert wait(c, i)["chosen"] == 1; u = f"/api/sim/models/{i}"; big = np.frombuffer(c.get(u + "/mesh.bin").data[8:104], "<f4").max()
    assert c.post(u + "/choose", json=dict(photo=0)).json["chosen"] == 0 and np.frombuffer(c.get(u + "/mesh.bin").data[8:104], "<f4").max() < big
    for k in (2, -1, "0", True, None): assert c.post(u + "/choose", json=dict(photo=k)).status_code == 400


def test_examples(tmp_path):
    d = tmp_path / "examples/ship"; d.mkdir(parents=True); (d / "1.png").write_bytes(photo().read()); (d / "example.json").write_text(json.dumps(dict(name="範例", known=[80, None, None])), encoding="utf8"); c = make(tmp_path)
    assert c.get("/api/sim/examples").json[0]["photos"] == 1 and c.get("/api/sim/examples/ship/1.png").status_code == 200; m = wait(c, c.post("/api/sim/examples/ship").json["id"]); assert m["name"] == "範例" and m["known"][0] == 80
    assert c.post("/api/sim/examples/none").status_code == 404 and c.get("/api/sim/examples/..%2f..%2fx/1.png").status_code == 404


def test_fleet(tmp_path):
    P = dict(file="a.jpg", bow="left", author="A", license="CC BY 4.0", license_url="u", page="p"); K = dict(name="甲級", role="r", dims=[80, 20, None], displacement="1", ships=[]); assert make(tmp_path).get("/api/sim/fleet").json["classes"] == []
    (tmp_path / "fleet.json").write_text(json.dumps(dict(classes=[dict(K, id="a", photos=[P]), dict(K, id="b", photos=[P, P]), dict(K, id="c", photos=[])])), encoding="utf8"); d = tmp_path / "examples/a"; d.mkdir(parents=True); (d / "1.png").write_bytes(photo().read()); c = make(tmp_path)
    assert [x["ready"] for x in c.get("/api/sim/fleet").json["classes"]] == [True, False, False]
    for x, code in (("b", 400), ("c", 400), ("zz", 404)): assert c.post(f"/api/sim/fleet/{x}").status_code == code
    i = c.post("/api/sim/fleet/a").json["id"]; m = wait(c, i); assert m["known"] == [80, 20, None] and m["credits"][0]["license"] == "CC BY 4.0" and (tmp_path / "models" / i / "bow.txt").read_text() == "--bow=left--wide=0.2500"
    assert c.get("/api/sim/fleet").json["classes"][0]["model"] == dict(id=i, state="ready"); s = m["shots"][0]["id"]; assert c.get(f"/api/sim/models/{i}/shots/{s}/json").json["photo_credits"][0]["author"] == "A"


def test_fleet_file_is_complete():
    F = json.loads(web.FLEET.read_text(encoding="utf8"))["classes"]; assert len({c["id"] for c in F}) == len(F); H = [s["hull"] for c in F for s in c["ships"]]; assert len(H) == len(set(H))
    import get_fleet
    from agree import BOWS
    for c in F:
        assert c["source"].startswith("https://") and 100 < c["dims"][0] < 400 and all(s["status"] and s["name"] for s in c["ships"]) and set(c.get("local_photos", [])) <= set(BOWS)
        for p in c["photos"]: assert p["bow"] in BOWS and p["author"] and p["page"].startswith("https://commons.wikimedia.org/") and get_fleet.FREE.match(p["license"]), p["file"]


def ready(c, **k): i = post(c, photo(), photo(), **k).json["id"]; return wait(c, i), f"/api/sim/models/{i}"


def test_same_size_rule_at_every_entry(tmp_path):
    """Codex 017：只填長 0.5 m 時，推估的 0.1 m 曾被存成尺寸、可匯出，送回 /pose 卻被拒絕。"""
    c = make(tmp_path); m, u = ready(c, length="0.5"); assert m["dims"] is None and m["shots"] == [] and "寬 0.1 m、高 0.15 m" in m["text"] and "請自行填入" in m["text"]
    E = np.eye(3).tolist(); assert [c.get(u + "/model.obj").status_code, c.post(u + "/shots", json={}).status_code, c.post(u + "/pose", json=dict(turn=E, dims=[.5, .1, .15])).status_code] == [400] * 3
    with pytest.raises(ValueError): web.simulate(*[np.zeros((3, 3))] * 2, [.5, .1, .15])
    d = [.5, .5, .6]; r = c.post(u + "/pose", json=dict(turn=E, dims=d)); assert r.status_code == 200 and r.json["dims"] == d and r.json["text"] == "完成"      # 補填後各入口都接受
    assert c.post(u + "/shots", json=dict(range_res=.1, azimuth_res=.1)).status_code == 200 and np.allclose(trimesh.load(io.BytesIO(c.get(u + "/model.obj").data), file_type="obj").extents, d, atol=1e-3)


def test_given_and_estimated_sizes_match_the_exported_box(tmp_path):
    """已知比例 1:0.2:0.3 的方盒：輸入長度，推估寬高，重新讀入 OBJ 量測。"""
    c = make(tmp_path); m, u = ready(c, length="100.25"); assert m["dims"] == [100.25, 20.1, 30.1] and m["given"] == [True, False, False] and m["text"] == "完成"      # 輸入值不四捨五入
    b = c.get(u + "/model.obj").data; assert np.allclose(trimesh.load(io.BytesIO(b), file_type="obj").extents, m["dims"], atol=1e-3) and b"length 100.25 given, width 20.1 estimated, height 30.1 estimated" in b
    assert json.loads(c.get(f"{u}/shots/{m['shots'][0]['id']}/json").data)["dims_given"] == [True, False, False]
    r = c.post(u + "/choose", json=dict(photo=0)).json; assert r["dims"] == [100.25, 20.1, 40.1]            # 換模型：推估的高依新模型重算
    r = c.post(u + "/pose", json=dict(turn=np.eye(3).tolist(), dims=[100.25, 25, 40.1], given=[True, True, False])).json; assert c.post(u + "/choose", json=dict(photo=1)).json["dims"] == [100.25, 25, 30.1] and r["given"] == [True, True, False]
    assert c.post(u + "/pose", json=dict(turn=np.eye(3).tolist(), dims=[9, 9, 9], given="x")).status_code == 400


def test_old_records_do_not_guess_where_sizes_came_from(tmp_path):
    """Codex 019：舊紀錄沒有 given。手填的尺寸不可標成推估；能證明的才標明。"""
    c = make(tmp_path); m, u = ready(c); p = tmp_path / "models" / m["id"] / "meta.json"; E = np.eye(3).tolist()
    for known, dims, want in (([None] * 3, [10, 6, 4], [None] * 3), ([100, 25, None], [100, 25, 30], [True, True, None]), ([100, 25, None], [100, 25, 33], [True, True, None]), ([100, None, None], [90, 18, 27], [None] * 3), ([100.25, None, None], [100.2, 20.1, 30.1], [True, None, None])):
        old = json.loads(p.read_text(encoding="utf8")); old.pop("given", None); old.update(known=known, dims=dims, chosen=1); p.write_text(json.dumps(old), encoding="utf8"); g = c.get(u).json
        assert g["given"] == want and g["dims"] == dims, (known, dims, g["given"])
    old.update(known=[None] * 3, dims=[10, 6, 4]); p.write_text(json.dumps(old), encoding="utf8"); b = c.get(u + "/model.obj").data; assert b"height 4 source not recorded" in b and np.allclose(trimesh.load(io.BytesIO(b), file_type="obj").extents, [10, 6, 4], atol=1e-3)
    assert c.post(u + "/choose", json=dict(photo=0)).json["dims"] == [10, 6, 4]                       # 來源不明的邊不重算
    r = c.post(u + "/pose", json=dict(turn=E, dims=[10, 6, 5], given=[None, None, True])).json; assert r["given"] == [None, None, True] and c.get(u).json["given"] == [None, None, True]


def test_switching_model_keeps_sizes_an_old_record_cannot_explain(tmp_path):
    """Codex 021：手填的高度碰巧等於推估值，換候選模型後仍須保留；新紀錄明確標為推估的邊才重算。"""
    c = make(tmp_path); m, u = ready(c, length="100"); assert m["given"] == [True, False, False] and c.post(u + "/choose", json=dict(photo=0)).json["dims"] == [100, 20, 40]
    p = tmp_path / "models" / m["id"] / "meta.json"; old = json.loads(p.read_text(encoding="utf8")); old.pop("given"); old.update(known=[100, None, None], dims=[100, 23, 30], chosen=1); p.write_text(json.dumps(old), encoding="utf8")
    r = c.post(u + "/choose", json=dict(photo=0)).json; assert r["dims"] == [100, 23, 30] and r["given"] == [True, None, None] and c.get(u).json["dims"] == [100, 23, 30]
    b = c.get(u + "/model.obj").data; assert b"height 30 source not recorded" in b and np.allclose(trimesh.load(io.BytesIO(b), file_type="obj").extents, [100, 23, 30], atol=1e-3)


def test_public_site_can_simulate_but_not_change_anything(tmp_path, monkeypatch):
    import threading
    import sar
    monkeypatch.setattr(sar, "MAX_PIXELS", sar.MAX_PIXELS); monkeypatch.setattr(sar, "MAX_RAYS", sar.MAX_RAYS)
    c = make(tmp_path); i = post(c, photo(), length="60", width="12", height="18").json["id"]; wait(c, i)
    a = Flask("p"); a.register_blueprint(web.blueprint(tmp_path / "models", samples=tmp_path / "examples", fleet=tmp_path / "fleet.json", public=True)); p = a.test_client(); before = p.get(f"/api/sim/models/{i}").json
    assert p.get("/api/sim/options").json["public"] and not c.get("/api/sim/options").json["public"]
    assert post(p, photo()).status_code == 403 and p.delete(f"/api/sim/models/{i}").status_code == 403
    for u in (f"models/{i}/pose", f"models/{i}/choose", f"models/{i}/retry", "examples/x", "fleet/x"): assert p.post("/api/sim/" + u, json={}).status_code == 403
    assert p.get(f"/api/sim/models/{i}").json == before
    files = lambda: {str(q): (q.stat().st_mtime_ns, q.read_bytes()) for q in (tmp_path / "models").rglob("*") if q.is_file()}; disk = files()
    r = p.post(f"/api/sim/models/{i}/shots", json=dict(incidence=40)); assert r.status_code == 200; s = r.json["id"]
    r = p.post(f"/api/sim/models/{i}/shots", json=dict(margin=2000, range_res=.5, azimuth_res=.5)); assert r.status_code == 400 and "影像過大" in r.json["error"]
    hold, inside = threading.Event(), threading.Event(); real = web.simulate      # 一人計算、三人排隊時，第五人得到 429
    monkeypatch.setattr(web, "simulate", lambda *k: (inside.set(), hold.wait(20), real(*k))[2]); got = []
    T = [threading.Thread(target=lambda: got.append(a.test_client().post(f"/api/sim/models/{i}/shots", json={}).status_code)) for _ in range(4)]
    for t in T: t.start()
    inside.wait(10); time.sleep(.5); busy = p.post(f"/api/sim/models/{i}/shots", json={}).status_code; hold.set()
    for t in T: t.join()
    assert busy == 429 and got == [200] * 4
    assert files() == disk      # 成功成像後，模型資料夾一個位元組都沒變
    m = p.get(f"/api/sim/models/{i}").json; assert len(m["shots"]) == 5 and m["shots"][-1]["id"] == s and c.get(f"/api/sim/models/{i}").json["shots"] == json.loads((tmp_path / "models" / i / "meta.json").read_text(encoding="utf8"))["shots"]
    for k, head in (("image", b"\x89PNG"), ("parts", b"\x89PNG"), ("tif", b"II*"), ("json", b"{")): assert p.get(f"/api/sim/models/{i}/shots/{s}/{k}?download").data.startswith(head)
    assert p.get(f"/api/sim/models/{i}/shots/{'0' * 12}/image").status_code == 404 and p.get(f"/api/sim/models/{'0' * 12}/shots/{s}/image").status_code == 404


def test_public_results_are_limited_by_bytes_and_count():
    q = web.Recent(100); add = lambda i, s, n: q.add(i, dict(id=s), {s + ".tif": bytes(n)})
    add("a", "1", 40); add("b", "2", 40); add("a", "3", 40); assert q.size == 80 and q.file("a", "1", "1.tif") is None and q.file("b", "2", "2.tif") and q.file("a", "2", "2.tif") is None
    with pytest.raises(ValueError): add("a", "4", 101)
    assert q.size == 80 and [x["id"] for x in q.of("a")] == ["3"]
    for k in range(web.MAX_SHOTS + 5): add("c", f"c{k}", 0)
    assert [x["id"] for x in q.of("c")][::web.MAX_SHOTS - 1] == [f"c{web.MAX_SHOTS + 4}", "c5"] and len(q.of("b")) == 1


def test_failed_write_leaves_no_files(tmp_path, monkeypatch):
    c = make(tmp_path); i = post(c, photo(), length="60", width="12", height="18").json["id"]; wait(c, i); d = tmp_path / "models" / i / "shots"; before = sorted(d.iterdir()); real = web.Path.write_bytes
    def full(q, b):
        if q.suffix == ".tif": real(q, b[:10]); raise OSError("disk full")
        return real(q, b)
    monkeypatch.setattr(web.Path, "write_bytes", full)
    assert c.post(f"/api/sim/models/{i}/shots", json={}).status_code == 500 and sorted(d.iterdir()) == before


def test_obj_carries_photo_credits_and_licence(tmp_path):
    c = make(tmp_path); i = post(c, photo(), length="60", width="12", height="18").json["id"]; wait(c, i); u = f"/api/sim/models/{i}/model.obj"; p = tmp_path / "models" / i / "meta.json"; m = json.loads(p.read_text(encoding="utf8"))
    assert b"No licence is recorded" in c.get(u).data
    x = dict(file="a.jpg", author="日本防衛省\nv 1 2 3", license="CC BY 4.0", license_url="https://x/by", page="https://p/1"); y = dict(file="b.jpg", author="EditQ", license="CC BY-SA 4.0", license_url="https://x/by-sa", page="https://p/2"); z = dict(file="c.jpg", author="N", license="Public domain", page="https://p/3")
    def body(*k): p.write_text(json.dumps({**m, "credits": list(k)}), encoding="utf8"); return c.get(u).data
    b = body(x, y, z); t = b.decode("utf8"); assert "Licence of this model: CC BY-SA 4.0 https://creativecommons.org/licenses/by-sa/4.0/" in t and "Changes:" in t and all(k in t for k in ("# Source photo 1: a.jpg | 日本防衛省 v 1 2 3 | CC BY 4.0 https://x/by | https://p/1\n", "EditQ", "https://p/3"))
    assert np.allclose(trimesh.load(io.BytesIO(b), file_type="obj").extents, (60, 12, 18), atol=.01)      # 作者欄的換行不會變成頂點
    assert b"model: CC BY 4.0 " in body(x, z) and b"public domain" in body(z) and b"subject to the licences" in body(x, dict(y, license="GFDL"))


def test_only_models_with_clear_licences_are_exported():
    from export_public import shareable
    good = dict(license="CC BY 4.0", author="a", page="p"); m = lambda *x: dict(photos=len(x), credits=list(x))
    assert shareable(m(good, good), {}) and not shareable(dict(photos=1), {}) and not shareable(m(good), dict(local_photos=["left"]))
    assert not shareable(m(good, dict(good, license="CC BY-NC 4.0")), {}) and not shareable(dict(m(good), photos=2), {})


def test_bow_direction_symmetry_and_retry(tmp_path):
    c = make(tmp_path); send = lambda **k: c.post("/api/sim/models", data=dict(k, name="船", photos=[(photo(), "a.png"), (photo(), "b.png")])); arg = lambda i: (tmp_path / "models" / i / "bow.txt").read_text()
    for k in (dict(bow=["left"]), dict(bow=["left", "up"]), dict(symmetric="1"), dict(symmetric="1", bow=["near", ""])): assert send(**k).status_code == 400, k
    i = send(bow=["", ""]).json["id"]; wait(c, i); assert "--bow" not in arg(i)
    i = send(bow=["", "right"], symmetric="1", length="60", width="12").json["id"]; m = wait(c, i); assert "--bow=,right" in arg(i) and "--symmetric=1" in arg(i) and "--seed" not in arg(i)
    j = c.post(f"/api/sim/models/{i}/retry").json["id"]; n = wait(c, j); assert n["state"] == "ready" and n["name"] == "船｜重試" and n["known"] == [60, 12, None] and n["photos"] == 2 and "--seed=142" in arg(j) and "--bow=,right" in arg(j) and "--symmetric=1" in arg(j)
    k = c.post(f"/api/sim/models/{j}/retry").json["id"]; assert wait(c, k)["name"] == "船｜重試" and "--seed=242" in arg(k) and c.get(f"/api/sim/models/{i}").json == m


def test_one_bad_photo_does_not_stop_the_build(tmp_path, monkeypatch, capsys):
    """第一張建不出表面時略過它，仍以其他照片的模型完成；全部失敗才報錯。"""
    import agree, build_model as B
    P = []
    for k in range(2): p = tmp_path / f"{k}.png"; Image.new("RGB", (100, 60), (200, 200, 200)).save(p); P.append(str(p))
    box = trimesh.creation.box((1, .2, .2)); bad = {0}
    def fake(photos, out, seed=42, prefer=None):
        for k in range(2): Image.new("RGB", (100, 60), (200, 200, 200)).save(out / f"photo_{k:02}.png")
        for k in range(2): yield k, (k,)
    def surface(k):
        if k in bad: raise ValueError("照片中沒有可用的立體形狀")
        return np.asarray(box.vertices), np.asarray(box.faces), np.full((8, 3), .5)
    seen = []; monkeypatch.setattr(B, "gaussians", fake); monkeypatch.setattr(B, "surface", surface); monkeypatch.setattr(agree, "score", lambda v, m: [.9] * len(m)); monkeypatch.setattr(agree, "proportions", lambda v, m, **k: (1., 1., [.9] * len(m))); monkeypatch.setattr(agree, "bow_forward", lambda v, m, b: seen.append(b) or True)
    monkeypatch.setattr(sys, "argv", ["x", str(tmp_path), "--bow=left,", *P]); B.main(); r = json.loads(capsys.readouterr().out.splitlines()[-1]); assert r["chosen"] == 1 and [x["photo"] for x in r["candidates"]] == [1] and len(r["candidates"][0]["match"]) == 2 and (tmp_path / "mesh_01.npz").exists() and seen == ["left"]
    bad.add(1)
    with pytest.raises(ValueError, match="立體形狀"): B.main()


def test_width_from_hull_type(tmp_path):
    c = make(tmp_path); send = lambda **k: post(c, photo(), **k); arg = lambda i: (tmp_path / "models" / i / "bow.txt").read_text(); h = c.get("/api/sim/options").json["hulls"]; assert set(h) == {"surface", "helo", "carrier", "merchant"} and all(x["low"] < x["ratio"] < x["high"] for x in h.values())
    for k in (dict(hull="x", length="200"), dict(hull="surface"), dict(hull="surface", length="60")): assert send(**k).status_code == 400, k
    i = send(hull="surface", length="200").json["id"]; m = wait(c, i); assert f"--wide={h['surface']['ratio']}" in arg(i) and m["hull"]["type"] == "surface" and m["given"] == [True, False, False]
    j = c.post(f"/api/sim/models/{i}/retry").json["id"]; assert wait(c, j)["hull"] == m["hull"] and "--wide=" in arg(j)
    i = send(hull="surface", length="200", width="30").json["id"]; m = wait(c, i); assert "--wide=0.1500" in arg(i) and "hull" not in m      # 已知寬度優先


def test_hull_ratios_do_not_come_from_the_fleet():
    """參考船不含艦艇庫的艦級，兩者的比較才算獨立檢驗。"""
    F = json.loads((web.H / "fleet.json").read_text(encoding="utf8"))["classes"]; own = {(round(c["dims"][0]), round(c["dims"][1])) for c in F}; ships = [s for t in web.BEAM["types"].values() for s in t["ships"]]
    assert len(ships) == 56 and all(s["rev"] for s in ships) and not own & {(round(s["length"]), round(s["beam"])) for s in ships} and not any("Type 0" in s["name"] for s in ships)
    kind = {"001": "carrier", "002": "carrier", "003": "carrier", "075": "helo", "076": "helo"}; e = [abs(web.HULLS[kind.get(c["id"], "surface")]["ratio"] * c["dims"][0] / c["dims"][1] - 1) for c in F]; assert np.median(e) < .06 and max(e) < .26
    text = lambda s: s["source_text"]["beam"]; assert all(text(s) and s["source_text"]["length"] and s["beam_basis"] for s in ships)      # 保留條目的原始單位與寬度定義


@pytest.mark.parametrize("text", [None, "{"])
def test_missing_reference_ships_only_disable_the_estimate(tmp_path, monkeypatch, capsys, text):
    p = tmp_path / "beam.json"
    if text: p.write_text(text)
    B = web.references(p); assert B["types"] == {} and "船型推估" in capsys.readouterr().err
    monkeypatch.setattr(web, "BEAM", B); monkeypatch.setattr(web, "HULLS", {}); c = make(tmp_path); assert c.get("/api/sim/options").json["hulls"] == {} and post(c, photo(), hull="surface", length="200").status_code == 400
    m = wait(c, post(c, photo(), length="200", width="30").json["id"]); assert m["state"] == "ready" and m["dims"][:2] == [200, 30]
