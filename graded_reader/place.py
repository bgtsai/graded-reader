"""資料放哪裡。
home＝設定、紀錄、鎖，固定跟著程式；data＝書架、單詞本、改寫、書檔，預設跟 home 同一個，可以另外選。
place.json 寫著 data 在哪裡。搬一律是：抄過去 → 核對 → 改 place.json。原本的從來不刪，中途斷電就是還沒搬。"""
import hashlib
import json
import os
import pathlib
import shutil
import sqlite3
import threading
import time

from . import desktop
from .db import MIGRATIONS, copy_db
from .paths import DB, on_network
from .text import tr

SETTINGS, NOTE, LAST = "settings.db", "place.json", "last.json"
PARTS = ("books", "covers", "backups")
SPARE = 200 << 20      # 搬完至少還要剩這麼多
WAIT_S = 5             # 另一份正在結束時等多久
CHUNK = 1 << 20
EVERY_S = 0.5
SUB = "graded-reader-data"     # 選到已經有別的東西的資料夾時，自己開一層
ASIDE = "換掉的 "


class PlaceError(Exception):
    pass


class Stopped(Exception):
    pass


# ---- 檔案 ----
def load(path):
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, d):
    temp = path.with_suffix(".tmp")
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def same(a, b):
    return _norm(a) == _norm(b)


def inside(a, b):
    """a 在 b 裡面（或就是 b）。"""
    a, b = _norm(a), _norm(b)
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def _norm(p):
    return os.path.normcase(os.path.realpath(p))


def read(home):
    """書放在哪裡。寫的是相對路徑時從 home 算：整個程式資料夾搬走也對。"""
    where = load(home / NOTE).get("data")
    return pathlib.Path(os.path.normpath(home / where)) if where else home


def note(home, data, before, program=None):
    where = "" if same(data, home) else os.path.relpath(data, home) if program and inside(data, program) else str(data)
    save(home / NOTE, {"data": where, "before": str(before), "at": time.time()})


def files(folder, parts=PARTS):
    """[(相對路徑, 大小)]。抄到一半的不算。"""
    out = []
    for part in parts:
        for p in sorted((folder / part).rglob("*")):
            if p.is_file() and p.suffix != ".part":
                out.append((p.relative_to(folder), p.stat().st_size))
    return out


def db_size(folder):
    return sum(p.stat().st_size for p in (folder / DB, folder / (DB + "-wal")) if p.exists())


def need(src, dst):
    """還要抄多少。上次抄到一半的不重算。"""
    return db_size(src) + sum(n for rel, n in files(src) if _size(dst / rel) != n)


def room(folder):
    while not folder.exists() and folder.parent != folder:
        folder = folder.parent
    try:
        return shutil.disk_usage(folder).free
    except OSError as e:
        raise PlaceError(tr("這個資料夾不能用：{0}", folder)) from e


def _size(p):
    try:
        return p.stat().st_size
    except OSError:
        return -1


