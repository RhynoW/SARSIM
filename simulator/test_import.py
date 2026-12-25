import json
import numpy as np, pytest, trimesh
from flask import Flask
import export_public, web
from import_stl import clean, record

ENTRY = dict(id="T1", name="測試艦", dims=[100., 20., None], photos=[], ships=[], role="測試", displacement="1")


@pytest.fixture
def stl(tmp_path):
    """長 200 的方盒船：甲板下有一道內牆、甲板上有凸起的標線、船外有一件展示物。"""
    box = lambda size, at: trimesh.creation.box(size, trimesh.transformations.translation_matrix(at)); wall = trimesh.Trimesh([[-80, 0, 2], [80, 0, 2], [80, 0, 18], [-80, 0, 18]], [[0, 1, 2], [0, 2, 3]], process=False)
    p = tmp_path / "ship.stl"; trimesh.util.concatenate([box((200, 50, 20), (0, 0, 10)), wall, box((60, 2, .1), (0, 10, 20.05)), box((5, 5, 5), (0, 90, 10))]).export(p); return p


def test_clean(stl):
    t, n, gone = clean(stl, 100., max_y=60, paint=(20, 20.1)); e = np.ptp(t.reshape(-1, 3), axis=0); assert gone == 1 and np.allclose(e, (100, 25, 10), atol=1e-3)
    k = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]); a = np.linalg.norm(k, axis=1) / 2; side = np.abs(k[:, 1]) > a
    assert not (np.abs(t[side][:, :, 1]) < 1).all(1).any()                                                    # 內牆已移除
    assert np.isclose(a[(t[:, :, 2] > 9.99).all(1)].sum(), 100 * 25 + 2 * 30 * 1, rtol=1e-3)                          # 甲板完整，標線壓平後，頂面與底面都和甲板重疊
    with pytest.raises(ValueError): clean(stl, 100., max_y=-999)


def test_library_uses_the_import(stl, tmp_path):
    t, _, _ = clean(stl, 100., 60, (20, 20.1)); m = record(t, ENTRY, stl, tmp_path / "models"); (tmp_path / "fleet.json").write_text(json.dumps(dict(classes=[ENTRY])), encoding="utf8")
    a = Flask("t"); a.register_blueprint(web.blueprint(tmp_path / "models", samples=tmp_path / "none", fleet=tmp_path / "fleet.json")); c = a.test_client(); u = f"/api/sim/models/{m['id']}"
    f = c.get("/api/sim/fleet").json["classes"][0]["model"]; assert f["id"] == m["id"] and f["source"]["kind"] == "stl" and m["dims"] == [100., 20., 10.] and m["source"]["stretch"] == .8
    assert c.get(u).json["given"] == [True, True, False] and "STL" in c.get(u).json["note"] and c.get(u + "/outline").status_code == 200 and b"imported from STL" in c.get(u + "/model.obj").data
    s = c.post(u + "/shots", json={}).json["id"]; j = json.loads(c.get(f"{u}/shots/{s}/json").data); assert "STL" in j["note"] and "照片" not in j["note"]
    assert not export_public.shareable(m, ENTRY) and not export_public.shareable({**m, "photos": 1, "credits": [dict(license="CC BY 4.0", author="x", page="y")]}, ENTRY)      # 不得公開
