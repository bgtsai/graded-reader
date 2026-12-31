"""人名表：每本書一份「原文的名字 → 譯文怎麼寫」，整本書才會用同一個寫法。

名字從三個地方來：加入書架後用大寫掃一遍（語言包有寫 names 的才掃，不用模型）、翻譯時請模型順便回報、使用者自己加。
提示詞一字不動：人名附在使用者訊息裡，所以做好的翻譯不會變成舊版本。使用者改了譯名，已經翻好的由程式直接換，不重翻。"""
import collections
import json
import re
import threading
import time
import traceback

from . import segment
from .db import dumps
from .epub import BadEpub
from .packs import aim
from .text import tr
from .words import answer_kind, zh_key

VERSION = 1            # 改掃法就加一，書架上的會重掃
LOOK_EVERY_S = 30
SEEN_MIN = 2           # 至少出現這麼多次才列
LIST_MAX = 400         # 最常出現的留這麼多個
TOGETHER = 0.8         # 兩個大寫字有這麼高的比例連在一起，才當成一個名字（New York）
NAME_MAX, SAID_MAX = 60, 60
ONE_NOTE = 40          # 一次最多附幾個

HAN = "\\u3040-\\u30ff\\u3400-\\u9fff\\uac00-\\ud7af"  # 假名、漢字、韓文
LETTER = rf"[^\W\d_{HAN}]"   # 拼音文字的一個字母：中文裡夾的 Harry 前後是中文，也算一個完整的字
TOKEN = re.compile(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*")
OPENERS = "\"“‘«„「『(（[:："
SAME_AS = re.compile(r"\s*(?:=|\uff1d|\u2192|:|\uff1a)\s*")
EDGE = " \t\"'“”‘’「」『』*`.,，。、[]()（）"


class BadName(ValueError):
    pass


def finder(word):
    """這個字的完整比對：Ron 不會找到 Ronald，中文與日文沒有空格就直接找。"""
    left = rf"(?<!{LETTER})" if re.match(LETTER, word) else ""
    right = rf"(?!{LETTER})" if re.search(LETTER + r"\Z", word) else ""
    return re.compile(left + re.escape(word).replace("’", "'").replace("'", "['’]") + right)


_finders = {}


def found(word, text):
    if word not in _finders:
        if len(_finders) > 5000:
            _finders.clear()
        _finders[word] = finder(word)
    return _finders[word].search(text)


def swap(text, old, new):
    """把 old 全部換成 new。new 裡面本來就有 old 的（哈利 → 哈利波特），已經是 new 的地方不動，不會變成哈利波特波特。"""
    if not old or old == new:
        return text
    found(old, "")
    one = lambda t: _finders[old].sub(lambda m: new, t)
    return new.join(map(one, text.split(new))) if old in new else one(text)


def bare(word, book):
    """去掉所有格與黏在前面的字：Harry's → Harry、l’Angleterre → Angleterre；O’Brien 不動。"""
    first, mark, rest = word.replace("’", "'").partition("'")
    if mark and first.lower() in book.elide:
        return bare(rest, book)
    return first if mark and rest[:1].islower() else word


def capitals(text, book):
    """句子中間的大寫字，照順序：[(字, 跟前一個只隔一個空格)]。句首的不知道是不是名字，用 None 隔開。"""
    out = []
    for a, b in segment.split(text, book):
        end = None
        for m in TOKEN.finditer(text, a, b):
            word, before = bare(m[0], book), text[a:m.start()].rstrip()
            start = not re.search(r"\w", before) or before[-1] in OPENERS
            good = word[:1].isupper() and len(word) > 1 and not word.isupper() and word not in book.names and word not in book.titles
            out.append((word if good else None, start, good and end is not None and text[end:m.start()] == " "))
            end = m.end() if good and word == m[0] else None  # Harry's Potter 不連
        out.append((None, True, False))
    return out


def scan(texts, book):
    """{名字: 出現幾次}，最常出現的在前。"""
    every, middle, low, pairs, runs = (collections.Counter() for _ in range(5))
    all_runs = []
    for text in texts:
        for m in TOKEN.finditer(text):
            if m[0][0].islower():
                low[bare(m[0], book)] += 1
        run = []
        for word, start, joined in [*capitals(text, book), (None, True, False)]:
            if word:
                every[word] += 1
                middle[word] += not start
                if joined and run:
                    pairs[run[-1], word] += 1
                    run.append(word)
                    continue
            if len(run) > 1:
                all_runs.append(tuple(run))
            run = [word] if word else []
    glue = {(a, b) for (a, b), n in pairs.items() if n >= SEEN_MIN and n >= TOGETHER * max(every[a], every[b])}
    whole = {}
    for run in all_runs:
        i = 0
        while i < len(run):
            j = i
            while j + 1 < len(run) and run[j:j + 2] in glue:
                j += 1
            if j > i:
                runs[" ".join(run[i:j + 1])] += 1
                whole.update(dict.fromkeys(run[i:j + 1]))
            i = j + 1
    out = {w: n for w, n in every.items() if w not in whole and n >= SEEN_MIN and low[w.lower()] < middle[w]}
    out.update({w: n for w, n in runs.items() if n >= SEEN_MIN})
    return dict(sorted(out.items(), key=lambda x: (-x[1], x[0]))[:LIST_MAX])


KEYS = {t: ("key", "level", "model", "prompt") for t in ("rewrite", "rewrite_bin")} | {"rewrite_own": ("key", "level", "model", "prompt", "person")}   # 改譯名要一起換的存檔


class Names:
    def __init__(self, db, books, dictionary, hub):
        self.db, self.books, self.dict, self.hub = db, books, dictionary, hub
        self.rewriter = self.prep = None       # 由外面接上
        self._lock = threading.RLock()
        self._tables, self._asked = {}, set()  # (書, tag) → {名字: 譯名}；問過模型的大寫字，同一個字不再問
        self._stop, self._look = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self._thread.start()

    def close(self):
        self._stop.set()
        self._look.set()
        if self._thread.is_alive():
            self._thread.join(10)

    def changed(self):
        self._look.set()

    # ---- 先掃 ----
    def _loop(self):
        while not self._stop.is_set():
            self._look.clear()
            for r in self.db.all("SELECT id FROM our_book WHERE on_shelf=1 ORDER BY COALESCE(read_at, added_at) DESC"):
                if self._stop.is_set():
                    return
                try:
                    self.ensure(r["id"])
                except Exception:  # noqa: BLE001 — 一本掃不了，別本照掃
                    if not self._stop.is_set():
                        traceback.print_exc()
            self._look.wait(LOOK_EVERY_S)

    def ensure(self, book_id):
        """這本還沒掃過（或檔案、語言變了）就掃。掃到的只加不減，使用者改過、拿掉的都留著。"""
        r = self.db.one("SELECT file_stamp, info FROM book WHERE id=?", (book_id,))
        if not r or json.loads(r["info"]).get("kind") != "text" or not self.books.looked(json.loads(r["info"])) or not self.books.speaks(book_id):
            return
        book = self.books.pair(book_id).book
        stamp = f"{VERSION}/{book.code}/{r['file_stamp']}"
        with self._lock:
            old = self.db.one("SELECT stamp FROM name_scan WHERE book_id=?", (book_id,))
            if old and old["stamp"] == stamp:
                return
            try:
                got = scan([t for _, t in self.prep.texts(book_id)], book) if book.names is not None else {}
            except (BadEpub, OSError, RecursionError):
                got = {}
            with self.db.tx():
                for name, n in got.items():
                    self.db.run("INSERT INTO name(book_id,name,seen) VALUES(?,?,?) ON CONFLICT(book_id,name) DO UPDATE SET seen=excluded.seen", (book_id, name, n))
                self.db.run("INSERT OR REPLACE INTO name_scan VALUES(?,?)", (book_id, stamp))

    # ---- 翻譯時用的 ----
    def _table(self, book_id, tag):
        with self._lock:
            if (book_id, tag) not in self._tables:
                self._tables[book_id, tag] = {r["name"]: r["said"] for r in self.db.all(
                    "SELECT n.name, s.said FROM name n JOIN name_said s ON s.book_id=n.book_id AND s.name=n.name AND s.tag=? WHERE n.book_id=? AND n.gone_at IS NULL"
                    " ORDER BY length(n.name) DESC, n.name", (tag, book_id))}
            return self._tables[book_id, tag]

    def of(self, book_id, sentences, pair):
        """這幾句用得到、寫法跟原文不同的：{名字: 譯名}，長的在前（Harry Potter 要比 Harry 先換）。"""
        if book_id is None or pair.same:
            return {}
        text = "\n".join(sentences)
        return dict([(n, s) for n, s in self._table(book_id, pair.tag).items() if s != n and found(n, text)][:ONE_NOTE])

    @staticmethod
    def note(table, pair):
        """附在使用者訊息裡的那一段。"""
        return (f"Names in these sentences, and how to write each one. Always write exactly these, never the {pair.book.name} spelling:\n"
                + "\n".join(f"{n} = {s}" for n, s in table.items())) if table else ""

    def unknown(self, book_id, sentences, pair):
        """這幾句裡表上沒有的大寫字：有的話就請模型順便回報。沒有大小寫的語言看不出來，一律問。"""
        if book_id is None or pair.same:
            return set()
        if pair.book.names is None:
            return {None}
        with self._lock:
            table, new = self._table(book_id, pair.tag), set()
            words = {w for one in table for w in one.split()} | {r["name"] for r in self.db.all("SELECT name FROM name WHERE book_id=? AND gone_at IS NOT NULL", (book_id,))}
            for s in sentences:
                new |= {(book_id, pair.tag, w) for w, start, _ in capitals(s, pair.book) if w and not start and w not in words}
            return new - self._asked

    def asked(self, words):
        """模型回答完了：同一個字不再問，不是名字的大寫字才不會每次都多寫一行。"""
        with self._lock:
            self._asked |= words

    @staticmethod
    def request(pair):
        return (f"\n\nAfter the last sentence, add one more line that starts with [0] and lists the {pair.book.name} names of people and places in these sentences, each with exactly what you wrote for it "
                "in the translation, like this: [0] name = what you wrote; name = what you wrote. If there are none, write [0] -")

    @staticmethod
    def fix(source, text, table):
        """譯文裡留著原文寫法的換成譯名。回傳 (譯文, 還少了哪一個譯名)。"""
        miss = False
        for name, said in table.items():
            if text and found(name, source):
                text = swap(text, name, said)
                miss |= said not in text
        return text, miss

    def learn(self, book_id, raw, done, pair):
        """模型回報的。只收對得上的：原文真的有這個名字、那一句的譯文真的這樣寫。使用者的、已經有的不動。
        回傳 {名字: (這次的寫法, 表上的寫法)}：好幾個模型同時碰到同一個新名字，後回報的要改成先到的。"""
        now, book, clash = time.time(), pair.book, {}
        with self._lock:
            table = self._table(book_id, pair.tag)
            gone = {r["name"] for r in self.db.all("SELECT name FROM name WHERE book_id=? AND gone_at IS NOT NULL", (book_id,))}
            for part in re.split(r"[;\uff1b\n]", raw):
                name, *rest = SAME_AS.split(part, maxsplit=1)
                name, said = name.strip(EDGE), rest[0].strip(EDGE) if rest else ""
                if pair.native.post == "zh-hant" and self.dict:
                    said = self.dict.traditional(said)
                if not name or not said or len(name) > NAME_MAX or len(said) > SAID_MAX or name in gone:
                    continue
                if name in table and table[name] == said:
                    continue
                if book.names is not None and (not name[0].isupper() or name in book.names or name in book.titles):
                    continue
                if not any(t and found(name, s) and said in t for s, t in done):
                    continue
                if name in table:
                    clash[name] = said, table[name]
                    continue
                seen = self.count(book_id, name)   # 也要在 tx() 外面，理由同 set()
                with self.db.tx():
                    self._add(book_id, name, seen)
                    self.db.run("INSERT OR IGNORE INTO name_said VALUES(?,?,?,?,0,?)", (book_id, name, pair.tag, said, now))
                self._tables.pop((book_id, pair.tag), None)
                table = self._table(book_id, pair.tag)
        return clash

    @staticmethod
    def swap(source, text, clash):
        """這一句的譯名換成表上的。原文真的有那個名字才換。"""
        for name, (was, said) in clash.items():
            if found(name, source):
                text = text.replace(was, said)
        return text

    def _add(self, book_id, name, seen=None):
        if not self.db.one("SELECT 1 FROM name WHERE book_id=? AND name=?", (book_id, name)):
            self.db.run("INSERT INTO name(book_id,name,seen) VALUES(?,?,?)", (book_id, name, self.count(book_id, name) if seen is None else seen))

    def count(self, book_id, name):
        found(name, "")
        return sum(len(_finders[name].findall(t)) for _, t in self.prep.texts(book_id))

    # ---- 使用者看的、改的 ----
    def _pair(self, book_id, tag=""):
        """翻成哪種語言的那一份：tag 是翻譯的代碼，空的＝自己的母語。"""
        pair = self.books.pair(book_id)
        if tag and not (isinstance(tag, str) and tag == aim(tag)[0] and pair.can(tag)):
            raise BadName(tr("沒有這種語言。"))
        return pair.to(tag) if tag else pair

    def langs(self, book_id):
        """這本書有哪幾種語言的譯名可以看：母語、現在用來打開的、已經有譯名的。"""
        pair, state = self.books.pair(book_id), self.books.state(book_id)
        used = [aim(k)[0] for k in (*(state.get("versions") or []), state.get("alone") or "") if k and pair.can(k)]
        had = [r["tag"] for r in self.db.all("SELECT DISTINCT tag FROM name_said WHERE book_id=? ORDER BY tag", (book_id,))]
        return [t for t in dict.fromkeys(["" if pair.same else pair.tag, *used, *had]) if t and pair.can(t)]

    def list(self, book_id, tag=""):
        langs = self.langs(book_id)
        if not langs:
            return {"names": [], "same": True, "langs": []}
        pair = self._pair(book_id, tag or langs[0])
        self.ensure(book_id)
        return {"same": False, "tag": pair.tag, "langs": [{"tag": t, "code": (n := pair.to(t).native).code, "own": n.own} for t in langs], "names": [{"name": r["name"], "said": r["said"] or "", "mine": bool(r["mine"]), "seen": r["seen"], "gone": r["gone_at"] is not None} for r in self.db.all(
            "SELECT n.*, s.said, s.mine FROM name n LEFT JOIN name_said s ON s.book_id=n.book_id AND s.name=n.name AND s.tag=? WHERE n.book_id=?"
            " ORDER BY n.gone_at IS NOT NULL, n.seen DESC, n.name", (pair.tag, book_id))]}

    def about(self, book_id, word):
        """查字卡片：點到的字是不是名字。點到 New York 的 York 也算。"""
        pair = self.books.pair(book_id)
        if pair.same:
            return None
        word = bare(word.strip(), pair.book)
        rows = [r for r in self.db.all("SELECT n.name, n.seen, s.said FROM name n LEFT JOIN name_said s ON s.book_id=n.book_id AND s.name=n.name AND s.tag=? WHERE n.book_id=? AND n.gone_at IS NULL AND instr(n.name, ?)",
                                       (pair.tag, book_id, word)) if word and found(word, r["name"])]
        best = min(rows, key=lambda r: (r["name"] != word, -r["seen"]), default=None)
        return {"name": best["name"], "said": best["said"] or ""} if best else None

    def _known(self, book_id, name):
        if not isinstance(name, str) or not self.db.one("SELECT 1 FROM name WHERE book_id=? AND name=?", (book_id, name)):
            raise BadName(tr("沒有這個名字。"))

    def add(self, book_id, name):
        name = segment.normal(name).strip(EDGE) if isinstance(name, str) else ""
        if not name or len(name) > NAME_MAX:
            raise BadName(tr("名字是空的，或太長了。"))
        seen = self.count(book_id, name)
        if not seen:
            raise BadName(tr("書裡找不到「{0}」，大小寫也要一樣。", name))
        self._add(book_id, name, seen)
        self.remove(book_id, name, back=True)
        return name

    def remove(self, book_id, name, back=False):
        """不是人名：以後不列、不用、也不再請模型回報。"""
        self._known(book_id, name)
        with self._lock:
            self.db.run("UPDATE name SET gone_at=? WHERE book_id=? AND name=?", (None if back else time.time(), book_id, name))
            self._tables.clear()

    def set(self, book_id, name, said, tag=""):
        """改譯名：以後照這個翻；已經翻好的現在就換掉。回傳 {n 換了幾處, change 復原用}。said 空的＝讓模型自己決定，翻好的不動。"""
        self._known(book_id, name)
        said = segment.normal(said) if isinstance(said, str) else ""
        if len(said) > SAID_MAX:
            raise BadName(tr("太長了，最多 {0} 個字。", SAID_MAX))
        pair = self._pair(book_id, tag)
        if pair.same:
            raise BadName(tr("這本書就是你的語言，不用翻譯。"))
        if not said:
            with self._lock:
                self.db.run("DELETE FROM name_said WHERE book_id=? AND name=? AND tag=?", (book_id, name, pair.tag))
                self._tables.clear()
            return {"n": 0, "change": None}
        texts = self.prep.texts(book_id)   # 要在 tx() 外面拿：拿的時候要用 prep 的鎖，prep 那邊握著鎖來讀資料庫，兩邊就互相等、整個程式不動

        def change():
            old = self.db.one("SELECT said, mine FROM name_said WHERE book_id=? AND name=? AND tag=?", (book_id, name, pair.tag))
            self._write(book_id, name, pair.tag, said, True)
            places = self._replace(book_id, name, pair, old["said"] if old else "", said, texts)
            self.db.run("DELETE FROM name_change WHERE book_id=? AND name=? AND tag=?", (book_id, name, pair.tag))
            return places, self.db.run("INSERT INTO name_change(book_id,name,tag,said,mine,at,places,person) VALUES(?,?,?,?,?,?,?,me())",
                                       (book_id, name, pair.tag, old["said"] if old else "", old["mine"] if old else 0, time.time(), dumps(places)))
        places, number = self._quiet(book_id, name, pair, change)
        self._tell(book_id, pair, places)
        return {"n": sum(len(p[-1]) for p in places), "change": number}

    def undo(self, book_id, number, tag=""):
        """復原最近一次改的；之後又重新翻過的那幾段不動。"""
        pair = self._pair(book_id, tag)
        c = self.db.one("SELECT * FROM name_change WHERE id=? AND book_id=? AND tag=?", (number, book_id, pair.tag)) if isinstance(number, int) else None
        if not c:
            raise BadName(tr("已經不能復原了。"))
        places = json.loads(c["places"])

        def back():
            if c["said"]:
                self._write(book_id, c["name"], pair.tag, c["said"], c["mine"])
            else:
                self.db.run("DELETE FROM name_said WHERE book_id=? AND name=? AND tag=?", (book_id, c["name"], pair.tag))
            for p in places:
                self._put(p, [(j, after, before) for j, before, after in p[-1]])
            self.db.run("DELETE FROM name_change WHERE id=?", (number,))
        self._quiet(book_id, c["name"], pair, back)
        self._tell(book_id, pair, places)
        return {"n": sum(len(p[-1]) for p in places), "change": None}

    def _write(self, book_id, name, tag, said, mine):
        self.db.run("INSERT OR REPLACE INTO name_said VALUES(?,?,?,?,?,?)", (book_id, name, tag, said, int(mine), time.time()))

    def _quiet(self, book_id, name, pair, change):
        """正在翻的那一批停下來重做，換的途中不會有舊的寫法存進來。"""
        keys = {k for k, t in self.prep.texts(book_id) if found(name, t)}

        def both():   # 先拿排程的鎖（hush）才拿自己的：排程握著鎖也會來問譯名，反過來拿就互相等
            with self._lock:
                with self.db.tx():
                    out = change()
                self._tables.clear()
                return out
        return self.rewriter.hush(keys, pair.tag, both)

    # 一處＝[表, 這一列的主鍵…, [[第幾句, 原本的, 換成的]…]]
    def _replace(self, book_id, name, pair, old, said, texts):
        places, forms = [], [f for f in dict.fromkeys([old, name]) if f and f != said]

        def new(text):
            for f in forms:
                text = swap(text, f, said)
            return text
        paras = {k: segment.sentences(t, pair.book) for k, t in texts if found(name, t)}
        for table, names in KEYS.items():
            for k, sents in paras.items():
                for r in self.db.all(f"SELECT * FROM {table} WHERE key=? AND (level=? OR level GLOB ?)", (k, pair.tag, f"{pair.tag}@*")):
                    out = json.loads(r["out"])
                    places.append([table, *(r[n] for n in names), [[j, t, new(t)] for j, (s, t) in enumerate(zip(sents, out)) if t and found(name, s) and new(t) != t]])
        kinds, keys = {n: answer_kind(n, pair.native) for n in ("zh", "sense")}, set()
        for s in {s for sents in paras.values() for s in sents if found(name, s)}:
            keys.add((kinds["zh"], zh_key(s, pair.book)))
        for r in self.db.all("SELECT sentence, shown, zh_key, sense_key FROM click WHERE book_id=?", (book_id,)):  # 單詞本的句子可能不是照我們切的
            if found(name, r["sentence"]):
                keys.add((kinds["zh"], r["zh_key"]))
            if found(name, r["shown"]):
                keys.add((kinds["sense"], r["sense_key"]))
        for kind, key in sorted(keys):
            for r in self.db.all("SELECT kind, out FROM answer WHERE key=? AND (kind=? OR kind GLOB ?)", (key, kind, f"{kind}@*")):   # 大家的，和各人自己的
                text = json.loads(r["out"])["zh"]
                if text and new(text) != text:
                    places.append(["answer", r["kind"], key, [[0, text, new(text)]]])
        places = [p for p in places if p[-1]]
        for p in places:
            self._put(p, p[-1])
        return places

    def _put(self, place, changes):
        """changes＝[(第幾句, 應該是這樣, 換成)]；已經不是那樣的（重新翻過）不動。"""
        table, *key, _ = place
        where = "kind=? AND key=?" if table == "answer" else " AND ".join(f"{n}=?" for n in KEYS[table])
        r = self.db.one(f"SELECT out FROM {table} WHERE {where}", key)
        if not r:
            return
        out = json.loads(r["out"])
        for j, was, new in changes:
            if table == "answer":
                out["zh"] = new if out["zh"] == was else out["zh"]
            elif j < len(out) and out[j] == was:
                out[j] = new
        self.db.run(f"UPDATE {table} SET out=? WHERE {where}", (dumps(out), *key))

    def _tell(self, book_id, pair, places):
        """開著的書、單詞本跟著換。"""
        keys = list(dict.fromkeys(p[1] for p in places if p[0] in ("rewrite", "rewrite_own")))
        if keys:
            self.hub.send("renamed", book_id=book_id, level=pair.tag, keys=keys)
        if any(p[0] == "answer" for p in places):
            self.hub.send("answer", what="zh", key="")
