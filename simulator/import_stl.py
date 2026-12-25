"""把 STL 模型整理成可模擬的網格。由 web.py 在背景執行：

    python -X utf8 import_stl.py <模型資料夾> --length=304.5 [--up=y] [--keep-all=1]

讀取資料夾內的 source.stl，寫出 mesh_00.npz（長邊沿 x、z 向上、最長邊為 1），進度與結果以 JSON 逐行輸出，格式與 build_model.py 相同。
船頭朝 +x 或 −x 無法自動判斷，由使用者在畫面上對調。"""
import json, sys
from pathlib import Path

import numpy as np
import trimesh
import warp as wp

MAX_FACES, MAX_PIECES = 1_000_000, 8_000_000
GAP = .01                # 與主體相距超過總長的這個比例，視為分離的展示物
RAISED = .15             # 比大片平面高出不到這個厚度（公尺）的表面視為標線或貼片，壓平


def say(text, done, **k): print(json.dumps(dict(text=text, done=done, **k), ensure_ascii=False), flush=True)


@wp.kernel
def cast(mesh: wp.uint64, o: wp.array(dtype=wp.vec3), d: wp.array(dtype=wp.vec3), far: float, hit: wp.array(dtype=int)):
    i = wp.tid(); q = wp.mesh_query_ray(mesh, o[i], d[i], far)
    if q.result: hit[i] = 1


def exposed(v, f, rays=256):
    """只留下從水平面以上的外部看得到的面（公尺座標）。
    CAD 模型內部的牆面不會被雷達照到，卻會讓上方的甲板被 sar.detail 誤判為複雜結構而變亮。
    大三角形先切成小面判斷；整面都外露的保留原本的三角形，只有部分外露的才保留小面。"""
    size, e = 3., np.linalg.norm(v[f] - v[np.roll(f, -1, 1)], axis=2).max(1)
    while (4. ** np.ceil(np.log2(np.maximum(e / size, 1)))).sum() > MAX_PIECES: size *= 1.5      # 細長的三角形切開後數量會暴增
    wp.init(); V, S, own = trimesh.remesh.subdivide_to_size(v, f, size, max_iter=20, return_index=True); t = V[S]; n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]); A = np.linalg.norm(n, axis=1); solid = A > 1e-9
    rng = np.random.default_rng(0); W = wp.Mesh(wp.array(v.astype("float32"), dtype=wp.vec3), wp.array(np.asarray(f, "int32").ravel(), dtype=wp.int32)); far = 2 * float(np.linalg.norm(np.ptp(v, axis=0))); seen = np.zeros(len(S), bool)
    for _ in range(rays):
        k = np.flatnonzero(solid & ~seen); m = n[k] / A[k, None]; d = rng.normal(size=(len(k), 3)); d[:, 2] = np.abs(d[:, 2]); d /= np.linalg.norm(d, axis=1)[:, None]; b = rng.dirichlet([1, 1, 1], len(k))
        o = np.einsum("ij,ijk->ik", b, t[k]) + m * np.sign((m * d).sum(1))[:, None] * 5e-3; hit = wp.zeros(len(k), dtype=int)
        wp.launch(cast, len(k), inputs=[W.id, wp.array(o.astype("float32"), dtype=wp.vec3), wp.array(d.astype("float32"), dtype=wp.vec3), far, hit]); seen[k] = hit.numpy() == 0
    total, good = (np.bincount(own[solid & w], minlength=len(f)) for w in (np.ones(len(S), bool), seen)); whole = (good == total) & (total > 0); return np.concatenate([v[f[whole]], t[seen & ~whole[own]]])       # 三角形 (n, 3, 3)


