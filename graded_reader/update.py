"""檢查與下載新版。按了才連線：更新清單 → 核對簽章 → 下載 zip、核對 → 解開 → 交給 swap.py 在外面換檔，自己結束。
只動程式自己的檔案；data、models、另外選的資料夾都不碰。發布那一邊是 build/release.py。"""
import base64
import contextlib
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import zipfile

from . import __released__, __version__
from .download import Downloader, DownloadError, Stopped, gb
from .paths import resource_dir
from .text import tr

APP = "graded-reader"
REPO = "https://github.com/bgtsai/graded-reader"
FEED = f"{REPO}/releases/latest/download/update.json"
KEY = "e8db5b45bb5772a03f32fd0b6fe4f3d19d44069951e84c7879d915ef0e8f442d"  # 簽更新用的公鑰的指紋，跟 build/release_key.sha256 一樣
FEED_MAX = 1 << 20
WAIT_S = 20
ALIVE_S = 120            # 換檔的那一份多久沒開起來就算了；防毒軟體第一次看新的 exe 會慢
TIDY_S = 120
OLD_S = 3600             # 這麼久以前的工作不可能還在做（換到一半停電）
SPARE = 200 << 20
OURS = {"data", "models", "update"}  # 使用者的東西，新版裡不能有同名的
EXE = f"{APP}.exe"
SHA256 = bytes.fromhex("3031300d060960864801650304020105000420")  # PKCS#1 v1.5 裡「這是 SHA-256」的那一段


class BadUpdate(Exception):
    pass


# ---- 簽章 ----
def _der(raw, at, tag):
    """一個 DER 欄位：(內容, 下一個在哪裡)"""
    if raw[at] != tag:
        raise ValueError("DER")
    size, at = raw[at + 1], at + 2
    if size & 0x80:
        n = size & 0x7F
        size, at = int.from_bytes(raw[at:at + n], "big"), at + n
    if at + size > len(raw):
        raise ValueError("DER")
    return raw[at:at + size], at + size


def signed(data, signature, key):
    """RSASSA-PKCS1-v1_5＋SHA-256。標準函式庫沒有 RSA，驗章只要一次 pow()；補齊的那一段整段比對，不去解它。"""
    body, _ = _der(key, 0, 0x30)
    _, at = _der(body, 0, 0x30)
    bits, _ = _der(body, at, 0x03)
    pair, _ = _der(bits, 1, 0x30)
    n, at = _der(pair, 0, 0x02)
    e, _ = _der(pair, at, 0x02)
    n, e = int.from_bytes(n, "big"), int.from_bytes(e, "big")
    size = (n.bit_length() + 7) // 8
    if len(signature) != size:
        return False
    tail = SHA256 + hashlib.sha256(data).digest()
    return pow(int.from_bytes(signature, "big"), e, n).to_bytes(size, "big") == b"\x00\x01" + b"\xff" * (size - len(tail) - 3) + b"\x00" + tail


def number(version):
    """1.2.10 → (1, 2, 10)"""
    if not re.fullmatch(r"\d{1,5}(\.\d{1,5}){2}", version):
        raise ValueError(version)
    return tuple(map(int, version.split(".")))


def read_feed(raw):
    """核對過的更新清單。順序不能換：公鑰的指紋 → 簽章 → 才看內容。"""
    try:
        d = json.loads(raw)
        key, signature, text = (base64.b64decode(d[k], validate=True) for k in ("key", "signature", "manifest"))
        if hashlib.sha256(key).hexdigest() != KEY or not signed(text, signature, key):
            raise BadUpdate(tr("更新清單的簽章不對，不能用。可能是下載壞了，或不是我們發布的。"))
        m = json.loads(text)
        ok = (m["app"] == APP and number(m["version"]) and re.fullmatch(r"\d{4}-\d\d-\d\d", m["released"]) and re.fullmatch(r"[\w.-]+\.zip", m["file"])
              and re.fullmatch(r"[0-9a-f]{64}", m["sha256"]) and all(type(m[k]) is int and m[k] > 0 for k in ("size", "unpacked"))
              and all(isinstance(line, str) for lines in m["notes"].values() for line in lines))
        if not ok:
            raise ValueError("manifest")
        return m
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as e:
        raise BadUpdate(tr("更新清單看不懂。")) from e


def changes(version, native, all_=None):
    """這一版改了什麼。沒有那種語言就用英文。"""
    if all_ is None:
        try:
            all_ = json.loads((resource_dir() / "changes.json").read_text(encoding="utf-8")).get(version, {})
        except (OSError, ValueError):
            all_ = {}
    return all_.get(native) or all_.get("en") or []


def unpack(path, folder):
    """解開到 folder，回傳最外層有哪些東西。zip 已經核對過，這裡擋的是打包時的錯。"""
    shutil.rmtree(folder, ignore_errors=True)
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            parts = name.split("/")
            if parts[0] != APP or ".." in parts or "\\" in name or ":" in name:
                raise BadUpdate(tr("新版的檔案不對，沒有換。"))
        z.extractall(folder)
    names = sorted(p.name for p in (folder / APP).iterdir())
    if OURS & {n.lower() for n in names} or EXE not in names or "_internal" not in names:
        raise BadUpdate(tr("新版的檔案不對，沒有換。"))
    (folder / APP / EXE).chmod(0o755)  # zip 不記可以執行；Windows 不看這個
    return names


