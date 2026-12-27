import io, json, time
import numpy as np, pytest, trimesh
from flask import Flask
import export_public, import_stl, web
from import_stl import clean

ENTRY = dict(id="T1", name="測試艦", dims=[100., 20., None], photos=[], ships=[], role="測試", displacement="1")


@pytest.fixture
def stl(tmp_path):
    """長 200 的方盒船：甲板下有一道內牆、甲板上有凸起的標線、船外有一件展示物。"""
    box = lambda size, at: trimesh.creation.box(size, trimesh.transformations.translation_matrix(at)); wall = trimesh.Trimesh([[-80, 0, 2], [80, 0, 2], [80, 0, 18], [-80, 0, 18]], [[0, 1, 2], [0, 2, 3]], process=False)
    p = tmp_path / "ship.stl"; trimesh.util.concatenate([box((200, 50, 20), (0, 0, 10)), wall, box((60, 2, .1), (0, 10, 20.05)), box((5, 5, 5), (0, 90, 10))]).export(p); return p


def test_clean(stl):
    t, n, gone, cell, _ = clean(stl, 100.); assert cell == 0; e = np.ptp(t.reshape(-1, 3), axis=0); assert gone == 1 and np.allclose(e, (100, 25, 10), atol=1e-3)
    k = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]); a = np.linalg.norm(k, axis=1) / 2; side = np.abs(k[:, 1]) > a
    assert not (np.abs(t[side][:, :, 1] - 12.5) < 1).all(1).any()                                              # 中線的內牆已移除
    assert np.isclose(a[(t[:, :, 2] > 9.99).all(1)].sum(), 100 * 25 + 2 * 30 * 1, rtol=1e-3)                     # 甲板完整；標線壓平後，頂面與底面都和甲板重疊
    kept, _, gone, *_ = clean(stl, 100., keep_all=True); assert gone == 0 and np.ptp(kept.reshape(-1, 3), axis=0)[1] > 50


@pytest.mark.parametrize("up", ["z", "y"])
def test_orientation(tmp_path, up):
    """長軸在 y、或以 Y 為上方時，都要轉成長軸沿 x、z 向上，且不得變成鏡像。"""
    v = np.array([[0, 0, 0], [0, 100, 0], [20, 0, 0], [0, 0, 10.]]); m = trimesh.Trimesh(v, [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]); s = np.sign(m.volume)
    if up == "y": m.apply_transform([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]])
    p = tmp_path / "a.stl"; m.export(p); t = clean(p, 100., up)[0]; assert np.allclose(np.ptp(t.reshape(-1, 3), axis=0), (100, 20, 10), atol=1e-3)
    top = t.reshape(-1, 3)[t.reshape(-1, 3)[:, 2] > 9.9]; assert np.ptp(top, axis=0).max() < 1e-3 and len(top)
    low = t.reshape(-1, 3); low = low[low[:, 2] < .01]; tip = low[low[:, 0].argmax()] if (low[:, 0] > 99).sum() < (low[:, 0] < 1).sum() else low[low[:, 0].argmin()]; root = top[0]; side = low[np.abs(low[:, 1] - root[1]).argmax()]
    assert np.sign(np.linalg.det([tip - root * [1, 1, 0], side - root * [1, 1, 0], [0, 0, 1]])) == np.sign(np.linalg.det([[0, 100, 0], [20, 0, 0], [0, 0, 10]]))


def test_bad_files(tmp_path):
    p = tmp_path / "x.stl"; p.write_text("solid x\nendsolid x")
    with pytest.raises(ValueError): clean(p, 100.)
    trimesh.Trimesh([[0, 0, 0], [9, 0, 0], [9, 5, 0]], [[0, 1, 2]]).export(p)
    with pytest.raises(ValueError, match="平面"): clean(p, 100.)


def client(tmp_path, **k):
    (tmp_path / "fleet.json").write_text(json.dumps(dict(classes=[ENTRY])), encoding="utf8"); a = Flask("t"); a.register_blueprint(web.blueprint(tmp_path / "models", samples=tmp_path / "none", fleet=tmp_path / "fleet.json", **k)); return a.test_client()


