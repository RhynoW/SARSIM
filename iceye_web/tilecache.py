"""圖磚磁碟快取：所有使用者共用，重啟後仍可使用，總量有上限（淘汰最久未用者）。"""

import hashlib
import os
import re
import shutil
import threading
import uuid


class TileCache:
    def __init__(self, folder, version, max_bytes=2_000_000_000):
        self.root, self.max_bytes = os.path.join(folder, "v-" + version), max_bytes
        self._lock = threading.Lock()
        os.makedirs(self.root, exist_ok=True)
        for name in os.listdir(folder):  # 算圖程式改版後，舊圖磚不再使用
            if re.fullmatch(r"v-[0-9a-f]{10}", name) and name != "v-" + version:
                shutil.rmtree(os.path.join(folder, name), ignore_errors=True)
        self.size = sum(size for _, size, _ in self._files())

    def _files(self):
        for folder, _, names in os.walk(self.root):
            for name in names:
                path = os.path.join(folder, name)
                try:
                    info = os.stat(path)
                except OSError:
                    continue
                yield info.st_mtime, info.st_size, path

    def _path(self, key):
        name = hashlib.sha256(repr(key).encode()).hexdigest()
        return os.path.join(self.root, name[:2], name + ".png")

    def get(self, key):
        path = self._path(key)
        try:
            with open(path, "rb") as f:
                data = f.read()
            os.utime(path)  # 記錄最近使用時間
            return data
        except OSError:
            return None

    def put(self, key, data):
        """先寫暫存檔再改名，讀取端不會看到寫到一半的圖磚。磁碟有問題時只是不快取。"""
        path = self._path(key)
        temporary = f"{path}.{uuid.uuid4().hex}.tmp"
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(temporary, "wb") as f:
                f.write(data)
            os.replace(temporary, path)
        except OSError:
            try:
                os.remove(temporary)
            except OSError:
                pass
            return
        with self._lock:
            self.size += len(data)
            if self.size > self.max_bytes:
                self._trim()

    def _trim(self):
        files = sorted(self._files())
        self.size = sum(size for _, size, _ in files)
        for _, size, path in files:
            if self.size <= self.max_bytes * 0.9:  # 多清一些，避免每次寫入都要掃描
                break
            try:
                os.remove(path)
                self.size -= size
            except OSError:
                pass
