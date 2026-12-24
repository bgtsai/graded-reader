"""下載模型與 llama.cpp：固定版本、可續傳、驗 SHA-256。選到已經有檔案的資料夾就直接用，不重新下載。"""
import hashlib
import os
import pathlib
import re
import shutil
import threading
import time
import urllib.request
import zipfile

from .text import tr

LLAMA_DIR = "llama-b13418"
ITEMS = [  # 2026-12-22 查；跟 model-test/model_test.ps1 測過的是同一份
    {"id": "llama", "label": "llama.cpp", "file": "llama-b13418-bin-win-vulkan-x64.zip", "size": 30913214,
     "url": "https://github.com/ggml-org/llama.cpp/releases/download/b13418/llama-b13418-bin-win-vulkan-x64.zip",
     "sha256": "a11727d76da7202156f9f06b46a06b043d09c6071465c590301c45f25cb8ea0a"},
    {"id": "model", "label": "Gemma 4 12B", "file": "gemma-4-12b-it-qat-q4_0.gguf", "size": 6975879296,
     "url": "https://huggingface.co/google/gemma-4-12B-it-qat-q4_0-gguf/resolve/29d097773436b69ff9feafd636ab4cf873786537/gemma-4-12b-it-qat-q4_0.gguf",
     "sha256": "93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b"},
]
SPARE = 500 << 20        # 解壓縮與資料庫要用的空間
TRIES = 5                # 連續幾次一個位元組都沒收到才放棄
RETRY_S = 5
QUIET_S = 60
CHUNK = 1 << 20
EVERY_S = 1              # 多久告訴頁面一次


class Stopped(Exception):
    pass


class DownloadError(Exception):
    pass


