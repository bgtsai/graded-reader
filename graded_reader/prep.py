"""背景準備：眼前要用的都備好之後，把整本書接著改寫、翻完。頁面沒開也做，所以段落由這裡自己從 EPUB 切。

順序：最近讀的書在前；書裡從目前位置往後到這一章結束，再補這一章前面，接著後面各章，最後是前面各章（近的先）。
每次挑工作都重新算，使用者跳到別處就跟著換。真正送給模型、存檔、讓路都在 rewrite.py。"""
import json
import os
import threading
import traceback

from . import paras, prompts, segment
from .books import NotFound
from .rewrite import Plan
from .settings import ZH

FINISHED = 0.99      # 讀到這裡就當成讀完了
LOOK_EVERY_S = 30    # 多久重看一次書架；有變動時會馬上叫醒
CHUNK_SHARE = 2      # 一次挑出一批的幾倍，實際送多少由 rewrite.py 決定
BUSY_ENGINE = ("ready", "loading", "warming")


class BookPlan(Plan):
    """整本書裡的一小段，樣子跟頁面送來的一樣。"""
    def __init__(self, book, items, chunk, kind, level):  # noqa: super 的檢查是給頁面用的
        self.client, self.level, self.show, self.before, self.at = "", level, [kind], "", 0.0
        self.book_id, self.title = book["id"], book["title"]
        self.paras = [{"key": k, "text": segment.normal(t), "sents": segment.sentences(t), "words": n, "chapter": ""} for k, n, t in items]
        self.pages, self.kind = [chunk], kind

    def order(self, s):
        return [("book", self.kind, i) for i in self.pages[0] if self.worth(i, self.kind)]


class Outline:
    """一本書的全部段落。"""
    def __init__(self, path):
        self.stamp = _stamp(path)
        self.texts, self.keys, self.words, self.sections = [], [], [], []
        for sec in paras.of_book(path):
            a = len(self.texts)
            for t in sec:
                self.texts.append(t)
                self.keys.append(segment.key_of(t))
                self.words.append(segment.words(t))
            if len(self.texts) > a:
                self.sections.append((a, len(self.texts)))
        self.total = sum(self.words)

    def ranges(self, at):
        """從第 at 段開始的順序：[(起, 迄)]。"""
        k = next((i for i, (a, b) in enumerate(self.sections) if a <= at < b), 0)
        if not self.sections:
            return []
        a, b = self.sections[k]
        return [r for r in [(max(a, at), b), (a, max(a, at)), *self.sections[k + 1:], *reversed(self.sections[:k])] if r[0] < r[1]]

    def index(self, key, fraction):
        """目前在第幾段。一樣的內文（* * *）可能有好幾段，挑離進度最近的。"""
        near = 0
        if fraction and self.total:
            left = fraction * self.total
            while near < len(self.words) - 1 and left >= self.words[near]:
                left -= self.words[near]
                near += 1
        same = [i for i, k in enumerate(self.keys) if k == key] if key else []
        return min(same, key=lambda i: abs(i - near)) if same else near