def test_import_from_the_page(stl, tmp_path):
    c = client(tmp_path); send = lambda data=None, name="C:\\x\\ship.stl", **k: c.post("/api/sim/import", data=dict(k, model=(io.BytesIO(stl.read_bytes() if data is None else data), name)))
    r = send(length="100", width="20", **{"class": "T1"}); assert r.status_code == 202, r.json; i = r.json["id"]; u = f"/api/sim/models/{i}"
    for _ in range(900):
        m = c.get(u).json
        if m["state"] in ("ready", "failed"): break
        time.sleep(.1)
    assert m["state"] == "ready" and m["text"] == "完成" and m["dims"] == [100., 20., 10.] and m["given"] == [True, True, False] and len(m["shots"]) == 1, m
    assert m["name"] == "測試艦｜STL" and m["source"] == dict(kind="stl", file="ship.stl", up="z", keep_all=False, origin="", removed=1, faces=38, cell=0, paired=[False, False], thin=0) and not (tmp_path / "models" / i / "source.stl").exists()
    f = c.get("/api/sim/fleet").json["classes"][0]["model"]; assert f["id"] == i and f["source"]["kind"] == "stl"
    assert "STL" in m["note"] and c.get(u + "/outline").status_code == 200 and b"imported from STL" in c.get(u + "/model.obj").data
    j = json.loads(c.get(f"{u}/shots/{m['shots'][0]['id']}/json").data); assert "STL" in j["note"] and "照片" not in j["note"]
    assert not export_public.shareable(m, ENTRY) and not export_public.shareable({**m, "photos": 1, "credits": [dict(license="CC BY 4.0", author="x", page="y")]}, ENTRY)      # 不得公開
    for k in (dict(), dict(length="abc"), dict(length="5000"), dict(length="9", up="x"), dict(length="9", data=b"not an stl"), dict(length="9", data=b"\0" * 200)): assert send(**k).status_code == 400, k
    assert send(length="9", **{"class": "zz"}).status_code == 404 and c.post("/api/sim/import", data=dict(length="9")).status_code == 400 and len(c.get("/api/sim/models").json) == 1
    i = send(b"solid x\nendsolid x", length="9").json["id"]
    for _ in range(600):
        m = c.get(f"/api/sim/models/{i}").json
        if m["state"] == "failed": break
        time.sleep(.1)
    assert m["state"] == "failed" and "STL" in m["text"] and "Traceback" not in m["text"], m


def test_public_site_refuses_imports(stl, tmp_path): assert client(tmp_path, public=True).post("/api/sim/import", data=dict(length="9", model=(io.BytesIO(stl.read_bytes()), "a.stl"))).status_code == 403


def hull():
    """不對稱的船：長 100（沿 x）、寬 20，船樓偏後，方便檢查方向與鏡像。"""
    box = lambda size, at: trimesh.creation.box(size, trimesh.transformations.translation_matrix(at)); return trimesh.util.concatenate([box((100, 20, 8), (0, 0, 4)), box((10, 6, 12), (-30, 5, 14))])


@pytest.mark.parametrize("kind", ["obj", "ply", "glb"])
def test_other_formats_give_the_same_shape(tmp_path, kind):
    m = hull(); m.export(tmp_path / "a.stl"); want = clean(tmp_path / "a.stl", 100.)[0]
    if kind == "glb": m.apply_transform([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]])      # glTF：Y 軸向上
    p = tmp_path / f"a.{kind}"; m.export(p); t = clean(p, 100. if kind != "glb" else None, "y" if kind == "glb" else "z")[0]      # GLB 不給長度，採檔案的公尺數
    a, b = (x.reshape(-1, 3) for x in (t, want)); assert np.allclose(a.min(0), b.min(0), atol=1e-3) and np.allclose(a.max(0), b.max(0), atol=1e-3)
    top = lambda x: x[x[:, 2] > 19.9].mean(0); assert np.allclose(top(a), top(b), atol=.01)
    if kind != "glb":
        with pytest.raises(ValueError, match="長度"): clean(p)


def test_glb_scene_transforms_and_bad_units(tmp_path):
    s = trimesh.Scene(); box = trimesh.creation.box((1, 1, 1)); s.add_geometry(box, transform=np.diag([80., 10, 12, 1])); s.add_geometry(box, transform=trimesh.transformations.translation_matrix((0, 5.5, 0))); p = tmp_path / "s.glb"; s.export(p)
    e = np.ptp(clean(p, None, "y")[0].reshape(-1, 3), axis=0); assert np.allclose(e, (80, 12, 11), atol=1e-3)
    trimesh.creation.box((5000, 100, 100)).export(p)
    with pytest.raises(ValueError, match="5e\\+03 m"): clean(p, None, "y")


