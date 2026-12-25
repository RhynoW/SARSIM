"""把現成的 STL 模型加入本機艦艇庫：

    python -X utf8 simulator/import_stl.py <模型.stl> --class 001 [--max-y 60] [--paint 20 20.1]

STL 須船頭朝 +x、左舷朝 +y、z 向上。長、寬採用 fleet.json 的實艦尺寸，高度依 STL 的長高比例換算。
--max-y  移除整個位於 y 大於此值的零件（船外的展示物），單位同 STL
--paint  兩個高度之間的頂點壓到較低者：模型把甲板標線做成凸起，實際是油漆

同一艦級以最新的模型為準；刪除匯入的模型就會恢復成照片建立的模型。匯入的模型只供本機使用，export_public.py 不會匯出。"""
import argparse, json, sys, time, uuid
from pathlib import Path

import numpy as np
import trimesh
import warp as wp

H = Path(__file__).resolve().parent


@wp.kernel
def cast(mesh: wp.uint64, o: wp.array(dtype=wp.vec3), d: wp.array(dtype=wp.vec3), far: float, hit: wp.array(dtype=int)):
    i = wp.tid(); q = wp.mesh_query_ray(mesh, o[i], d[i], far)
    if q.result: hit[i] = 1


def exposed(v, f, rays=256, size=3.):
    """只留下從水平面以上的外部看得到的面（公尺座標）。
    CAD 模型內部的牆面不會被雷達照到，卻會讓上方的甲板被 sar.detail 誤判為複雜結構而變亮。
    大三角形先切成小面判斷；整面都外露的保留原本的三角形，只有部分外露的才保留小面。"""
    wp.init(); V, S, own = trimesh.remesh.subdivide_to_size(v, f, size, max_iter=20, return_index=True); t = V[S]; n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]); A = np.linalg.norm(n, axis=1); solid = A > 1e-9
    rng = np.random.default_rng(0); W = wp.Mesh(wp.array(v.astype("float32"), dtype=wp.vec3), wp.array(np.asarray(f, "int32").ravel(), dtype=wp.int32)); far = 2 * float(np.linalg.norm(np.ptp(v, axis=0))); seen = np.zeros(len(S), bool)
    for _ in range(rays):
        k = np.flatnonzero(solid & ~seen); m = n[k] / A[k, None]; d = rng.normal(size=(len(k), 3)); d[:, 2] = np.abs(d[:, 2]); d /= np.linalg.norm(d, axis=1)[:, None]; b = rng.dirichlet([1, 1, 1], len(k))
        o = np.einsum("ij,ijk->ik", b, t[k]) + m * np.sign((m * d).sum(1))[:, None] * 5e-3; hit = wp.zeros(len(k), dtype=int)
        wp.launch(cast, len(k), inputs=[W.id, wp.array(o.astype("float32"), dtype=wp.vec3), wp.array(d.astype("float32"), dtype=wp.vec3), far, hit]); seen[k] = hit.numpy() == 0
    total, good = (np.bincount(own[solid & w], minlength=len(f)) for w in (np.ones(len(S), bool), seen)); whole = (good == total) & (total > 0); return np.concatenate([v[f[whole]], t[seen & ~whole[own]]])       # 三角形 (n, 3, 3)


def clean(path, length, max_y=None, paint=None):
    """讀取並整理 STL。回傳 (三角形（公尺）, 原始面數, 移除的零件數)。"""
    m = trimesh.load(path, file_type="stl"); n = len(m.faces); parts = m.split(only_watertight=False); keep = [p for p in parts if max_y is None or p.bounds[0][1] <= max_y]
    if not keep: raise ValueError("--max-y 移除了所有零件")
    s = trimesh.util.concatenate(keep); v = s.vertices.copy()
    if paint: w = (v[:, 2] > paint[0]) & (v[:, 2] < paint[1] + 1e-3); v[w, 2] = paint[0]
    return exposed(v * (length / np.ptp(v[:, 0])), np.asarray(s.faces)), n, len(parts) - len(keep)


def record(t, entry, source, folder):
    """寫成 web.Store 認得的模型資料夾。每個三角形各有自己的頂點，預覽才會呈現銳利的稜線。"""
    v = t.reshape(-1, 3); lo, hi = v.min(0), v.max(0); e = hi - lo; L, W, _ = entry["dims"]; dims = [L, W, round(float(L * e[2] / e[0]), 1)]; i = uuid.uuid4().hex[:12]; d = Path(folder) / i; d.mkdir(parents=True)
    np.savez_compressed(d / "mesh_00.npz", v=((v - [*(lo + hi)[:2] / 2, lo[2]]) / e.max()).astype("float32"), f=np.arange(len(v), dtype="int32").reshape(-1, 3), c=np.full((len(v), 3), 176, "uint8"))
    meta = dict(id=i, name=entry["name"] + "｜STL", created=time.time(), photos=0, state="ready", text="完成", done=1, turn=np.eye(3, dtype=int).tolist(), dims=dims, known=[L, W, None], given=[True, True, False], fleet=entry["id"], credits=[],
                source=dict(kind="stl", file=Path(source).name, stretch=round(float(W / L * e[0] / e[1]), 3)), candidates=[dict(photo=0, match=[], triangles=len(t), extent=(e / e.max()).round(4).tolist())], chosen=0, shots=[])
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf8"); return meta


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("stl"); a.add_argument("--class", dest="ident", required=True); a.add_argument("--max-y", type=float); a.add_argument("--paint", type=float, nargs=2); a = a.parse_args()
    entry = next((c for c in json.loads((H / "fleet.json").read_text(encoding="utf8"))["classes"] if c["id"] == a.ident), None) or sys.exit("fleet.json 沒有這個艦級")
    t, n, gone = clean(a.stl, entry["dims"][0], a.max_y, a.paint); m = record(t, entry, a.stl, H / "models"); print(f"{m['id']} {m['name']} 尺寸 {m['dims']}；{n} 面 → {len(t)} 面，移除 {gone} 個零件，寬度縮放 {m['source']['stretch']} 倍")