class Prep:
    def __init__(self, db, settings, books, rewriter, hub):
        self.db, self.settings, self.books, self.rewriter, self.hub = db, settings, books, rewriter, hub
        self._lock = threading.RLock()
        self._list, self._out, self._bad = [], {}, {}
        self._now = None           # 正在做的那本書
        self._told = None
        self._stop, self._look = False, threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self._thread.start()

    def close(self):
        self._stop = True
        self._look.set()
        self._thread.join(5)

    def changed(self):
        """書架、難度、設定、讀到哪裡變了。"""
        self._look.set()

    @property
    def on(self):
        s = self.settings.all()
        return s["api_prep"] if self.rewriter.engine.outside else s["prep"]  # 外部 API 要錢，另外一個開關，預設關

    # ---- 有哪些書 ----
    def _books(self):
        rows = self.db.all(
            "SELECT b.id, b.title, b.info, b.read_at, p.value AS position, l.value AS level, a.value AS at_key FROM book b"
            " LEFT JOIN book_state p ON p.book_id=b.id AND p.key='position' LEFT JOIN book_state l ON l.book_id=b.id AND l.key='level'"
            " LEFT JOIN book_state a ON a.book_id=b.id AND a.key='prep_at'"
            " WHERE b.on_shelf=1 ORDER BY b.read_at IS NULL, b.read_at DESC, b.added_at DESC, b.id DESC")
        out = []
        for r in rows:
            info = json.loads(r["info"])
            if info.get("kind") != "text" or not info.get("english"):
                continue
            position = json.loads(r["position"]) if r["position"] else None
            fraction = (position or {}).get("fraction") or 0
            out.append({"id": r["id"], "title": r["title"], "read": r["read_at"] is not None, "fraction": fraction, "done": fraction >= FINISHED,
                        "key": json.loads(r["at_key"]) if r["at_key"] else "", "level": json.loads(r["level"]) if r["level"] else self.settings.get("level")})
        return out

    def _wanted(self, books):
        """照順序，要做的書。"""
        books = [b for b in books if not b["done"]]
        if self.settings.get("prep_scope") == "current":
            return [b for b in books[:1] if b["read"]]
        return books

    def kinds(self, book):
        s = self.settings.all()
        sides = (s["compare_left"], s["compare_right"])
        no_simple = s["mode"] in ("compare", "zh") and "simple" not in sides
        return ([] if no_simple else [book["level"]]) + ([ZH] if "zh" in sides or s["mode"] == "zh" else [])

    def _loop(self):
        while not self._stop:
            self._look.clear()
            try:
                self._scan()
            except Exception:  # noqa: BLE001 — 一本壞掉的書不能讓背景準備整個停掉
                traceback.print_exc()
            self._look.wait(LOOK_EVERY_S)

    def _scan(self):
        books = self._books() if self.on else []
        with self._lock:
            self._list = books
            for gone in self._out.keys() - {b["id"] for b in books}:
                del self._out[gone]
        for b in self._wanted(books):
            if self._stop:
                return
            path = self.books._file(b["id"])
            stamp = _stamp(path)
            old = self._out.get(b["id"])
            if stamp and not (old and old.stamp == stamp) and self._bad.get(b["id"]) != stamp:
                try:
                    old = Outline(path)
                except Exception as e:  # noqa: BLE001
                    print(f"背景準備讀不了《{b['title']}》：{type(e).__name__}: {e}", flush=True)
                    self._bad[b["id"]] = stamp
                    continue
                with self._lock:
                    self._out[b["id"]] = old
            if old:
                self.rewriter.know(old.keys, self.kinds(b))
            self.rewriter.wake()
        self.tell()

    def place(self, book_id, key):
        """頁面說現在看到這一段。"""
        with self._lock:
            b = next((b for b in self._list if b["id"] == book_id), None)
            if b and b["key"] == key:
                return
            if b:
                b["key"] = key
        try:
            self.books.set_state(book_id, {"prep_at": key})
        except NotFound:  # 書剛被移除
            return
        self.changed()

    # ---- 挑工作（rewrite.py 拿著鎖呼叫）----
    def job(self):
        self._now = None
        if not self.on:
            return None
        with self._lock:
            books = [(b, self._out.get(b["id"])) for b in self._wanted(self._list)]
        for b, o in books:
            if not o:
                continue
            plan = self._next(b, o)
            job = plan and self.rewriter._pick(plan)
            if job:
                self._now = b["id"]
                return job
        return None

    def _next(self, b, o):
        kinds, size = self.kinds(b), self.settings.get("batch_words") * CHUNK_SHARE
        for a, z in o.ranges(o.index(b["key"], b["fraction"])):
            first = {}
            for kind in kinds:
                i = next((i for i in range(a, z) if self._todo(o, i, kind)), None)
                if i is not None:
                    first[kind] = i
            if not first:
                continue
            kind = min(first, key=lambda k: (first[k], kinds.index(k)))  # 落後的那一種先，兩種就會輪流
            i, chunk, words = first[kind], [], 0
            for j in range(i, z):
                if words >= size:
                    break
                chunk.append(j)
                words += o.words[j]
            start, before = i, 0
            sec = next(s for s, e in o.sections if s <= i < e)
            while start > sec and before < prompts.CONTEXT_WORDS:
                start -= 1
                before += o.words[start]
            items = [(o.keys[j], o.words[j], o.texts[j]) for j in range(start, chunk[-1] + 1)]
            return BookPlan(b, items, [j - start for j in chunk], kind, b["level"])
        return None

    def _todo(self, o, i, kind):
        return o.words[i] >= (1 if kind == ZH else segment.MIN_WORDS) and self.rewriter.lacks(o.keys[i], kind)

    def still(self, plan):
        """正在做的這一段還要不要。"""
        with self._lock:
            b = next((b for b in self._wanted(self._list) if b["id"] == plan.book_id), None)
        return self.on and b is not None and plan.kind in self.kinds(b)

    # ---- 給畫面看 ----
    def _count(self, b, o):
        """(備好的字數, 全部字數, 還要幾秒)"""
        have = total = 0
        eta = 0.0
        for kind in self.kinds(b):
            least = 1 if kind == ZH else segment.MIN_WORDS
            done = sum(n for k, n in zip(o.keys, o.words) if n >= least and self.rewriter.has(k, kind))
            whole = sum(n for n in o.words if n >= least)
            have, total = have + done, total + whole
            eta += (whole - done) * self.rewriter.rate[kind == ZH]
        return have, total, eta

    def status(self):
        """state：off 關著／work 在做／wait 等模型／done 都做完了／none 沒有可以做的書"""
        if not self.on:
            return {"state": "off", "books": {}}
        with self._lock:
            books = [(b, self._out.get(b["id"])) for b in self._wanted(self._list)]
        shares, left, now = {}, [], None
        for b, o in books:
            if not o or not o.total:
                continue
            have, total, eta = self._count(b, o)
            shares[b["id"]] = 100 if have >= total else min(99, int(100 * have / max(1, total)))
            if have < total:
                left.append((b, eta))
        if left:
            now = next((x for x in left if x[0]["id"] == self._now), left[0])
        state = "none" if not shares else "done" if not left else "work" if self.rewriter.engine.ready else "wait"
        out = {"state": state, "books": shares}
        if now:
            out.update(book_id=now[0]["id"], title=now[0]["title"], percent=shares[now[0]["id"]], eta_s=round(now[1]), more=len(left) - 1)
        return out

    def tell(self):
        s = self.status()
        if s != self._told:
            self._told = s
            self.hub.send("prep", **s)

    def busy(self):
        """還有事做：不自動結束、不讓電腦睡著。"""
        return self.on and self.rewriter.engine.state in BUSY_ENGINE and (self._told or {}).get("state") in ("work", "wait")


def _stamp(path):
    try:
        st = os.stat(path)
    except OSError:
        return ""
    return f"{st.st_size}-{st.st_mtime_ns}"
