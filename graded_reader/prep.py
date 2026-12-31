"""背景處理：眼前要用的都備好之後，把整本書接著改寫、翻完。頁面沒開也做，所以段落由這裡自己從 EPUB 切。

順序：用〔往前〕〔往後〕排過的書在前，其他照最近讀的；書裡從目前位置往後到這一章結束，再補這一章前面，接著後面各章，最後是前面各章（近的先）。
每次挑工作都重新算，使用者跳到別處就跟著換。真正送給模型、存檔、讓路都在 rewrite.py。"""
import json
import os
import threading
import time
import traceback

from . import paras, prompts, segment, who
from .books import NotFound
from .packs import aim, mixed, rewritten, translated
from .rewrite import Plan
from .settings import sides_of
from .text import tr

FINISHED = 0.99      # 讀到這裡就當成讀完了
LOOK_EVERY_S = 30    # 多久重看一次書架；有變動時會馬上叫醒
CHUNK_SHARE = 2      # 一次挑出一批的幾倍，實際送多少由 rewrite.py 決定
BUSY_ENGINE = ("ready", "loading", "warming")
MODES = ("auto", "pick", "off")  # 自動（跟著使用者讀的樣子）／自己選哪幾種／不要
# 暫停分兩種，〔接續之前〕才分得出來：SELF＝使用者單獨按了這本的〔暫停〕；ALL＝全部暫停時只叫別本開始，這本跟著停住
SELF, ALL = "self", "all"


class BadChoice(ValueError):
    pass


class BookPlan(Plan):
    """整本書裡的一小段，樣子跟頁面送來的一樣。"""
    def __init__(self, book, items, chunk, kind, level):  # noqa: super 的檢查是給頁面用的
        self.pair = book["pair"]
        self.client, self.level, self.show, self.before, self.at = "", level, [kind], "", 0.0
        self.book_id, self.title, self.person = book["id"], book["title"], book["person"]
        self.paras = [{"key": k, "text": segment.normal(t), "sents": segment.sentences(t, self.pair.book), "words": n, "chapter": ""} for k, n, t in items]
        self.pages, self.kind = [chunk], kind

    def order(self, s):
        return [("book", self.kind, i) for i in self.pages[0] if self.worth(i, self.kind)]


