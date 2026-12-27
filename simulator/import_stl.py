"""把 3D 模型檔（STL、OBJ、PLY、GLB）整理成可模擬的網格。由 web.py 在背景執行：

    python -X utf8 import_stl.py <模型資料夾> [--length=304.5] [--up=y] [--keep-all=1]

讀取資料夾內的 source.<格式>，寫出 mesh_00.npz（長邊沿 x、z 向上、最長邊為 1），進度與結果以 JSON 逐行輸出，格式與 build_model.py 相同。
只有 GLB 規定單位為公尺，可不給長度；其他格式沒有記錄單位，必須給長度。
船頭朝 +x 或 −x 無法自動判斷，由使用者在畫面上對調。"""
import json, sys
from pathlib import Path

import cv2
import numpy as np
import trimesh
import warp as wp

MAX_FACES, MAX_PIECES = 1_000_000, 8_000_000      # 超過 MAX_FACES 時自動簡化
KINDS = "stl", "obj", "ply", "glb"
SIZE = .5, 1000.         # 與 sar.SIZE 相同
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


def coarsen(v, f, length, limit=None):
    """面數過多時，把同一小格內的頂點併成一點。格子由總長的 1/4000 起逐步放大，直到面數不超過上限。回傳 (頂點, 面, 格子大小或 0)。"""
    limit = limit or MAX_FACES; cell, V, F = length / 4000, v, f
    if len(f) <= limit: return v, f, 0.
    while True:
        _, at, n = np.unique(np.floor((v - v.min(0)) / cell).astype(np.int64) @ np.array([1 << 42, 1 << 21, 1]), return_inverse=True, return_counts=True); at = at.ravel()
        F = at[f]; F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])]; F = F[np.unique(np.sort(F, 1), axis=0, return_index=True)[1]] if len(F) else F
        if len(F) <= limit: return np.stack([np.bincount(at, v[:, k]) / n for k in range(3)], 1), F, cell
        cell *= 1.3


def paired(f):
    """是否每條邊都由偶數個面共用。這不等於封閉實體：原位重複、面向相反的薄片也會通過；T 接點（一側的邊多切一刀）則使完整的表面不通過。"""
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), 1).astype(np.int64); return not (np.unique(e @ np.array([1 << 32, 1]), return_counts=True)[1] % 2).any()


def thin(v, f, cell):
    """厚度或間隙小於 cell 的表面占總面積的比例：由每面中心沿法線兩側找一格內的另一面。這些表面簡化後可能併成單片。
    併攏後正反兩面的對角線若不同，每條邊仍然成對，所以只看 paired 會漏掉。
    頂點相同的重複面直接計入；其餘比 step 更薄的板，以及分割方式不同的重合面測不到，比例為 0 不代表薄件都能保留。"""
    wp.init(); v = v - v.mean(0); t = v[f]; n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]); A = np.linalg.norm(n, axis=1); k = np.flatnonzero(A > 1e-12); m = n[k] / A[k, None]; c = t[k].mean(1); _, at, twins = np.unique(np.sort(f[k], 1), axis=0, return_inverse=True, return_counts=True); near = twins[at.ravel()] > 1; step = max(2e-5, 6e-7 * float(np.ptp(v, axis=0).max()))      # step 略大於單精度誤差
    W = wp.Mesh(wp.array(v.astype("float32"), dtype=wp.vec3), wp.array(np.asarray(f, "int32").ravel(), dtype=wp.int32))
    for s in (-1, 1): hit = wp.zeros(len(k), dtype=int); wp.launch(cast, len(k), inputs=[W.id, wp.array((c + s * step * m).astype("float32"), dtype=wp.vec3), wp.array((s * m).astype("float32"), dtype=wp.vec3), float(cell) - step, hit]); near |= hit.numpy() == 1
    return float(A[k][near].sum() / A[k].sum())


def straighten(v):
    """長軸轉到沿 x。模型在檔案中斜放時，外框的長寬不是船的長寬；明顯斜放（最小外接矩形小於外框的 85%）才轉正。"""
    e = np.ptp(v, axis=0); (_, (a, b), t) = cv2.minAreaRect(cv2.convexHull(((v - v.mean(0))[:, :2] / e.max()).astype("float32")))
    if a * b < .85 * e[0] * e[1] / e.max() ** 2:
        t = np.radians(t if a >= b else t + 90); t = (t + np.pi / 2) % np.pi - np.pi / 2; c, s = np.cos(t), np.sin(t); return v @ np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    return np.stack([v[:, 1], -v[:, 0], v[:, 2]], 1) if e[1] > e[0] else v


