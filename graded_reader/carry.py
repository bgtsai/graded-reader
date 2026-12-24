"""模型一起搬：「新下載的模型」換位置時，把正在用的模型檔與 llama.cpp 搬過去。
使用者說的是「移動」，不占兩份空間：同一個磁碟直接改位置；不同磁碟先複製、核對、改好設定，才刪掉原本的。
不同磁碟複製時模型照常用，換過去那一下才停，之後自己再載入。只動這兩樣，資料夾裡別的東西不碰。"""
import os
import pathlib
import re
import threading
import time

from .engine import server_exe
from .place import EVERY_S, PARTS, PlaceError, Stopped, _digest, _size, copy_file, inside, room, same, why
from .text import tr

SPARE = 500 << 20
BUSY_S = 10            # 檔案正在被別的程式讀（掃毒、算雜湊）時等多久
SERVER = re.compile(r"llama-server(\.exe)?")
LLAMA_FILES = re.compile(r"(llama-[^.]*|(license|readme).*|.*\.(exe|dll|pdb|so[.\d]*|dylib|metal|txt|md))", re.I)
SPLIT = re.compile(r"(.*-)\d{5}(-of-\d{5}\.gguf)", re.I)
LOADED = ("ready", "loading", "warming")


class Item:
    """要搬的一樣東西。files＝[(從哪裡, 到哪裡)]，values＝搬好之後的設定。"""
    def __init__(self, key, was, now, files, folder=None):
        self.key, self.was, self.now, self.files, self.folder = key, was, now, files, folder


