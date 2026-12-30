"""別台電腦把它的資料搬來這台主機（主機這一邊；PC 那一邊是 join.py）。

只有主機是空的才收：書架上有書、單詞本有字、加了別的人、填了外部 API，都算有東西。
檔案先放在 incoming，一個一個對過 SHA-256；全部到齊、資料庫打得開才寫 ready.json，然後整個重開，由 swap_in() 在打開資料庫之前換上。
主機原本的那一份移進「換掉的 …」，不刪。"""
import hashlib
import json
import os
import pathlib
import re
import secrets
import shutil
import sqlite3
import threading
import time

from . import who
from .db import MIGRATIONS, Database
from .lan import HIDDEN
from .paths import DB
from .place import ASIDE, SPARE, _digest, load, room, save
from .settings import SPEC, BadSetting, check
from .text import tr

PROTOCOL = 1           # 意思變了才加一；欄位只能加
BOX, READY = "incoming", "ready.json"
NAME = re.compile(r"books/\d{1,18}\.epub|covers/(?:b\d{1,18}(?:\.icon)?\.(?:jpg|png)|icon\.key)|packs/[A-Za-z0-9-]{1,30}/(?:pack|ui)\.json|" + re.escape(DB))
MOST = 50000
CHUNK = 1 << 20
# 跟那台電腦綁在一起的設定不帶過來：路徑、埠、顯示卡量出來的、桌面程式才有的。金鑰解不開，所以模型來源也不帶
STAY = HIDDEN | {"lan", "vram", "pace", "load_s", "source", "share_model", "setup_done", "brought", "idle_quit_min", "notify_ready", "prep_awake"}


class BadBring(ValueError):
    pass


def files_of(place, packs):
    """要搬的檔案：[(名稱, 路徑)]，資料庫另外抄。"""
    out = []
    for part in ("books", "covers"):
        out += [(f"{part}/{p.name}", p) for p in sorted((place.data / part).glob("*")) if p.is_file()]
    out += [(f"packs/{p.parent.name}/{p.name}", p) for p in sorted(pathlib.Path(packs).glob("*/*.json"))]
    return [(n, p) for n, p in out if NAME.fullmatch(n)]


def swap_in(data, home):
    """開程式時、還沒打開資料庫之前。做到一半斷電，下次從這裡接著做。回傳要帶過來的設定；沒有要換的是 None。"""
    box = data / BOX
    ready = load(box / READY)
    if not ready:
        shutil.rmtree(box, ignore_errors=True)   # 傳到一半就沒有下文的
        return None
    keep = data / ready["aside"]
    names = [f"packs/{p.name}" for p in sorted((box / "packs").glob("*"))] + ["books", "covers", DB]
    for name in names:
        new, old = box / name, (home if name.startswith("packs/") else data) / name
        if not new.exists():
            continue   # 上次已經換好了
        for tail in ("-wal", "-shm", "") if name == DB else ("",):
            was = old.with_name(old.name + tail)
            if was.exists():
                to = keep / (name + tail)
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(was, to)
        old.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(new, old)
    return ready["settings"]


def done(data):
    shutil.rmtree(data / BOX, ignore_errors=True)