class Downloader:
    """on_change()：進度變了；on_done({設定鍵: 路徑})：全部下載好，路徑可以直接寫進設定。"""
    def __init__(self, default, on_change, on_done):
        self.default, self.on_change, self.on_done = default, on_change, on_done
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._told = 0
        self.state, self.message = "idle", ""      # idle／running／checking／done／error
        self.done = self.total = 0
        self.speed = 0.0

    @property
    def busy(self):
        return self.state in ("running", "checking")

    def snapshot(self):
        out = {"state": self.state, "message": self.message, "done": self.done, "total": self.total}
        if self.state == "running" and self.speed:
            out["eta_s"] = max(1, round((self.total - self.done) / self.speed))
        return out

    def look(self, folder, ids):
        """這個資料夾還要下載多少、放不放得下。"""
        folder = self.where(folder)
        left = sum(max(0, i["size"] - _have(folder, i)) for i in ITEMS if i["id"] in ids)
        try:
            free = shutil.disk_usage(_existing(folder)).free
        except OSError as e:
            raise DownloadError(tr("這個資料夾不能用：{0}", folder)) from e
        return {"folder": str(folder), "free": free, "left": left, "fits": not left or free >= left + SPARE}

    def where(self, folder):
        p = pathlib.Path(folder) if folder else self.default
        if not p.is_absolute():
            raise DownloadError(tr("資料夾要寫完整的路徑，例如 D:\\models。"))
        return p

    def start(self, folder, ids):
        room = self.look(folder, ids)
        if not room["fits"]:
            raise DownloadError(tr("空間不夠：還要 {0}，這個磁碟只剩 {1}。", gb(room['left'] + SPARE), gb(room['free'])))
        with self._lock:
            if self.busy:
                if self._stop.is_set():
                    raise DownloadError(tr("還在停止上一次的下載，等幾秒再按一次。"))
                return
            items = [i for i in ITEMS if i["id"] in ids]
            self._stop.clear()
            self.done, self.total, self.speed = 0, sum(i["size"] for i in items), 0.0
            self._set("running", tr("準備下載"))
            self._thread = threading.Thread(target=self._run, args=(pathlib.Path(room["folder"]), items), daemon=True)
            self._thread.start()

    def stop(self):
        """停下來；已經下載的留著，下次從那裡繼續。"""
        self._stop.set()
        t = self._thread
        if t and t is not threading.current_thread():
            t.join(3)

    def _set(self, state, message):
        self.state, self.message = state, message
        self._told = time.monotonic()
        self.on_change()

    # ---- 背景 ----
    def _run(self, folder, items):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            paths, before = {}, 0
            for item in items:
                if item["id"] == "llama":
                    paths["llama_path"] = str(self._llama(folder, item, before))
                else:
                    paths["model_path"] = str(self._file(folder, item, before))
                before += item["size"]
                self.done = before
            if self._stop.is_set():
                raise Stopped
        except Stopped:
            return self._set("idle", tr("停下來了，下次會接著下載。"))
        except (OSError, DownloadError, zipfile.BadZipFile) as e:
            return self._set("error", str(e) if isinstance(e, DownloadError) else tr("下載沒有完成：{0}", e))
        self._set("done", tr("下載好了"))
        self.on_done(paths)
        return None

    def _llama(self, folder, item, before):
        target = folder / LLAMA_DIR
        got = _server_in(target)
        if got:
            return got
        archive = self._file(folder, item, before)
        temp = folder / (LLAMA_DIR + ".tmp")
        shutil.rmtree(temp, ignore_errors=True)
        with zipfile.ZipFile(archive) as z:
            z.extractall(temp)
        shutil.rmtree(target, ignore_errors=True)
        os.replace(temp, target)
        archive.unlink()
        got = _server_in(target)
        if not got:
            raise DownloadError(tr("下載的 llama.cpp 裡沒有 llama-server。"))
        return got

    def _file(self, folder, item, before):
        path, part = folder / item["file"], folder / (item["file"] + ".part")
        if path.exists():
            if path.stat().st_size == item["size"] and self._good(path, item, before):
                return path
            path.unlink()
        empty = 0
        while True:
            have = part.stat().st_size if part.exists() else 0
            if have > item["size"]:
                part.unlink()
                have = 0
            if have == item["size"]:
                break
            try:
                self._fetch(item, part, have, before)
                why = tr("連線斷了")
            except OSError as e:  # urllib 的錯誤都是 OSError
                why = str(getattr(e, "reason", "") or e)
            now = part.stat().st_size if part.exists() else 0
            if now >= item["size"]:
                continue
            empty = empty + 1 if now <= have else 0
            if empty >= TRIES:
                raise DownloadError(tr("下載不下來（{0}）：{1}", item['label'], why))
            self._set("running", tr("連線斷了，重新連線中（{0}）", item['label']))
            if self._stop.wait(RETRY_S):
                raise Stopped
        if not self._good(part, item, before):
            part.unlink()
            raise DownloadError(tr("下載到的 {0} 內容不對，已經刪掉，請再按一次下載。", item['label']))
        os.replace(part, path)
        return path

    def _fetch(self, item, part, have, before):
        req = urllib.request.Request(item["url"], headers={"User-Agent": "graded-reader", **({"Range": f"bytes={have}-"} if have else {})})
        from .remote import _context
        with urllib.request.urlopen(req, timeout=QUIET_S, context=_context()) as r:
            if have and r.status != 206:
                have = 0  # 伺服器不接受續傳，從頭來
            self.done = before + have
            marks = [(time.monotonic(), have)]
            self._set("running", tr("下載 {0}", item['label']))
            with open(part, "ab" if have else "wb") as f:
                while chunk := r.read(CHUNK):
                    if self._stop.is_set():
                        raise Stopped
                    f.write(chunk)
                    have += len(chunk)
                    self.done = before + have
                    now = time.monotonic()
                    if now - self._told >= EVERY_S:
                        marks = [m for m in marks if now - m[0] < 20] + [(now, have)]
                        self.speed = (have - marks[0][1]) / max(0.1, now - marks[0][0])
                        self._set("running", tr("下載 {0}", item['label']))

    def _good(self, path, item, before):
        """算雜湊。7 GB 要一分鐘左右，也顯示進度。"""
        self._set("checking", tr("檢查 {0}", item['label']))
        h, n = hashlib.sha256(), 0
        with open(path, "rb") as f:
            while chunk := f.read(4 * CHUNK):
                if self._stop.is_set():
                    raise Stopped
                h.update(chunk)
                n += len(chunk)
                self.done = before + n
                if time.monotonic() - self._told >= EVERY_S:
                    self._set("checking", tr("檢查 {0}", item['label']))
        return h.hexdigest() == item["sha256"]


def gb(n):
    """照 Windows 的算法：1 GB＝1024³。"""
    return f"{n / (1 << 20):.0f} MB" if n < 1 << 30 else f"{n / (1 << 30):.1f} GB"


def _existing(folder):
    """資料夾還沒建立時，看它上面一層。"""
    while not folder.exists() and folder.parent != folder:
        folder = folder.parent
    return folder


def _have(folder, item):
    if item["id"] == "llama" and _server_in(folder / LLAMA_DIR):
        return item["size"]
    for p in (folder / item["file"], folder / (item["file"] + ".part")):
        if p.is_file():
            return p.stat().st_size
    return 0


def _server_in(folder):
    """llama-server 所在的資料夾；不同版本的 zip 有時多包一層。"""
    if not folder.is_dir():
        return None
    return next((p.parent for p in sorted(folder.rglob("llama-server*")) if re.fullmatch(r"llama-server(\.exe)?", p.name)), None)