def attached(v, f):
    """從最大的零件開始，把外框相距不到 GAP 的零件逐步併入。回傳 (每面是否保留, 移除的零件數)。"""
    adj = trimesh.graph.face_adjacency(f); own = trimesh.graph.connected_component_labels(adj, node_count=len(f)); n = own.max() + 1; lo, hi = np.full((n, 3), np.inf), np.full((n, 3), -np.inf)
    for c in range(3): np.minimum.at(lo, own, v[f[:, c]]); np.maximum.at(hi, own, v[f[:, c]])
    near = GAP * float(np.ptp(v, axis=0).max()); on = np.zeros(n, bool); todo = [int(np.linalg.norm(hi - lo, axis=1).argmax())]; on[todo[0]] = True
    while todo:
        i = todo.pop(); left = np.flatnonzero(~on); new = left[((lo[left] <= hi[i] + near) & (hi[left] >= lo[i] - near)).all(1)]; on[new] = True; todo += new.tolist()
    return on[own], int((~on).sum())


def flatten(v, f):
    """大片水平面上方不到 RAISED 的頂點壓到該平面：模型常把甲板標線做成凸起，實際是油漆。"""
    t = v[f]; n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]); A = np.linalg.norm(n, axis=1) / 2; up = np.abs(n[:, 2]) > 1.998 * A; up &= A > 0; z = np.round(t[up, :, 2].mean(1), 2); level, at = np.unique(z, return_inverse=True)
    v = v.copy(); area = np.bincount(at, A[up], len(level)); e = np.ptp(v, axis=0); taken = np.zeros(len(level), bool)
    for i in np.argsort(-area):
        if area[i] < .02 * e[0] * e[1]: break
        if taken[i]: continue
        w = (v[:, 2] > level[i] + .006) & (v[:, 2] <= level[i] + RAISED); v[w, 2] = level[i]; taken |= (level > level[i]) & (level <= level[i] + RAISED)
    return v


def clean(path, length, up="z", keep_all=False):
    """讀取並整理。回傳 (三角形（公尺，長邊沿 x、z 向上）, 原始面數, 移除的零件數)。"""
    try: m = trimesh.load(path, file_type="stl", force="mesh")
    except Exception: raise ValueError("無法讀取這個 STL 檔") from None
    v, f = np.asarray(m.vertices, float), np.asarray(m.faces); count = len(f)
    if not count or not np.isfinite(v).all(): raise ValueError("STL 沒有可用的三角形")
    if count > MAX_FACES: raise ValueError(f"STL 有 {count:,} 個三角形，上限 {MAX_FACES:,}，請先減面")
    if up == "y": v = np.stack([v[:, 0], -v[:, 2], v[:, 1]], 1)
    gone = 0
    if not keep_all: on, gone = attached(v, f); f = f[on]
    used, f = np.unique(f, return_inverse=True); v, f = v[used], f.reshape(-1, 3); e = np.ptp(v, axis=0)
    if e.min() < 1e-4 * e.max() or not e.max() > 0: raise ValueError("STL 是平面，不是立體模型")
    if e[1] > e[0]: v = np.stack([v[:, 1], -v[:, 0], v[:, 2]], 1)
    v = (v - v.min(0)) * (length / np.ptp(v[:, 0])); return exposed(flatten(v, f), f), count, gone


def main(folder, length, up="z", keep_all=""):
    say("整理 STL 模型", .1); d = Path(folder); t, count, gone = clean(d / "source.stl", float(length), up, bool(keep_all)); v = t.reshape(-1, 3); lo, hi = v.min(0), v.max(0); e = hi - lo      # 每個三角形各有自己的頂點，預覽才會呈現銳利的稜線
    np.savez_compressed(d / "mesh_00.npz", v=((v - [*(lo + hi)[:2] / 2, lo[2]]) / e.max()).astype("float32"), f=np.arange(len(v), dtype="int32").reshape(-1, 3), c=np.full((len(v), 3), 176, "uint8"))
    say("完成", 1, chosen=0, removed=gone, candidates=[dict(photo=0, match=[], triangles=len(t), extent=(e / e.max()).round(4).tolist())])


if __name__ == "__main__":
    try: main(sys.argv[1], **{k[2:].replace("-", "_"): x for k, x in (a.split("=", 1) for a in sys.argv[2:])})
    except ValueError as e: sys.exit(str(e))