def _digest(path, tick=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
            if tick:
                tick(len(chunk))
    return h.digest()


def copy_file(a, b, tick=None):
    """抄好、核對過才換上名字。tick(幾個位元組)＝大檔案的進度，寫一遍、核對一遍各算一次；它丟例外就停，抄到一半的刪掉。"""
    if _size(b) == _size(a) and _digest(a) == _digest(b):
        return
    b.parent.mkdir(parents=True, exist_ok=True)
    part, h = b.with_name(b.name + ".part"), hashlib.sha256()
    try:
        with open(a, "rb") as x, open(part, "wb") as y:
            while chunk := x.read(CHUNK):
                h.update(chunk)
                y.write(chunk)
                if tick:
                    tick(len(chunk))
            y.flush()
            os.fsync(y.fileno())
        good = _digest(part, tick) == h.digest()
    except BaseException:
        if tick:  # 幾 GB 的半個檔不能留著占空間
            part.unlink(missing_ok=True)
        raise
    if not good:
        part.unlink()
        raise PlaceError(tr("抄過去的檔案跟原本的不一樣（{0}），那個磁碟可能有問題", a.name))
    shutil.copystat(a, part)
    os.replace(part, b)


def copy_files(src, dst, tick=lambda n: None, done=None, parts=PARTS):
    """done＝這一次已經抄過、沒再變的就跳過；最後那一趟才會快。"""
    done = {} if done is None else done
    for rel, size in files(src, parts):
        st = (src / rel).stat()
        mark = (st.st_size, st.st_mtime_ns)
        if done.get(rel) != mark:
            copy_file(src / rel, dst / rel)
            done[rel] = mark
        tick(size)


def copy_between(a, b):
    con = sqlite3.connect(a)
    try:
        copy_db(con, b)
    finally:
        con.close()


def why(e):
    if isinstance(e, OSError):
        return tr("磁碟滿了") if e.errno == 28 or getattr(e, "winerror", 0) == 112 else tr("檔案讀寫不了（{0}）", e.strerror or e)
    return str(e).rstrip(tr("。"))


def hold(folder, wait=0):
    """占住一個資料夾，兩個程式才不會同時寫同一份。"""
    end = time.monotonic() + wait
    try:
        lock = desktop.Instance(folder)
        while not lock.acquire():
            if time.monotonic() > end:
                return None
            time.sleep(0.2)
    except OSError as e:
        raise PlaceError(tr("這個資料夾不能寫入：{0}", folder)) from e
    return lock


# ---- 開程式時：把以前放在別處的搬進程式資料夾 ----
def settle(home, old):
    """回傳 (這次用哪個資料夾, 占住它的鎖, 要告訴使用者的話)。搬不成就照舊用原本的，下次再試。"""
    if (home / DB).exists() or (home / NOTE).exists():
        return home, None, ""
    last = load(old / LAST).get("home")
    if last and same(last, home):  # 這裡用過了，現在是空的＝使用者自己清掉的
        return home, None, ""
    # 解壓縮到新資料夾的人，最近用的在上一個程式資料夾裡，不是最早的那一份
    src = pathlib.Path(last) if last and pathlib.Path(last, SETTINGS).exists() else old
    if not (src / DB).exists() and not (src / NOTE).exists():
        return home, None, ""
    lock = hold(src, WAIT_S)
    if not lock:
        raise desktop.Another(tr("原本的 graded-reader 還開著，要先結束才能把書架搬過來。從右下角的小圖示按〔結束〕，再開一次。"))
    try:
        data = read(src)
        # 放在上一個程式資料夾裡的也要抄：那個資料夾之後多半會被刪掉。另外選的位置就照舊用那裡
        bring = same(data, src) or src != old and inside(data, src.parent)
        if bring:
            if not (data / DB).exists():
                raise PlaceError(tr("找不到 {0}", data))
            left = need(data, home)
            if room(home) < left + SPARE:
                raise PlaceError(tr("空間不夠，還要 {0} MB", (left + SPARE) >> 20))
        for p in (src / "logs").glob("run-*.log"):  # 上次有沒有正常結束寫在裡面
            copy_file(p, home / "logs" / p.name)
        if (src / SETTINGS).exists():
            copy_between(src / SETTINGS, home / SETTINGS)
        if bring:
            copy_files(data, home)
            copy_between(data / DB, home / DB)
        note(home, home if bring else data, data)
    except (OSError, sqlite3.Error, PlaceError) as e:
        return src, lock, tr("沒有把書架搬到程式資料夾：{0}。這次先用原本的位置，下次開程式會再試。", why(e))
    lock.release()
    if not bring:
        return home, None, ""
    more = tr("模型還在 {0}，那個資料夾先不要刪。", src.parent) if src != old and (src.parent / "models").is_dir() else ""
    return home, None, tr("書架、單詞本、改寫已經複製到程式資料夾，原本的還留著。") + more


def remember(old, home):
    """記住最近用的是哪一份，下次解壓縮到新的資料夾時從這裡接。寫不進去沒關係。"""
    try:
        if load(old / LAST).get("home") != str(home):
            old.mkdir(parents=True, exist_ok=True)
            save(old / LAST, {"home": str(home)})
    except OSError as e:
        print(f"沒有記到這次用的位置：{e}")


class Place:
    """開著的時候。搬在背景做，最後換過去那一下才擋住別的動作。"""
    def __init__(self, home, program=None):
        self.home, self.program, self.app = home, program, None
        self.data, self._held = read(home), None
        if not same(self.data, home):
            if not (self.data / DB).exists():
                raise PlaceError(tr("書架放在 {0}，現在找不到。\n\n是外接的磁碟就先接上，再開一次。\n真的不在了的話，刪掉 {1}，就會改用程式資料夾裡的。", self.data, home / NOTE))
            self._held = hold(self.data, WAIT_S)
            if not self._held:
                raise PlaceError(tr("書架（{0}）正在被另一個 graded-reader 使用。先把那一個結束，再開一次。", self.data))
        self._lock, self._stop, self._thread, self._told, self._n = threading.Lock(), threading.Event(), None, 0, 0
        self.state, self.message, self.done, self.total = "idle", "", 0, 0  # idle／running／done／error

    @property
    def beside(self):
        """放在程式資料夾裡（不是退回使用者資料夾）。"""
        return bool(self.program) and same(self.home, self.program / "data")

    @property
    def models(self):
        """新下載的模型預設放哪裡。"""
        return (self.program if self.beside else self.home) / "models"

    @property
    def busy(self):
        return self.state == "running"

    def follow(self, base, settings):
        """整個程式資料夾被搬走過：指到舊位置的模型跟著改。"""
        if not self.beside:
            return
        r = base.one("SELECT value FROM about WHERE key='program'")
        old, now = r["value"] if r else "", str(self.program)
        if old == now:
            return
        changes = {}
        for k in ("model_path", "llama_path", "download_path"):
            v = settings.get(k)
            if old and v and inside(v, old) and not os.path.exists(v):
                new = self.program / os.path.relpath(v, old)
                if new.exists():
                    changes[k] = str(new)
        settings.update(changes)
        base.run("INSERT INTO about VALUES('program',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (now,))

    # ---- 給頁面看 ----
    def snapshot(self):
        return {"state": self.state, "message": self.message, "done": self.done, "total": self.total, "n": self._n}

    def info(self):
        before = load(self.home / NOTE).get("before", "")
        left = bool(before) and not same(before, self.data) and (pathlib.Path(before) / DB).exists()
        folder = self.app.download.where(self.app.settings.get("download_path"))
        mine = [p for pattern in ("*.gguf", "*.gguf.part", "llama-b*/**/*") for p in folder.glob(pattern) if p.is_file()] if folder.is_dir() else []
        return {"home": str(self.home), "data": str(self.data), "default": same(self.data, self.home), "beside": self.beside or not self.program,
                "used": db_size(self.data) + sum(n for _, n in files(self.data)), "free": room(self.data), "before": before if left else "",
                "models": {"folder": str(folder), "used": sum(p.stat().st_size for p in mine), "free": room(folder)}, "move": self.snapshot(), "carry": self.app.carry.snapshot()}

    def look(self, text):
        """選了這個資料夾會怎樣。空的＝放回程式資料夾。"""
        p = self.home
        if text:
            p = pathlib.Path(text)
            if not p.is_absolute():
                raise PlaceError(tr("資料夾要寫完整的路徑，例如 D:\\我的書。"))
            if on_network(p):
                raise PlaceError(tr("不能放在 NAS 或網路磁碟：連線斷掉時，書架和單詞本會壞掉。請選這台電腦的磁碟。"))
            if p.exists() and not p.is_dir():
                raise PlaceError(tr("這是檔案，請選資料夾。"))
            if self.program and same(p, self.program):
                p = self.home
        if same(p, self.data):
            return {"path": str(p), "kind": "same"}
        if not (p / DB).exists() and not self._ours(p):
            p = p / SUB
            if not (p / DB).exists() and not self._ours(p):
                raise PlaceError(tr("{0} 裡面有別的東西，換一個資料夾。", p))
        if same(p, self.data):
            return {"path": str(p), "kind": "same"}
        if inside(p, self.data) and not same(self.data, self.home) or self.program and inside(p, self.program / "_internal") or any(inside(p, self.data / x) for x in (*PARTS, "logs")):
            raise PlaceError(tr("不能放在這裡，這是程式自己在用的資料夾。換一個。"))
        out = {"path": str(p), "kind": "has" if (p / DB).exists() else "free", "need": need(self.data, p), "free": room(p)}
        out["fits"] = out["free"] >= out["need"] + SPARE
        return {**out, **(peek(p / DB) if out["kind"] == "has" else {})}

    def _ours(self, p):
        """空的，或只有我們自己的東西（上次抄到一半）。"""
        if same(p, self.home) or not p.exists():
            return True
        try:
            return all(x.name in (*PARTS, "running.lock") or x.name.startswith((DB, ASIDE)) for x in p.iterdir())
        except OSError as e:
            raise PlaceError(tr("這個資料夾讀不到：{0}", p)) from e

    # ---- 換 ----
    def adopt(self, text):
        """那裡本來就有一份：直接改用它。書的編號全部不同，所以整個重開。"""
        with self._lock:
            if self.busy:
                raise PlaceError(tr("正在搬，等它做完。"))
            d = self.look(text)
            if d["kind"] != "has":
                raise PlaceError(tr("那裡沒有書架。"))
            if d["version"] > len(MIGRATIONS):
                raise PlaceError(tr("那一份是較新版的程式建立的，這個程式打不開。"))
            to = pathlib.Path(d["path"])
            self._free(to)
            self.app.settings.update({"source": 0})  # 外部 API 的編號是那一份自己的，同一個號碼可能是別家
            note(self.home, to, self.data, self.program)
        return bool(self.app.restart and self.app.restart())

    def _free(self, to):
        if not same(to, self.home):
            lock = hold(to)
            if not lock:
                raise PlaceError(tr("那裡的書架正在被另一個 graded-reader 使用。先把那一個結束。"))
            lock.release()

    def start(self, text, over=False):
        """搬過去。over＝那裡本來有一份，改名留著。"""
        with self._lock:
            if self.busy:
                return
            d = self.look(text)
            if d["kind"] == "same":
                raise PlaceError(tr("已經在這裡了。"))
            if d["kind"] == "has" and not over:
                raise PlaceError(tr("那裡已經有一份書架。"))
            if not d["fits"]:
                raise PlaceError(tr("空間不夠：要 {0} MB，那個磁碟只剩 {1} MB。", (d['need'] + SPARE) >> 20, d['free'] >> 20))
            to = pathlib.Path(d["path"])
            self._free(to)
            self._stop.clear()
            self.done, self.total = 0, max(1, db_size(self.data) + sum(n for _, n in files(self.data)))
            self._set("running", tr("準備搬"))
            self._thread = threading.Thread(target=self._run, args=(to, d["kind"] == "has"), daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        t = self._thread
        if t and t is not threading.current_thread():
            t.join(10)

    def close(self):
        self.stop()
        if self._held:
            self._held.release()
            self._held = None

    def _set(self, state, message):
        self.state, self.message, self._told, self._n = state, message, time.monotonic(), self._n + 1
        self.app.hub.send("moving", **self.snapshot())

    def _tick(self, n):
        if self._stop.is_set():
            raise Stopped
        self.done = min(self.total, self.done + n)
        if time.monotonic() - self._told > EVERY_S:
            self._set("running", tr("正在複製，可以照常使用"))

    def _run(self, to, taken):
        lock, books = None, self.app.books
        try:
            if not same(to, self.home):
                to.mkdir(parents=True, exist_ok=True)
                lock = hold(to)
                if not lock:
                    raise PlaceError(tr("那裡的書架正在被另一個 graded-reader 使用"))
            if taken:
                aside(to)
            seen, was = {}, self.data
            copy_files(was, to, self._tick, seen)
            with books.hold():  # 這段時間不能加書、換書
                copy_files(was, to, done=seen)
                self._set("running", tr("核對書架和單詞本"))
                self.app.db.move(to / DB, lambda: note(self.home, to, was, self.program))
                self.data, held, self._held, lock = to, self._held, lock, None
                books.use(to)
            if held:
                held.release()
        except Stopped:
            self._set("idle", tr("停下來了，還是用原本的位置。"))
        except (OSError, sqlite3.Error, PlaceError) as e:
            self._set("error", tr("沒有搬成：{0}。還是用原本的位置，什麼都沒少。", why(e)))
        else:
            self.done = self.total
            self._set("done", tr("搬好了，已經改用新的位置。"))
        finally:
            if lock:
                lock.release()


def aside(folder):
    """那裡原本的那一份移進「換掉的 …」，不刪。"""
    box = folder / (ASIDE + time.strftime("%Y-%m-%d %H%M%S"))
    box.mkdir()
    for name in (DB, DB + "-wal", DB + "-shm", *PARTS):
        if (folder / name).exists():
            os.replace(folder / name, box / name)


def peek(path):
    """那一份有幾本書、最後什麼時候用過。"""
    try:
        con = sqlite3.connect(path)
        try:
            version = con.execute("PRAGMA user_version").fetchone()[0]
            table = "person_book" if version >= 18 else "book"   # 分人之前的那一份，書架記在 book
            n, read_at, added = con.execute(f"SELECT count(*), max(read_at), max(added_at) FROM {table} WHERE on_shelf=1").fetchone()
        finally:
            con.close()
    except sqlite3.Error as e:
        raise PlaceError(tr("那裡的書架打不開：{0}", e)) from e
    return {"books": n, "at": max(read_at or 0, added or 0) or None, "version": version}