class Outline:
    """一本書的全部段落。"""
    def __init__(self, path, pair):
        self.stamp, self.pair = (_stamp(path), pair), pair
        self.texts, self.keys, self.words, self.sections = [], [], [], []
        for sec in paras.of_book(path):
            a = len(self.texts)
            for t in sec:
                self.texts.append(t)
                self.keys.append(segment.key_of(t, pair.book))
                self.words.append(segment.words(t, pair.book))
            if len(self.texts) > a:
                self.sections.append((a, len(self.texts)))
        self.total = sum(self.words)
        self.known, self._shares, self._mine = set(), {}, {}   # known：哪些人的看過存檔了
        self.gone = {}  # 刪掉、還能復原的：{(人, 難度): 幾個字}

    def forget(self):
        self._shares.clear()
        self._mine.clear()

    def share(self, kind, rewriter, person):
        """這一種對這個人來說做好幾個字、全部幾個字。"""
        have = rewriter.count(kind, self.pair, person)
        got = self._shares.get((person, kind))
        if not got or got[0] != have:  # 沒有新做好的就不用重算
            least = 1 if translated(kind) else segment.MIN_WORDS
            worth = [(k, n) for k, n in zip(self.keys, self.words) if n >= least]
            got = self._shares[person, kind] = (have, sum(n for k, n in worth if rewriter.has(k, kind, self.pair, person)), sum(n for _, n in worth))
        return got[1:]

    def mine(self, kind, rewriter, person):
        """自己那一份有幾段：[只有自己看得到的, 刪掉還能復原的, 換成大家共用還能換回來的]。"""
        sign = rewriter.count(kind, self.pair, person)[1], rewriter.owned
        got = self._mine.get((person, kind))
        if not got or got[0] != sign:
            every = set(self.keys)
            got = self._mine[person, kind] = sign, [len(every & x) for x in rewriter.store.owned(kind, person)]
        return got[1]

    def look_bin(self, store, kinds, person):
        for kind in kinds:
            gone = store.dropped(self.keys, kind, person)
            self.gone[person, kind] = sum(n for k, n in zip(self.keys, self.words) if k in gone)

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
        self._now = {}             # 哪一條線正在做哪本書
        self._chapters = {}        # (書, 種類, 章) → 哪個模型在做：一章只用同一個模型，文筆才不會忽然變
        self.lent = False          # 這台的模型借給主機用了（hand.py）：自己的書先不處理
        self._jump = None          # 剛排到最前面的書：手上是別本就停下來換它
        self._told, self._tell, self._n = {}, threading.Lock(), 0   # _told：每個人上次聽到的
        self._turn = {}            # 每個人上次輪到是第幾次：好幾個人都有書要做時輪流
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

    def recount(self):
        """哪些算做好了整個重算過（改了提示詞）。rewrite.py 拿著鎖呼叫，所以只清掉快取。"""
        with self._lock:
            for o in self._out.values():
                o.forget()
        self.changed()

    def seconds(self, keys, kind):
        """書架上的書有這些段落的，全部重做要幾秒。(字數, 秒數)"""
        with self._lock:
            size = {k: n for o in self._out.values() for k, n in zip(o.keys, o.words)}
        words = sum(size.get(k, 0) for k in keys)
        return words, round(words * self.rewriter.rate[translated(kind)])

    def sizes(self, book_id):
        """這本書每一段的 (身分, 字數)。"""
        with self._lock:
            o = self._out.get(book_id)
        o = o or Outline(self.books.file(book_id), self.books.pair(book_id))
        return list(zip(o.keys, o.words))

    def reading(self):
        """現在這個人書架上的書有哪些段落。"""
        me = who.me()
        with self._lock:
            return {k for b in self._list if b["person"] == me and b["id"] in self._out for k in self._out[b["id"]].keys}

    def texts(self, book_id):
        """這本書每一段的 (身分, 內文)。"""
        with self._lock:
            o = self._out.get(book_id)
        o = o or Outline(self.books.file(book_id), self.books.pair(book_id))
        return [(k, segment.normal(t)) for k, t in zip(o.keys, o.texts)]

    @property
    def on(self):
        """現在這個人的書要不要做。每個人自己開關，停的只有自己的書。"""
        return self.settings.get("prep") and not self.lent

    @property
    def any_on(self):
        return any(self._as(p, lambda: self.on) for p in self.people())

    def people(self):
        return who.everyone(self.db)

    @staticmethod
    def _as(person, fn):
        with who.acting(person):
            return fn()

    # ---- 有哪些書 ----
    def _books(self):
        """每個人書架上的書，一個人一段；同一本在兩個人的書架上就有兩筆。"""
        return [b for p in self.people() for b in self._as(p, self._mine)]

    def _own(self):
        me = who.me()
        return [b for b in self._books() if b["person"] == me]

    def _mine(self):
        self.books.seed_all()
        rows = self.db.all(
            "SELECT b.id, b.title, b.info, b.read_at, p.value AS position, l.value AS level, a.value AS at_key, c.value AS choice, h.value AS hold, f.value AS first, v.value AS view, g.value AS lang, w.value AS versions, x.value AS sides, y.value AS alone FROM my_book b"
            " LEFT JOIN my_state p ON p.book_id=b.id AND p.key='position' LEFT JOIN my_state l ON l.book_id=b.id AND l.key='level'"
            " LEFT JOIN my_state x ON x.book_id=b.id AND x.key='sides' LEFT JOIN my_state y ON y.book_id=b.id AND y.key='alone' LEFT JOIN my_state w ON w.book_id=b.id AND w.key='versions' LEFT JOIN my_state a ON a.book_id=b.id AND a.key='prep_at' LEFT JOIN my_state c ON c.book_id=b.id AND c.key='prep' LEFT JOIN my_state h ON h.book_id=b.id AND h.key='prep_hold' LEFT JOIN my_state f ON f.book_id=b.id AND f.key='prep_first' LEFT JOIN my_state v ON v.book_id=b.id AND v.key='view' LEFT JOIN my_state g ON g.book_id=b.id AND g.key='lang'"
            " WHERE b.on_shelf=1 ORDER BY b.read_at IS NULL, b.read_at DESC, b.added_at DESC, b.id DESC")
        out, values = [], self.settings.all()
        for r in rows:
            info = json.loads(r["info"])
            code = self.books.packs.language(info, json.loads(r["lang"]) if r["lang"] else None)
            if info.get("kind") != "text" or not code:
                continue
            pair = self.books.packs.pair(code)
            position, grade = json.loads(r["position"]) if r["position"] else None, self.books.grade_of(r)
            fraction = (position or {}).get("fraction") or 0
            level = self.books.level_of(r) or self.books.packs.level(pair.book)
            two = self.books.versions(pair, level, json.loads(r["versions"]) if r["versions"] else None)
            view, own = json.loads(r["view"]) if r["view"] else "", {k: json.loads(r[k]) if r[k] else None for k in ("sides", "alone")}
            alone, sides = self.books.alone(pair, two, level, values, own["alone"], view), own["sides"] or sides_of(values, code)
            out.append({"person": who.me(), "two": two, "alone": alone, "sides": sides, "id": r["id"], "title": r["title"], "looked": self.books.looked(info), "read": r["read_at"] is not None, "fraction": fraction, "done": fraction >= FINISHED,
                        "key": json.loads(r["at_key"]) if r["at_key"] else "", "level": level, "pair": pair, "grade": grade["level"] if grade else "",
                        "choice": json.loads(r["choice"]) if r["choice"] else {}, "hold": json.loads(r["hold"]) if r["hold"] else "", "first": json.loads(r["first"]) if r["first"] else 0, "view": view, "compare": values["mode"] == "compare"})
        return sorted(out, key=lambda b: -b["first"])  # 沒排過的都是 0，順序不變

    @staticmethod
    def plain(book):
        """原文已經是想看的難度、或更簡單：不用改寫。使用者要的話，自己選那一級就照做。頁面那邊是 web/plain.js。"""
        levels = book["pair"].levels
        return (rewritten(book["two"][0]) or rewritten(book["alone"])) and book["grade"] in levels and levels.index(book["grade"]) <= levels.index(book["level"])

    def _wanted(self, books):
        """照順序，要做的書。還沒用內文核對過語言的先等一下，不然會照錯的語言做。"""
        on = {p: self._as(p, lambda: self.on) for p in {b["person"] for b in books}}
        books = [b for b in books if on[b["person"]]]
        return [b for b in books if b["looked"] and not b["hold"] and self.kinds(b) and (not b["done"] or self.mode(b) == "pick")]

    def mode(self, book):
        """這本書要怎麼準備。外部 API 要錢：只有用外部 API 時親手選的才算數。"""
        c = book["choice"]
        if self.rewriter.costs(book["person"]) and not c.get("paid"):
            return "off"
        return c.get("mode", "auto")

    def choose(self, book_id, mode, kinds):
        """使用者在書架上決定這本書要處理什麼。"""
        pair = self.books.pair(book_id)
        if mode not in MODES or not isinstance(kinds, list) or not all(pair.can(k) for k in kinds) or (mode == "pick" and not kinds):
            raise BadChoice(tr("要處理什麼不對"))
        self._choose(book_id, mode, kinds)
        self._again()

    def _choose(self, book_id, mode, kinds):
        order = self.books.pair(book_id).work    # 照由簡到難，不照點的先後；別種語言的接在後面
        kinds = [*(k for k in order if k in kinds), *dict.fromkeys(k for k in kinds if k not in order)]
        self.books.set_state(book_id, {"prep": {"mode": mode, "kinds": kinds, "paid": self.rewriter.costs()}})

    def drop(self, book_id, kind, back=False):
        """刪掉這本書做好的（和做到一半的）某一種；back＝復原。刪的那一種也不再準備，不然馬上又重做。"""
        b, keys = next((b for b in self._own() if b["id"] == book_id), None), [k for k, _ in self.sizes(book_id)]
        if not b or not b["pair"].can(kind):
            raise BadChoice(tr("沒有這一種。"))
        if not back and kind in self.kinds(b):  # 先改要做什麼，正在做的那批才不會再被挑出來
            rest = [k for k in self.kinds(b) if k != kind]
            self._choose(book_id, "pick" if rest else "off", rest)
            with self._lock:
                self._list = self._books()
        # 做好的全家共用：別人也在看這本就留著，只收起自己的那一份
        others = not back and self.db.one("SELECT 1 FROM person_book WHERE book_id=? AND person<>me() AND on_shelf=1 AND person IN (SELECT id FROM person WHERE gone_at IS NULL)", (book_id,))
        self.rewriter.drop(keys, kind, b["pair"], back, shared=not others)
        self._binned(kind)
        if others:
            self._remade(book_id, kind, keys)

    def own(self, book_id, kind, do):
        """只有自己看得到的那一份：drop 刪掉、restore 復原、share 換成大家共用、unshare 換回來。"""
        b, texts = next((b for b in self._own() if b["id"] == book_id), None), dict(self.texts(book_id))
        if not b or not b["pair"].can(kind):
            raise BadChoice(tr("沒有這一種。"))
        if do in ("share", "unshare"):
            if who.me() != who.FIRST:
                raise BadChoice(tr("只有主人可以換成大家共用。"))
            keys = self.rewriter.share(texts, kind, b["pair"], back=do == "unshare")
            if kind == b["pair"].tag and self.rewriter.on_chinese:  # 整句卡片、單詞本用同一份
                for k, r in self.rewriter.store.get(keys, kind, own=0).items():
                    self.rewriter.on_chinese(segment.sentences(texts[k], b["pair"].book), r["out"], r["model"], r["prompt"], b["pair"])
        else:
            keys = self.rewriter.store.owned(kind, who.me())[do == "restore"] & texts.keys()
            if do == "drop" and kind in self.kinds(b) and keys - self.rewriter.store.made(kind):
                return self.drop(book_id, kind)   # 沒有大家共用的可以看：跟〔刪掉〕一樣，這一種也不再準備，不然馬上又重做
            self.rewriter.drop(keys, kind, b["pair"], back=do == "restore", shared=False)
        self._binned(kind)
        self._remade(book_id, kind, keys, everyone="share" in do)

    def _binned(self, kind):
        with self._lock:
            outlines = list(self._out.values())
        for o in outlines:  # 別本可能有一樣的段落
            for person in o.known:
                o.look_bin(self.rewriter.store, [kind], person)
            o.forget()
        self._again()

    def _remade(self, book_id, kind, keys, everyone=False):
        """開著的書換成現在該看的那一份。"""
        if keys:
            self.hub.send("remade", person=None if everyone else who.me(), book_id=book_id, level=kind, keys=list(dict.fromkeys(keys)))

    def _again(self):
        with self._lock:
            self._list = self._books()
        self.changed()
        self.tell()

    def run(self, book_id, on):
        """書架上一本書的〔開始〕〔暫停〕。暫停只是停住，選了哪幾種、做好的都留著。"""
        books = self._own()
        b = next((b for b in books if b["id"] == book_id), None)
        if not b:
            raise BadChoice(tr("這本書不能處理。"))
        if not on:
            self.books.set_state(book_id, {"prep_hold": SELF})
            return self._again()
        enough = tr("原文大約是 {0}，不用改寫。要改寫就按左邊的設定，把那一級打開。", b["grade"])
        if self.mode(b) == "off":
            if self.rewriter.costs():
                raise BadChoice(tr("用外部 API 要花錢，先選要處理哪幾種。"))
            self._choose(book_id, "auto", [])
        elif b["done"] and self.mode(b) == "auto":  # 讀完的平常不做，使用者按了就是要
            kinds = self.kinds(b) or ([] if self.plain(b) else [b["two"][0]])
            if not kinds:
                raise BadChoice(enough)
            self._choose(book_id, "pick", kinds)
        elif not self.kinds(b):
            if self.plain(b):
                raise BadChoice(enough)
            # 這本看原文，自動算出來是什麼都不用做，使用者按了就是要
            self._choose(book_id, "pick", [b["two"][0]])
        self.books.set_state(book_id, {"prep_hold": ""})
        if not self.on:  # 全部暫停著，只有這一本要開始：其他的記下來一起停住
            for other in books:
                if other["id"] != book_id and not other["hold"]:
                    self.books.set_state(other["id"], {"prep_hold": ALL})
            self.settings.update({"prep": True})
        return self._again()

    def move(self, book_id, to):
        """改成排第幾：正在做的是第 0 本，換到第 0 本就馬上做；中間的各退（或各進）一格。
        排過的位置（和它前面每一本的）記在書上，之後讀別本不會打亂；一本做完就忘掉它的。"""
        line = [b["id"] for b, _ in self._line()]
        if not self.on or book_id not in line:
            raise BadChoice(tr("這本現在沒有在排隊。"))
        at, to = line.index(book_id), max(0, min(len(line) - 1, to))  # 拖的時候前面那本剛好做完，就排到最後
        if at == to:
            return
        top, last = line[0], max(at, to)
        line.insert(to, line.pop(at))
        most = max(time.time(), max(b["first"] for b in self._own())) + 1  # 電腦的時鐘往回調過也要排得到前面
        with self._lock:  # 順序跟「換它」要一起改，中間被挑走工作的話會挑到別本
            for n, i in enumerate(line[:last + 1]):
                self.books.set_state(i, {"prep_first": most + last - n})
            self._list = self._books()
            if line[0] != top:
                self._now, self._jump = {None: (who.me(), line[0])}, (who.me(), line[0])
        self.rewriter.wake()
        self.changed()
        self.tell()

    def run_all(self, do):
        """stop 全部暫停／resume 接續之前／start 全部開始。設成不要準備的書都不會被打開。"""
        if do == "resume" and not self.on:
            clear = ()  # 停住之前在跑的就是沒有記號的那幾本
        else:
            clear = {"stop": (), "resume": (ALL,), "start": (ALL, SELF)}[do]
        for b in self._own():
            if b["hold"] and b["hold"] in clear:
                self.books.set_state(b["id"], {"prep_hold": ""})
        self.settings.update({"prep": do != "stop"})
        self._again()

    def kinds(self, book):
        mode = self.mode(book)
        if mode != "auto":
            return [k for k in book["choice"]["kinds"] if book["pair"].can(k)] if mode == "pick" else []
        first, second = book["two"]
        kinds = [] if book["compare"] or book["alone"] in ("original", first, second) else [book["alone"]]    # 單頁看的跟左右兩頁都不一樣
        seen = {*book["sides"], *([] if book["compare"] else [("simple", "zh")[book["two"].index(book["alone"])]] if book["alone"] in book["two"] else [])}
        if "simple" in seen or book["view"] == "rewrite" and rewritten(first):
            kinds += [first] if book["view"] != "original" else []
        if second and "zh" in seen:
            kinds.append(second)
        if self.plain(book) or book["view"] == "original":  # 翻譯跟原文多難沒有關係，看得到就做
            kinds = [k for k in kinds if not rewritten(k)]
        return list(dict.fromkeys(x for k in kinds for x in (book["pair"].needs(k), k) if x))

    def every(self, book):
        """這本書書架上要數的每一份：自己母語的那幾種，加上現在看的兩份、同一種語言的其他難度、親手選過的。"""
        pair = book["pair"]
        more = [k for one in (*book["two"], book["alone"]) for k in (pair.family(one) if mixed(one) or translated(one) else [])]
        return list(dict.fromkeys([*pair.work, *more, *(k for k in book["choice"].get("kinds", []) if pair.can(k))]))

    def counted(self, book_id):
        """這本書做了多少有在數的每一份（自己書架上的）。"""
        return next((self.every(b) for b in self._own() if b["id"] == book_id), [])

    def _loop(self):
        while not self._stop:
            self._look.clear()
            try:
                self._scan()
            except Exception:  # noqa: BLE001 — 一本壞掉的書不能讓背景處理整個停掉
                traceback.print_exc()
            self._look.wait(LOOK_EVERY_S)

    def _scan(self):
        with self._lock:  # 讀跟記要一起：中間剛好有人排了順序，會被這裡讀到的舊順序蓋掉
            books = self._list = self._books()
            for gone in self._out.keys() - {b["id"] for b in books}:
                del self._out[gone]
        wanted = self._wanted(books)
        # 不用準備的也要切好段落，書架上才寫得出各種做了多少
        for b in wanted + [b for b in books if b not in wanted]:
            if self._stop:
                return
            path = self.books._file(b["id"])
            stamp = (_stamp(path), b["pair"])
            old = self._out.get(b["id"])
            if stamp[0] and not (old and old.stamp == stamp) and self._bad.get(b["id"]) != stamp:
                try:
                    old = Outline(path, b["pair"])
                except Exception as e:  # noqa: BLE001
                    print(f"背景處理讀不了《{b['title']}》：{type(e).__name__}: {e}", flush=True)
                    self._bad[b["id"]] = stamp
                    continue
                with self._lock:
                    self._out[b["id"]] = old
            if old and b["person"] not in old.known:
                if not old.known:
                    self.rewriter.know(old.keys, self.every(b), old.pair)  # 之後新做好的 rewrite.py 自己會記
                old.look_bin(self.rewriter.store, self.every(b), b["person"])
                old.known.add(b["person"])
            if b["first"] and not b["hold"] and old and self._count(b, old)[0] >= self._count(b, old)[1]:
                self._as(b["person"], lambda b=b: self.books.set_state(b["id"], {"prep_first": None}))
            self.rewriter.wake()
        self.tell()

    def place(self, book_id, key):
        """頁面說現在看到這一段。"""
        with self._lock:
            b = next((b for b in self._list if (b["person"], b["id"]) == (who.me(), book_id)), None)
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
    def job(self, lane=None):
        """lane＝哪個模型來問的。"""
        was = self._now.pop(lane, None) or self._now.pop(None, None)
        for gone in self._now.keys() - {None, *self.rewriter.lanes}:
            del self._now[gone]
        with self._lock:
            first, self._jump = (self._jump or (None,))[0], None
            books = [(b, self._out.get(b["id"])) for b in self._wanted(self._list) if not lane or self.rewriter.serves(lane, b["person"]) and (not lane.engine.outside or b["choice"].get("paid"))]
            books.sort(key=lambda x: (x[0]["person"] != first, self._turn.get(x[0]["person"], 0)))   # 剛排到最前面的先，再來是最久沒輪到的人；同一個人的順序不變
        for b, o in books:
            if not o or o.pair is not b["pair"]:  # 剛換了語言，段落還沒重切
                continue
            plan = self._next(b, o, lane)
            job = plan and self.rewriter._pick(plan, lane)
            if job:
                self._now[lane] = b["person"], b["id"]
                self._turn[b["person"]] = max(self._turn.values(), default=0) + 1
                if lane:
                    self._chapters[plan.chapter] = lane.engine.model
                if was != self._now[lane]:
                    self.changed()  # 換一本了：書架上馬上寫對，不等下一段做完。這裡拿著鎖，不能直接 tell()
                return job
        return None

    def _taken(self, chapter, lane):
        """這一章有另一個模型在做，而且它還在。"""
        by = self._chapters.get(chapter)
        return lane is not None and by not in (None, lane.engine.model) and any(x.engine.ready and x.engine.model == by for x in self.rewriter.lanes if x is not lane)

    def _next(self, b, o, lane=None):
        kinds, size = self.kinds(b), self.settings.get("batch_words") * CHUNK_SHARE
        for a, z in o.ranges(o.index(b["key"], b["fraction"])):
            first, sec = {}, next(s for s, e in o.sections if s <= a < e)
            for kind in kinds:
                if self._taken((b["id"], kind, sec), lane):
                    continue
                i = next((i for i in range(a, z) if self._todo(o, i, kind, lane, b["person"])), None)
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
            while start > sec and before < prompts.CONTEXT_WORDS:
                start -= 1
                before += o.words[start]
            items = [(o.keys[j], o.words[j], o.texts[j]) for j in range(start, chunk[-1] + 1)]
            plan = BookPlan(b, items, [j - start for j in chunk], kind, b["level"])
            plan.chapter = b["id"], kind, sec
            return plan
        return None

    def _todo(self, o, i, kind, lane, person):
        return o.words[i] >= (1 if translated(kind) else segment.MIN_WORDS) and self.rewriter.lacks(o.keys[i], kind, o.pair, lane, person)

    def jumping(self, plan):
        """使用者要別本先做。"""
        with self._lock:
            return bool(self._jump) and self._jump != (plan.person, plan.book_id)

    def still(self, plan):
        """正在做的這一段還要不要。"""
        with self._lock:
            b = next((b for b in self._wanted(self._list) if (b["person"], b["id"]) == (plan.person, plan.book_id)), None)
        return b is not None and plan.kind in self.kinds(b)

    # ---- 給畫面看 ----
    def _count(self, b, o):
        """(備好的字數, 全部字數, 還要幾秒)"""
        have = total = 0
        eta = 0.0
        for kind in self.kinds(b):
            done, whole = o.share(kind, self.rewriter, b["person"])
            have, total = have + done, total + whole
            eta += (whole - done) * self.rewriter.rate[translated(kind)]
        return have, total, eta

    def _line(self):
        """自己還沒做完的，照順序：[(書, 還要幾秒)]，第一個是正在做的（沒有在做就是下一個要做的）。"""
        me = who.me()
        with self._lock:
            books, now = [(b, self._out.get(b["id"])) for b in self._wanted(self._list) if b["person"] == me], set(self._now.values())
        left = []
        for b, o in books:
            if o and o.total:
                have, total, eta = self._count(b, o)
                if have < total:
                    left.append((b, eta))
        return sorted(left, key=lambda x: (me, x[0]["id"]) not in now)

    def status(self):
        """state：off 關著／work 在做／wait 等模型／done 都做完了／none 沒有可以做的書"""
        me = who.me()
        with self._lock:
            known = [(b, self._out.get(b["id"])) for b in self._list if b["person"] == me]
        # 書架上每一本各種做了多少：{書號: {mode, kinds 要做的, share {難度: [做好的字數, 全部字數]}}}
        detail = {b["id"]: {"mode": self.mode(b), "kinds": self.kinds(b), "two": b["two"], "alone": b["alone"], "sides": b["sides"], "level": b["level"], "grade": b["grade"], "plain": self.plain(b), "view": b["view"], "hold": b["hold"], "finished": b["done"] and self.mode(b) == "auto", "share": {k: o.share(k, self.rewriter, me) for k in self.every(b)}, "gone": {k: n for (p, k), n in o.gone.items() if n and p == me},
                                "mine": {k: n for k in self.every(b) if any(n := o.mine(k, self.rewriter, me))}} for b, o in known if o and me in o.known and o.total}
        more = {"detail": detail, "rate": {"simple": round(self.rewriter.rate[False], 4), "zh": round(self.rewriter.rate[True], 4)}}
        if not self.on:
            return {"state": "off", "books": {}, **more}
        with self._lock:
            books = [(b, self._out.get(b["id"])) for b in self._wanted(self._list) if b["person"] == me]
        shares, left = {}, self._line()
        for b, o in books:
            if not o or not o.total:
                continue
            have, total, _ = self._count(b, o)
            shares[b["id"]] = 100 if have >= total else min(99, int(100 * have / max(1, total)))
        state = "none" if not shares else "done" if not left else "work" if self.rewriter.ready else "wait"
        out = {"state": state, "books": shares, **more}
        if left:
            b, eta = left[0]
            out.update(book_id=b["id"], title=b["title"], percent=shares.get(b["id"], 0), eta_s=round(eta), more=len(left) - 1, queue={x["id"]: n for n, (x, _) in enumerate(left) if n},
                       next={"book_id": left[1][0]["id"], "title": left[1][0]["title"], "eta_s": round(left[1][1])} if len(left) > 1 else None)
        return out

    def tell(self):
        """有變就推給頁面，每個人只聽到自己的；回傳自己現在的狀態。n＝第幾次變：請求的回應可能比後來推的還晚到，頁面看 n 才知道哪個是新的。"""
        with self._tell:  # 兩條執行緒同時講時，後講的一定要是後算的，不然畫面會停在舊的
            me = who.me()
            for person in dict.fromkeys([*self.people(), me]):
                s = self._as(person, self.status)
                if s != self._told.get(person):
                    self._told[person] = s
                    self._n += 1
                    self.hub.send("prep", person=person, **s, n=self._n)
            return {**self._told[me], "n": self._n}

    def busy(self):
        """還有事做：不自動結束、不讓電腦睡著。"""
        return self.any_on and (any(self.rewriter.ready_for(p) for p in self.people()) or self.rewriter.source.state in BUSY_ENGINE) and any(s.get("state") in ("work", "wait") for s in list(self._told.values()))


def _stamp(path):
    try:
        st = os.stat(path)
    except OSError:
        return ""
    return f"{st.st_size}-{st.st_mtime_ns}"