def read(path):
    """只讀這一個檔案；材質與外部參照一律不載入。"""
    kind = Path(path).suffix[1:].lower(); name = kind.upper()
    try:
        with open(path, "rb") as h: m = trimesh.load(h, file_type=kind, force="mesh")
        v, f = np.asarray(m.vertices, float), np.asarray(m.faces).reshape(-1, 3)
    except Exception: raise ValueError(f"無法讀取這個 {name} 檔" + ("；若使用 Draco 壓縮，請改存未壓縮的 GLB" if kind == "glb" else "")) from None
    if not len(f) or not np.isfinite(v).all(): raise ValueError(f"{name} 檔沒有可用的三角形")
    u, at = np.unique(v, axis=0, return_inverse=True); return u, at.ravel()[f], name        # 位置相同的頂點合併，零件才能正確分辨


def clean(path, length=None, up="z", keep_all=False):
    """讀取並整理。長度為 None 時採用檔案記錄的公尺數（限 GLB）。
    回傳 (三角形（公尺，長邊沿 x、z 向上）, 原始面數, 移除的零件數, 簡化的格子大小（公尺，0 為未簡化）, 殼況)。
    殼況：paired 為 [簡化前, 簡化後] 是否每條邊都由偶數個面共用，兩者都在 flatten 與 exposed 之前取樣，不是輸出網格的檢驗；thin 為厚度或間隙小於格子的面積比例，未簡化時為 0。"""
    v, f, name = read(path); count = len(f)
    if not length and name != "GLB": raise ValueError(f"請填長度：{name} 檔沒有記錄單位")
    if up == "y": v = np.stack([v[:, 0], -v[:, 2], v[:, 1]], 1)
    gone = 0
    if not keep_all: on, gone = attached(v, f); f = f[on]
    used, f = np.unique(f, return_inverse=True); v, f = v[used], f.reshape(-1, 3); e = np.ptp(v, axis=0)
    if e.min() < 1e-4 * e.max() or not e.max() > 0: raise ValueError(f"{name} 檔是平面，不是立體模型")
    v = straighten(v); size = float(np.ptp(v[:, 0]))
    if not length and not SIZE[0] <= size <= SIZE[1]: raise ValueError(f"檔案記錄的長度為 {size:.3g} m，超出可用範圍（{SIZE[0]:g}–{SIZE[1]:g} m），請自行填入長度")
    length = length or size; v = (v - v.min(0)) * (length / size); V, F, cell = coarsen(v, f, length); before = paired(f); shell = dict(paired=[before, paired(F) if cell else before], thin=round(thin(v, f, cell), 4) if cell else 0.); v, f = V, F; return exposed(flatten(v, f), f), count, gone, cell, shell


def main(folder, length="", up="z", keep_all=""):
    say("整理 3D 模型", .1); d = Path(folder); src = next(p for p in d.glob("source.*") if p.suffix[1:] in KINDS); t, count, gone, cell, shell = clean(src, float(length) if length else None, up, bool(keep_all)); v = t.reshape(-1, 3); lo, hi = v.min(0), v.max(0); e = hi - lo      # 每個三角形各有自己的頂點，預覽才會呈現銳利的稜線
    np.savez_compressed(d / "mesh_00.npz", v=((v - [*(lo + hi)[:2] / 2, lo[2]]) / e.max()).astype("float32"), f=np.arange(len(v), dtype="int32").reshape(-1, 3), c=np.full((len(v), 3), 176, "uint8"))
    say("完成", 1, chosen=0, removed=gone, faces=count, cell=round(cell, 4), **shell, length=round(float(e[0]), 3), candidates=[dict(photo=0, match=[], triangles=len(t), extent=(e / e.max()).round(4).tolist())])


if __name__ == "__main__":
    try: main(sys.argv[1], **{k[2:].replace("-", "_"): x for k, x in (a.split("=", 1) for a in sys.argv[2:])})
    except ValueError as e: sys.exit(str(e))