class Bring:
    def __init__(self, app):
        self.app, self._lock = app, threading.RLock()
        self._id, self._want, self._got = "", {}, set()

    @property
    def box(self):
        return self.app.place.data / BOX

    def has(self):
        """主機上現在有什麼。全部是 0 才能搬。"""
        n = lambda sql, *a: self.app.db.one(f"SELECT count(*) AS n FROM {sql}", a)["n"]  # noqa: E731
        return {"books": n("our_book WHERE on_shelf=1"), "words": n("word WHERE removed_at IS NULL"), "people": n("person WHERE gone_at IS NULL AND id<>?", who.FIRST),
                "apis": n("source WHERE removed_at IS NULL")}

    def _empty(self):
        has = self.has()
        if any(has.values()):
            raise BadBring(tr("主機上已經有東西了。"))

    def start(self, d):
        files = d.get("files")
        if d.get("protocol") != PROTOCOL or type(d.get("version")) is not int:
            raise BadBring(tr("兩台的版本不一樣，都更新到最新版再搬。"))
        if d["version"] > len(MIGRATIONS):
            raise BadBring(tr("主機的程式比較舊，請更新主機。"))
        if not isinstance(files, list) or not 0 < len(files) <= MOST:
            raise BadBring(tr("內容不對"))
        want = {}
        for f in files:
            if not (isinstance(f, dict) and isinstance(f.get("name"), str) and NAME.fullmatch(f["name"]) and type(f.get("size")) is int and f["size"] >= 0 and re.fullmatch(r"[0-9a-f]{64}", str(f.get("sha256")))):
                raise BadBring(tr("內容不對"))
            want[f["name"]] = (f["size"], f["sha256"])
        if DB not in want:
            raise BadBring(tr("內容不對"))
        with self._lock:
            self._empty()
            if (self.box / READY).exists():
                raise BadBring(tr("主機正在換上搬來的資料，等一下再看。"))
            for p in [p for p in self.box.rglob("*") if p.is_file() and p.relative_to(self.box).as_posix() not in want]:   # 上次傳一半、這次用不到的
                p.unlink()
            self._id, self._want = secrets.token_hex(8), want
            self._got = {n for n, (size, sha) in want.items() if (p := self.box / n).is_file() and p.stat().st_size == size and _digest(p).hex() == sha}
            need = [n for n in want if n not in self._got]
            if room(self.app.place.data) < sum(want[n][0] for n in need) + SPARE:
                self._id = ""
                raise BadBring(tr("主機的空間不夠，還要 {0} MB。", (sum(want[n][0] for n in need) + SPARE) >> 20))
            return {"id": self._id, "need": need}

    def _mine(self, number):
        if not number or number != self._id:
            raise BadBring(tr("這一次搬已經停掉了，再按一次重新開始。"))

    def size(self, number, name):
        with self._lock:
            self._mine(number)
            if name not in self._want:
                raise BadBring(tr("內容不對"))
            return self._want[name]

    def put(self, number, name, stream, length):
        size, sha = self.size(number, name)
        if length != size:
            raise BadBring(tr("內容不對"))
        out, h, left = self.box / name, hashlib.sha256(), length
        part = out.with_name(f"{out.name}.{secrets.token_hex(4)}.part")
        part.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(part, "wb") as f:
                while left:
                    chunk = stream.read(min(CHUNK, left))
                    if not chunk:
                        raise BadBring(tr("檔案沒有傳完，請再試一次。"))
                    h.update(chunk)
                    f.write(chunk)
                    left -= len(chunk)
                f.flush()
                os.fsync(f.fileno())
            if h.hexdigest() != sha:
                raise BadBring(tr("傳過去的檔案跟原本的不一樣，請再試一次。"))
            with self._lock:
                self._mine(number)
                os.replace(part, out)
                self._got.add(name)
        finally:
            part.unlink(missing_ok=True)

    def finish(self, number, settings):
        with self._lock:
            self._mine(number)
            if self._got != set(self._want):
                raise BadBring(tr("還有檔案沒有傳過來，再按一次重新開始。"))
            self._empty()   # 傳的時候有人在主機上加了東西
            self._ready_db()
            save(self.box / READY, {"aside": ASIDE + time.strftime("%Y-%m-%d %H%M%S"), "settings": carried(settings)})
            self._id = ""
        return bool(self.app.restart and self.app.restart())

    def _ready_db(self):
        """舊版的在這裡升級，打不開就不換。主機上配對過的裝置留著（不然搬的那台自己也進不來），那台電腦配對過的要重新配對。"""
        try:
            con = sqlite3.connect(self.box / DB)
            try:
                if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise sqlite3.DatabaseError("quick_check")
            finally:
                con.close()
            new = Database(self.box / DB)
        except sqlite3.Error as e:
            raise BadBring(tr("那裡的書架打不開：{0}", e)) from e
        keep = {t: self.app.db.all(f"SELECT * FROM {t}") for t in ("device", "device_setting", "helper")}
        try:
            with new.tx():
                new.run("DELETE FROM device")   # 各自的設定、幫手跟著一起刪
                for table, rows in keep.items():
                    for r in rows:
                        new.run(f"INSERT INTO {table}({','.join(r)}) VALUES({','.join('?' * len(r))})", tuple(r.values()))
                new.run("UPDATE source SET sealed=''")   # 用那台電腦的 Windows 帳號加密的，這裡解不開
                new.run("DELETE FROM scan")              # 書庫的路徑是那台電腦的
                new.run("DELETE FROM grade WHERE key NOT GLOB 'b[0-9]*'")
        finally:
            new.close()

    def stop(self, number):
        with self._lock:
            if number == self._id and number:
                self._id = ""
                shutil.rmtree(self.box, ignore_errors=True)


def carried(settings):
    """帶得過來的設定。看不懂的（那台比較新、檔案被改過）跳過那一個。"""
    out = {"setup_done": True}
    for k, v in (settings if isinstance(settings, dict) else {}).items():
        if k in SPEC and k not in STAY:
            try:
                out[k] = check(k, v)
            except BadSetting:
                print(f"搬來的設定 {k} 不能用，照主機原本的", flush=True)
    return json.loads(json.dumps(out))