# ---- 換好之後，新開的這一份要做的（__main__.py 呼叫）----
def _job(program):
    try:
        return json.loads((program / "update" / "job.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def starting(program):
    """現在是不是「剛換好、swap.py 在外面等著看開不開得起來」的那一次。"""
    job = program and _job(program)
    return bool(job) and job["version"] == __version__ and not (program / "update" / "done").exists()


def gave_up(program, why):
    """新版開不起來：把原因留給 swap.py，不跳視窗，它會換回舊版。"""
    (program / "update" / "why").write_text(why, encoding="utf-8")


def started(program):
    (program / "update" / "started").write_text(__version__, encoding="utf-8")


class Updater:
    """state：idle／looking／latest／found／running（下載、核對、解開）／swap（要換了，程式會自己關）／error。"""
    def __init__(self, app, program):
        self.app, self.program, self.leave, self.port = app, program, None, 0  # leave()：結束程式；兩個都由 __main__.py 接上
        self.folder = program / "update" if program else None
        self.state, self.message, self.new, self.n = "idle", "", None, 0
        self._lock = threading.Lock()
        self._thread = self._tidying = None
        self.feed = Downloader(self.folder, self._changed, None)
        failed = self._failed()
        if failed:
            self.state, self.message = "error", failed

    @property
    def busy(self):
        return self.state in ("looking", "running", "swap")

    def _failed(self):
        """上次沒有換成：下次按〔檢查更新〕之前都看得到原因。"""
        try:
            d = json.loads((self.folder / "failed.json").read_text(encoding="utf-8"))
            why = {"quit": tr("舊的沒有正常結束"), "keep": tr("資料庫備份不了"), "move": tr("檔案換不掉，可能被別的程式占用"), "start": tr("新版開不起來"), "slow": tr("新版一直沒有開好")}[d["step"]]
            return tr("更新到 {0} 沒有成功：{1}。已經換回原本的版本，資料沒有變。", d["version"], tr("{0}（{1}）", why, d["detail"]) if d["detail"] else why)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return ""

    def snapshot(self):
        native = self.app.settings.get("native")
        out = {"n": self.n, "state": self.state, "message": self.message, "version": __version__, "released": __released__, "changes": changes(__version__, native), "why": self.why()}
        if self.new:
            out["new"] = {**{k: self.new[k] for k in ("version", "released", "size")}, "changes": changes("", native, self.new["notes"]), "page": f"{REPO}/releases/tag/v{self.new['version']}"}
        if self.state == "running":
            out |= {"done": self.feed.done, "total": self.feed.total}
        return out

    def why(self):
        """不能自動換的原因；空的＝可以。"""
        if not self.program:
            return tr("這一份是從原始碼執行的，要自己更新。")
        if self.app.place.busy or self.app.carry.busy:
            return tr("正在搬資料，搬完再更新。")
        if self.app.download.busy:
            return tr("正在下載模型，下載完再更新。")
        return ""

    def _set(self, state, message=""):
        self.state, self.message = state, message
        self._tell()

    def _changed(self):
        if self.state == "running":
            self.message = self.feed.message
            self._tell()

    def _tell(self):
        self.n += 1
        self.app.hub.send("update", **self.snapshot())

    def _go(self, state, fn):
        with self._lock:
            if self.busy:
                return
            self._set(state)
            self._thread = threading.Thread(target=self._guarded, args=(fn,), daemon=True)
            self._thread.start()

    def _guarded(self, fn):
        try:
            fn()
        except Stopped:
            self._set("found")
        except (BadUpdate, DownloadError, OSError, zipfile.BadZipFile) as e:
            self._set("error", str(e) if isinstance(e, (BadUpdate, DownloadError)) else tr("更新沒有完成：{0}", getattr(e, "reason", None) or e))
            self._clean()

    # ---- 檢查 ----
    def check(self):
        self._go("looking", self._check)

    def _check(self):
        from .remote import _context
        self.new = None
        if self.folder:
            (self.folder / "failed.json").unlink(missing_ok=True)
        try:
            with urllib.request.urlopen(urllib.request.Request(FEED, headers={"User-Agent": APP}), timeout=WAIT_S, context=_context()) as r:
                raw = r.read(FEED_MAX)
        except urllib.error.HTTPError as e:
            if e.code == 404:  # 還沒有發布過
                return self._set("latest")
            raise BadUpdate(tr("GitHub 回應 {0}，等一下再試。", e.code)) from e
        except OSError as e:
            raise BadUpdate(tr("連不上 GitHub：{0}", getattr(e, "reason", None) or e)) from e
        m = read_feed(raw)
        if number(m["version"]) <= number(__version__):  # 包括有人拿舊的清單來騙：簽章是對的，但是不會往回換
            return self._set("latest")
        self.new = m
        self._set("found")

    # ---- 下載、換 ----
    def start(self):
        if not self.new:
            raise BadUpdate(tr("先按〔檢查更新〕。"))
        if self.why():
            raise BadUpdate(self.why())
        self.feed._stop.clear()
        self.feed.done, self.feed.total, self.feed.speed = 0, self.new["size"], 0.0
        self._go("running", self._run)

    def stop(self):
        if self.state == "running":
            self.feed._stop.set()

    def close(self):
        self.feed._stop.set()

    def _run(self):
        m, here = self.new, self.folder
        if self._tidying:
            self._tidying.join(5)
        try:
            here.mkdir(exist_ok=True)
        except PermissionError as e:
            raise BadUpdate(tr("程式資料夾不能寫入，要自己下載新的、解壓縮覆蓋。")) from e
        databases = [self.app.base.path, self.app.db.path]
        need = m["size"] + 2 * m["unpacked"] + sum(os.path.getsize(p) for p in databases) + SPARE
        free = shutil.disk_usage(here).free
        if free < need:
            raise BadUpdate(tr("空間不夠：更新時要 {0}，這個磁碟只剩 {1}。", gb(need), gb(free)))
        for name in ("alive", "done", "started", "why", "job.json"):
            (here / name).unlink(missing_ok=True)
        for name in ("old", "broken", "keep"):
            shutil.rmtree(here / name, ignore_errors=True)
        item = {"id": "app", "label": tr("新版"), "file": m["file"], "size": m["size"], "sha256": m["sha256"], "url": f"{REPO}/releases/download/v{m['version']}/{m['file']}"}
        archive = self.feed._file(here, item, 0)
        self.feed._set("running", tr("解開檔案"))
        names = unpack(archive, here / "fresh")
        unpack(archive, here / "runner")  # 換檔的那一份自己也占著檔案，所以要兩份
        if self.feed._stop.is_set():
            raise Stopped
        if self.why():  # 下載的時候開始搬資料了
            raise BadUpdate(self.why())
        job = here / "job.json"
        job.write_text(json.dumps({"from": __version__, "version": m["version"], "pid": os.getpid(), "program": str(self.program), "fresh": str(here / "fresh" / APP), "names": names,
                                   "databases": [str(pathlib.Path(p).resolve()) for p in databases], "start": self.command()}, ensure_ascii=False), encoding="utf-8")
        proc = self.launch(here / "runner" / APP / EXE, job)
        end = time.monotonic() + ALIVE_S
        while not (here / "alive").exists():
            if proc.poll() is not None or time.monotonic() > end:
                if proc.poll() is None:
                    proc.kill()
                job.unlink(missing_ok=True)
                raise BadUpdate(tr("新版在這台電腦上打不開，沒有換，現在的照常用。"))
            time.sleep(0.1)
        self._set("swap", tr("正在換成新版，頁面會自己接回來"))
        time.sleep(0.5)  # 讓頁面先收到
        self.leave()

    def command(self):
        """換好之後怎麼打開：用原本的埠，開著的頁面才接得上，也不用再開一次瀏覽器。"""
        return [str(self.program / EXE), "--port", str(self.port), "--again"]

    def launch(self, exe, job):
        env, more = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}, {}
        if os.name == "nt":
            more["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        return subprocess.Popen([str(exe), "--replace", str(job)], cwd=self.program, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **more)

    # ---- 開好之後 ----
    def arrived(self):
        """開好了：告訴外面等著的那一份，說一聲，再把更新用的檔案清掉。"""
        if not self.folder or not self.folder.exists():
            return
        if starting(self.program):
            started(self.program)
            self.app.notice.say(tr("更新好了，現在是 {0}。", __version__), True)
        elif self.state == "error":
            self.app.notice.say(self.message, True)
        self._clean()

    def _clean(self):
        if self.folder and self.folder.exists():
            self._tidying = threading.Thread(target=self._tidy, daemon=True)
            self._tidying.start()

    def _tidy(self):
        """只留下沒換成的原因與紀錄。換檔的那一份還在執行就等它：它要靠 old 才換得回去。"""
        end, job = time.monotonic() + TIDY_S, _job(self.program)
        while job and not (self.folder / "done").exists() and time.time() - (self.folder / "job.json").stat().st_mtime < OLD_S:
            if time.monotonic() > end:
                return
            time.sleep(0.5)
        stay = {"failed.json", "log.txt"}
        if self.state == "error" and self.new:  # 再按一次〔更新〕時不用重新下載
            stay |= {self.new["file"], self.new["file"] + ".part"}
        while time.monotonic() < end and not self.busy:
            for p in self.folder.iterdir():
                if p.name in stay:
                    continue
                shutil.rmtree(p, ignore_errors=True)
                with contextlib.suppress(OSError):  # 是資料夾，或還被占用
                    p.unlink()
            if {p.name for p in self.folder.iterdir()} <= stay:
                return
            time.sleep(1)  # 換檔的那一份剛結束，檔案可能還沒放開