@pytest.mark.parametrize("angle", [30, 90, 200, -45, 3])
def test_diagonal_model_is_straightened_without_mirroring(tmp_path, angle):
    m = hull(); m.apply_transform(trimesh.transformations.rotation_matrix(np.radians(angle), (0, 0, 1))); p = tmp_path / "a.stl"; m.export(p); v = clean(p, 100.)[0].reshape(-1, 3); assert np.allclose(np.ptp(v, axis=0), (100, 20, 20), atol=.02)
    c = v[v[:, 2] > 19.9].mean(0) - [50, 10, 0]; assert np.isclose(abs(c[0]), 30, atol=.05) and c[0] * c[1] < 0      # 轉 180 度可以，鏡像不行


def test_too_many_triangles_are_simplified(tmp_path, monkeypatch):
    m = hull().subdivide().subdivide().subdivide().subdivide().subdivide(); p = tmp_path / "a.stl"; m.export(p); monkeypatch.setattr(import_stl, "MAX_FACES", 3000); V, F, _ = import_stl.read(p); v, f, cell = import_stl.coarsen(V, F, 100.); assert len(F) > 9000 and 100 < len(f) <= 3000 and 0 < cell < 5
    t, n, _, used, shell = clean(p, 100.); assert shell == dict(paired=[True, True], thin=0) and n == len(F) and used == cell and np.allclose(np.ptp(t.reshape(-1, 3), axis=0), (100, 20, 20), atol=2 * cell)


def test_import_glb_without_length_and_record_origin(tmp_path):
    c = client(tmp_path); m = hull(); m.apply_transform([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]]); b = m.export(file_type="glb"); send = lambda n, d=b, **k: c.post("/api/sim/import", data=dict(k, model=(io.BytesIO(d), n)))
    assert [send("a.gltf").status_code, send("a.obj", length="9").status_code, send("a.ply", length="9").status_code, send("a.stp", length="9").status_code, send("a.obj", b"v 0 0 0\n" * 9).status_code] == [400] * 5
    r = send("船.glb", origin="作者甲\nCC BY 4.0"); assert r.status_code == 202, r.json; u = f"/api/sim/models/{r.json['id']}"
    for _ in range(900):
        m = c.get(u).json
        if m["state"] in ("ready", "failed"): break
        time.sleep(.1)
    assert m["state"] == "ready" and m["dims"] == [100., 20., 20.] and m["given"] == [False] * 3 and len(m["shots"]) == 1 and m["source"]["up"] == "y" and "GLB" in m["note"], m
    t = c.get(u + "/model.obj").data.decode("utf8"); assert "imported from GLB" in t and "作者甲 CC BY 4.0. Check" in t and not list((tmp_path / "models" / m["id"]).glob("source.*")) and c.post(u + "/retry").status_code == 400

def test_thin_plate_that_loses_its_thickness_is_reported(tmp_path, monkeypatch):
    m = trimesh.util.concatenate([hull(), trimesh.creation.box((40, .001, 10), trimesh.transformations.translation_matrix((0, 0, 13)))])
    for _ in range(5): m = m.subdivide()      # 每面一分為四，相鄰的面仍共用整條邊
    p = tmp_path / "a.stl"; m.export(p)
    *_, cell, shell = clean(p, 100.); assert cell == 0 and shell == dict(paired=[True, True], thin=0)
    monkeypatch.setattr(import_stl, "MAX_FACES", 6000); *_, cell, shell = clean(p, 100.); plate = 2 * 40 * 10; assert cell > .001 and shell["paired"][0] and np.isclose(shell["thin"], plate / m.area, rtol=.02)
    m.update_faces(np.arange(len(m.faces)) > 0); m.export(p); assert clean(p, 100.)[4]["paired"][0] is False


@pytest.mark.parametrize("gap,share", [(0, 1), (.03, 1), (.115, 1), (.135, 0), (.155, 0)])
def test_thin_limit_is_one_cell(gap, share):
    """兩片平行方板，跨度 0.5 m、網格 0.125 mm，間距以毫米計。"""
    v = np.array([(x, y, z) for z in (0, gap / 1000) for x, y in ((0, 0), (.5, 0), (.5, .5), (0, .5))], float); f = np.array([(0, 1, 2), (0, 2, 3)]); f = np.concatenate([f, f[:, ::-1] + (4 if gap else 0)]); assert np.isclose(import_stl.thin(v, f, .000125), share)


def test_paired_edges_do_not_mean_a_closed_solid():
    f = np.array([(0, 1, 2), (0, 2, 3)]); assert not import_stl.paired(f) and import_stl.paired(np.concatenate([f, f[:, ::-1]]))      # 零厚度的雙面片會通過
    b = np.asarray(trimesh.creation.box((1, 1, 1)).faces); x, y, z = b[0]; assert import_stl.paired(b) and not import_stl.paired(np.concatenate([b[1:], [(x, 8, z), (8, y, z)]]))      # T 接點不會通過