class Carry:
    def __init__(self, app):
        self.app = app
        self._lock, self._stop, self._thread, self._told, self._n = threading.Lock(), threading.Event(), None, 0, 0
        self.state, self.message, self.done, self.total = "idle", "", 0, 0  # idle／running／done／error

    @property
    def busy(self):
        return self.state == "running"

    def snapshot(self):
        return {"state": self.state, "message": self.message, "done": self.done, "total": self.total, "n": self._n}

    # ---- 看要搬什麼 ----
    def _items(self, to):
        """(要搬的, llama.cpp 為什麼不搬)。已經在那裡的不算。"""
        s, out, left = self.app.settings.all(), [], ""
        model = pathlib.Path(s["model_path"]) if s["model_path"] else None
        if model and model.is_file() and not inside(model, to):
            cut = SPLIT.fullmatch(model.name)  # 分成好幾個檔的模型，少一個就不能用
            mine = [p for p in sorted(model.parent.iterdir()) if cut and (m := SPLIT.fullmatch(p.name)) and m.groups() == cut.groups()] or [model]
            out.append(Item("model_path", s["model_path"], str(to / model.name), [(p, to / p.name) for p in mine]))
        exe = server_exe(s["llama_path"]) if s["llama_path"] else None
        if exe and exe.is_file() and not inside(exe, to):
            folder = exe.parent
            new = to / folder.name
            if SERVER.fullmatch(exe.name) and folder.name and all(p.is_file() and LLAMA_FILES.fullmatch(p.name) for p in folder.iterdir()):
                now = new if pathlib.Path(s["llama_path"]).is_dir() else new / exe.name
                out.append(Item("llama_path", s["llama_path"], str(now), [(p, new / p.name) for p in sorted(folder.iterdir())], folder))
            else:
                left = str(folder)
        return out, left

    def look(self, text):
        """換到這個資料夾的話，要搬什麼。"""
        to = self.app.download.where(text)
        if to.exists() and not to.is_dir():
            raise PlaceError(tr("這是檔案，請選資料夾。"))
        place = self.app.place
        own = [place.data / x for x in PARTS] + [place.home / "logs"] + ([place.program / "_internal"] if place.program else [])
        if any(inside(to, x) for x in own):
            raise PlaceError(tr("不能放在這裡，這是程式自己在用的資料夾。換一個。"))
        items, left = self._items(to)
        pairs = [f for i in items for f in i.files]
        clash = next((b.name for a, b in pairs if b.exists() and (not b.is_file() or _size(a) != _size(b))), "")
        need = sum(_size(a) for a, b in pairs if not b.exists() and not _same_disk(a, to))
        free = room(to)
        return {"folder": str(to), "items": [i.key for i in items], "from": str(items[0].files[0][0].parent) if items else "", "size": sum(_size(a) for a, _ in pairs),
                "need": need, "free": free, "fits": not need or free >= need + SPARE, "left": left if items else "",
                "clash": clash, "theirs": bool(items) and not inside(items[0].was, self.app.download.where(self.app.settings.get("download_path")))}

    # ---- 搬 ----
    def start(self, text):
        with self._lock:
            if self.busy:
                return
            if self.app.download.busy:
                raise PlaceError(tr("正在下載模型，等它下載好再搬。"))
            d = self.look(text)
            if d["clash"]:
                raise PlaceError(tr("那裡已經有一個不一樣的 {0}，換一個資料夾。", d['clash']))
            if not d["fits"]:
                raise PlaceError(tr("空間不夠：要 {0} MB，那個磁碟只剩 {1} MB。", (d['need'] + SPARE) >> 20, d['free'] >> 20))
            to = pathlib.Path(d["folder"])
            items = self._items(to)[0]
            if not items:
                raise PlaceError(tr("沒有要搬的模型。"))
            self._stop.clear()
            self.done, self.total = 0, max(1, 2 * d["need"])  # 寫一遍、讀回來核對一遍
            self._set("running", tr("準備搬"))
            self._thread = threading.Thread(target=self._run, args=(to, items, text), daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        t = self._thread
        if t and t is not threading.current_thread():
            t.join(20)

    def _set(self, state, message):
        self.state, self.message, self._told, self._n = state, message, time.monotonic(), self._n + 1
        self.app.hub.send("carrying", **self.snapshot())

    def _tick(self, n):
        if self._stop.is_set():
            raise Stopped
        self.done = min(self.total, self.done + n)
        if time.monotonic() - self._told > EVERY_S:
            self._set("running", tr("正在複製，可以照常看書"))

    def _run(self, to, items, text):
        made, moved, resume, engine = [], [], False, self.app.local
        alive = lambda n: self._tick(0)  # 不算進度，只看有沒有按停止
        try:
            to.mkdir(parents=True, exist_ok=True)
            pairs = [f for i in items for f in i.files]
            # 那裡本來就有的、別的磁碟的都先弄好，剩下的才是真的改位置
            copied = [(a, b) for a, b in pairs if b.exists() or not _same_disk(a, to)]
            for a, b in copied:
                fresh = not b.exists()
                if not fresh and _digest(a, alive) != _digest(b, alive):
                    raise PlaceError(tr("那裡已經有一個不一樣的 {0}", b.name))
                if fresh:
                    made.append(b)
                    copy_file(a, b, self._tick)
            self._tick(0)
            self._set("running", tr("換到新的位置"))
            s = self.app.settings.all()
            if any(s[i.key] != i.was for i in items):
                raise PlaceError(tr("搬的時候換了模型"))
            resume = engine.state in LOADED
            if resume:
                engine.pause()  # Windows 開著的檔案搬不動也刪不掉
            for a, b in pairs:
                if (a, b) not in copied:
                    b.parent.mkdir(exist_ok=True)
                    _patient(lambda a=a, b=b: os.rename(a, b))
                    moved.append((a, b))
            self.app.settings.update({**{i.key: i.now for i in items}, "download_path": text})
        except (Stopped, OSError, PlaceError) as e:
            stuck = self._undo(made, moved, items)
            if resume and self.app.engine is engine:
                self.app.start_engine()
            if isinstance(e, Stopped):
                return self._set("idle", tr("停下來了，模型還在原本的位置。"))
            return self._set("error", tr("沒有搬成：{0}。", why(e)) + (tr("有檔案放不回去，在 {0}。", to) if stuck else tr("模型還在原本的位置。")))
        rest = [a for a, b in copied if not _gone(a)]
        for i in items:
            if i.folder:
                _drop(i.folder)
        if resume and self.app.engine is engine:
            self.app.start_engine()
        self.done = self.total
        return self._set("done", tr("搬好了") + (tr("，正在重新載入模型。") if resume else tr("。")) + (tr("原本的刪不掉，可以自己刪：{0}", rest[0].parent) if rest else ""))

    @staticmethod
    def _undo(made, moved, items):
        """恢復原狀。回傳放不回去的。"""
        stuck = []
        for a, b in reversed(moved):
            try:
                _patient(lambda a=a, b=b: os.rename(b, a))
            except OSError:
                stuck.append(b)
        for b in made:
            _gone(b)
        for i in items:
            if i.folder and i.files:
                _drop(i.files[0][1].parent)
        return stuck


def _same_disk(a, to):
    while not to.exists() and to.parent != to:
        to = to.parent
    return os.stat(a).st_dev == os.stat(to).st_dev


def _patient(do):
    """Windows 上檔案剛好被別的程式開著時，等一下再試。"""
    end = time.monotonic() + BUSY_S
    while True:
        try:
            return do()
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.2)


def _gone(p):
    try:
        _patient(lambda: p.unlink(missing_ok=True))
        return True
    except OSError as e:
        print(f"刪不掉 {p}：{e}")
        return False


def _drop(folder):
    """空了才刪。"""
    try:
        folder.rmdir()
    except OSError:
        pass
