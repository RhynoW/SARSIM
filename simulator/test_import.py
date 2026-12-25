import io, json, time
import numpy as np, pytest, trimesh
from flask import Flask
import export_public, web
from import_stl import clean

ENTRY = dict(id="T1", name="測試艦", dims=[100., 20., None], photos=[], ships=[], role="測試", displacement="1")


@pytest.fixture
def stl(tmp_path):
    """長 200 的方盒船：甲板下有一道內牆、甲板上有凸起的標線、船外有一件展示物。"""
    box = lambda size, at: trimesh.creation.box(size, trimesh.transformations.translation_matrix(at)); wall = trimesh.Trimesh([[-80, 0, 2], [80, 0, 2], [80, 0, 18], [-80, 0, 18]], [[0, 1, 2], [0, 2, 3]], process=False)
    p = tmp_path / "ship.stl"; trimesh.util.concatenate([box((200, 50, 20), (0, 0, 10)), wall, box((60, 2, .1), (0, 10, 20.05)), box((5, 5, 5), (0, 90, 10))]).export(p); return p


def test_clean(stl):
    t, n, gone = clean(stl, 100.); e = np.ptp(t.reshape(-1, 3), axis=0); assert gone == 1 and np.allclose(e, (100, 25, 10), atol=1e-3)
    k = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]); a = np.linalg.norm(k, axis=1) / 2; side = np.abs(k[:, 1]) > a
    assert not (np.abs(t[side][:, :, 1] - 12.5) < 1).all(1).any()                                              # 中線的內牆已移除
    assert np.isclose(a[(t[:, :, 2] > 9.99).all(1)].sum(), 100 * 25 + 2 * 30 * 1, rtol=1e-3)                     # 甲板完整；標線壓平後，頂面與底面都和甲板重疊
    kept, _, gone = clean(stl, 100., keep_all=True); assert gone == 0 and np.ptp(kept.reshape(-1, 3), axis=0)[1] > 50


@pytest.mark.parametrize("up", ["z", "y"])
def test_orientation(tmp_path, up):
    """長軸在 y、或以 Y 為上方時，都要轉成長軸沿 x、z 向上，且不得變成鏡像。"""
    v = np.array([[0, 0, 0], [0, 100, 0], [20, 0, 0], [0, 0, 10.]]); m = trimesh.Trimesh(v, [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]); s = np.sign(m.volume)
    if up == "y": m.apply_transform([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]])
    p = tmp_path / "a.stl"; m.export(p); t, _, _ = clean(p, 100., up); assert np.allclose(np.ptp(t.reshape(-1, 3), axis=0), (100, 20, 10), atol=1e-3)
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
    c = client(tmp_path); send = lambda data=None, name="C:\\x\\ship.stl", **k: c.post("/api/sim/import", data=dict(k, stl=(io.BytesIO(stl.read_bytes() if data is None else data), name)))
    r = send(length="100", width="20", **{"class": "T1"}); assert r.status_code == 202, r.json; i = r.json["id"]; u = f"/api/sim/models/{i}"
    for _ in range(900):
        m = c.get(u).json
        if m["state"] in ("ready", "failed"): break
        time.sleep(.1)
    assert m["state"] == "ready" and m["text"] == "完成" and m["dims"] == [100., 20., 10.] and m["given"] == [True, True, False] and len(m["shots"]) == 1, m
    assert m["name"] == "測試艦｜STL" and m["source"] == dict(kind="stl", file="ship.stl", up="z", keep_all=False, removed=1) and not (tmp_path / "models" / i / "source.stl").exists()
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


def test_public_site_refuses_imports(stl, tmp_path): assert client(tmp_path, public=True).post("/api/sim/import", data=dict(length="9", stl=(io.BytesIO(stl.read_bytes()), "a.stl"))).status_code == 403
