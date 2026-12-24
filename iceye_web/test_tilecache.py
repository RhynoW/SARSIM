import base64
import os
import threading
import time

import cv2
import numpy as np
from app import create_app
from imagery import VERSION, Viewer
from test_imagery import centre_tile, pixels, scene  # noqa: F401
from tilecache import TileCache

V = "0123456789"


def test_disk_tiles_survive_restart_and_match(tmp_path, scene):  # noqa: F811
    def viewer():
        return Viewer(str(tmp_path), disk=TileCache(str(tmp_path / "tiles"), VERSION))
    first = viewer()
    tile = centre_tile(first, scene)
    data = first.tile(scene, "GRD", 15, *tile, None, None)
    coarse = first.tile(scene, "GRD", 15, *tile, None, None, preview=True)
    other = first.tile(scene, "GRD", 15, *tile, -50.0, 50.0)
    assert first.counts == {"requests": 3, "disk": 0, "rendered": 3} and other != data
    second = viewer()  # 重啟
    assert second.tile(scene, "GRD", 15, *tile, None, None) == data
    assert second.tile(scene, "GRD", 15, *tile, None, None, preview=True) == coarse
    assert second.tile(scene, "GRD", 15, *tile, -50.0, 50.0) == other
    second.tile(scene, "GRD", 15, *tile, None, None)
    assert second.counts == {"requests": 4, "disk": 3, "rendered": 0}
    assert second.cache_info()["disk_MB"] is not None


def test_size_is_bounded_and_oldest_goes_first(tmp_path):
    cache = TileCache(str(tmp_path), V, max_bytes=1000)
    for i in range(9):
        cache.put(i, b"x" * 100)
        os.utime(cache._path(i), (i, i))
    assert cache.get(0)  # 剛用過，應保留
    for i in range(9, 12):
        cache.put(i, b"x" * 100)
    assert cache.size <= 1000 and cache.get(0) and cache.get(11) and cache.get(1) is None
    assert TileCache(str(tmp_path), V).size == sum(s for _, s, _ in cache._files())


def test_new_version_drops_old_tiles_only(tmp_path):
    TileCache(str(tmp_path), V).put("k", b"old")
    (tmp_path / "notes.txt").write_text("keep")
    (tmp_path / "v-mine").mkdir()
    fresh = TileCache(str(tmp_path), "abcdef0123")
    assert fresh.get("k") is None
    assert sorted(p.name for p in tmp_path.iterdir()) == ["notes.txt", "v-abcdef0123", "v-mine"]


def test_unwritable_disk_is_not_fatal(tmp_path, monkeypatch):
    cache = TileCache(str(tmp_path), V)

    def full(*_):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", full)
    cache.put("k", b"data")
    assert cache.get("k") is None and not list(cache._files())


def test_concurrent_use_never_returns_partial_tiles(tmp_path):
    cache, bad, stop = TileCache(str(tmp_path), V, max_bytes=300_000), [], time.time() + 1

    def run(n):
        while time.time() < stop:
            key = n % 5
            cache.put(key, bytes([key]) * 50_000)
            data = cache.get(key)
            if data is not None and data != bytes([key]) * 50_000:
                bad.append(key)
            n += 1
    threads = [threading.Thread(target=run, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not bad


def test_browser_cache_depends_on_version(tmp_path, scene):  # noqa: F811
    class One:
        scenes = {"S1": scene}
    viewer = Viewer(str(tmp_path))
    client = create_app(One(), viewer=viewer).test_client()
    url = "/api/scenes/S1/image/GRD/15/{}/{}.png".format(*centre_tile(viewer, scene))
    assert "immutable" in client.get(f"{url}?v={VERSION}").headers["Cache-Control"]
    assert "3600" in client.get(url).headers["Cache-Control"] and "3600" in client.get(url + "?v=old").headers["Cache-Control"]
    assert client.get("/api/cache").json["rendered"] == 1


def test_large_tile_equals_four_small_ones(tmp_path, scene):  # noqa: F811
    viewer = Viewer(str(tmp_path), disk=TileCache(str(tmp_path / "tiles"), VERSION))
    x, y = (n // 2 for n in centre_tile(viewer, scene))
    def image(*a, **k):
        return cv2.imdecode(np.frombuffer(viewer.tile(scene, "GRD", *a, None, None, **k), "uint8"), cv2.IMREAD_UNCHANGED)
    big = image(14, x, y, size=512)
    small = np.vstack([np.hstack([image(15, 2 * x + i, 2 * y + j) for i in (0, 1)]) for j in (0, 1)])
    assert big.shape == (512, 512, 4) and big[..., 3].any() and np.array_equal(big[..., 3], small[..., 3])
    gap = np.abs(big.astype(int) - small)[..., 0]  # 內插座標原點不同，極少數像素有捨入差異
    assert gap.max() <= 4 and (gap > 0).mean() < 1e-4
    assert image(14, x, y).shape == (256, 256, 4)  # 兩種尺寸不共用快取


def test_tile_size_is_restricted_and_thumbnails_are_batched(tmp_path, scene):  # noqa: F811
    class One:
        scenes = {"S1": scene}
    client = create_app(One(), viewer=Viewer(str(tmp_path))).test_client()
    assert client.get("/api/scenes/S1/image/GRD/15/1/1.png?size=4096").status_code == 422
    from thumbs import Thumbs
    ids = list(Thumbs()._data)[:80]
    got = client.get("/api/thumbs", query_string=[("id", i) for i in ["none", *ids]]).json
    assert len(got) == 59 and "none" not in got and base64.b64decode(got[ids[0]])[:2] == b"\xff\xd8"
