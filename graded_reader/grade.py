"""原文大概是哪一級（A2～C1）。估計值：看用字多難（95% 的字落在常用排名的哪裡）和句子多長，不用模型。

詞頻：英文用詞典的（同一個字的變化形算在一起），別的語言用語言包的 common.txt（ranks.py）；語言包沒有附的不寫。界線在語言包的 grade，都拿公版書對過：
英文 Burgess 的兒童故事 B1、愛麗絲與一般推理小說 B2、Emma 與白鯨記 C1；法文 Ségur 的童書 B1、凡爾納 B2、包法利夫人 C1；日文 手袋を買いに N3、坊っちゃん N2、羅生門 N1；中文 呼蘭河傳 B2、朱自清的散文 C1。
書架上的書先算，再算全部書籍；一次一本，算完休息，不搶使用者在用的。"""
import collections
import json
import math
import re
import threading
import time
import traceback

from . import paras, segment
from .calibre import LibraryError
from .epub import BadEpub, Epub

VERSION = 1              # 算法變了就加一，全部重算
SAMPLE_WORDS = 30_000    # 一本看這麼多字就夠穩，不用整本
LEAST_WORDS = 800        # 太短的看不準，不寫
SKIP_SHARE = 0.1         # 前面一成多半是目錄、版權頁
COVER = 0.95             # 看懂 95% 的字大致就讀得下去
REST = 2                 # 算一本花幾秒，就休息幾倍的時間
LOOK_EVERY_S = 60
MARK = " @"              # 檔案版本後面接的是用哪一個語言包算的；英文最早，不接。語言改了就會重算
WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")


def level(score, book):
    """界線在語言包的 grade：edges 是級與級的交界，ends 是刻度表的兩頭（再簡單、再難都停在那裡）。"""
    return None if score is None else next((name for edge, name in zip(book.grade["edges"], book.levels) if score < edge), book.levels[-1])


def place(score, book):
    """給畫面的刻度表：哪一級，以及落在哪一點（0～級數，每一級占 1 格，整數是交界）。"""
    if score is None:
        return None
    name, stops = level(score, book), book.grade["stops"]
    i = book.levels.index(name)
    part = (score - stops[i]) / (stops[i + 1] - stops[i])
    return {"level": name, "levels": book.levels, "at": round(i + min(max(part, 0), 0.99), 2)}


def score(texts, rank, book):
    """texts＝段落；rank(字)＝常用排名，不認得是 None。字太少回傳 None。"""
    find = book.freq.words if book.freq else WORD.findall
    count, capital, sentences = collections.Counter(), collections.Counter(), 0
    for t in texts:
        for a, b in segment.split(t, book):
            found = find(t[a:b])
            sentences += bool(found)
            for i, w in enumerate(found):
                count[w.lower()] += 1
                capital[w.lower()] += bool(i and w[0].isupper())
    total = sum(count.values())
    if total < LEAST_WORDS:
        return None
    ranks, size = [], 0
    for w, n in count.items():
        r = rank(w)
        if w != "i" and capital[w] and (r is None or capital[w] * 2 > n):
            continue  # 人名地名不算難字
        ranks.append((r or math.inf, n))
        size += n
    easy = book.grade
    seen, edge = 0, easy["easy_rank"]
    for r, n in sorted(ranks):
        seen += n
        if seen >= COVER * size:
            edge = min(r, 60_000)
            break
    return round(math.log2(max(edge, 100) / easy["easy_rank"]) + (total / max(1, sentences) - easy["easy_words"]) / easy["long_step"], 3)


def sample(path, book, guess):
    """抽一部分段落。book＝None 是還不知道哪種語言，由 guess(文字) 看。回傳 (段落, 語言代碼)，看不出來的是空字串。"""
    out, size = [], 0
    with Epub(path) as epub:
        if epub.has_drm():
            return [], ""
        names = epub.spine()
        for name in names[int(len(names) * SKIP_SHARE):]:
            try:
                got = paras.paragraphs(epub._read(name))
            except (BadEpub, RecursionError):
                continue
            out += got
            size += sum(segment.words(t, book) if book else len(t.split()) if t.isascii() else len(t) // 2 for t in got)
            if size >= SAMPLE_WORDS:
                break
    return out, book.code if book else guess(" ".join(out)[:60_000])


class Grades:
    def __init__(self, db, books, dictionary, hub):
        self.db, self.books, self.dict, self.hub = db, books, dictionary, hub
        self._ranks, self._stop, self._look = {}, threading.Event(), threading.Event()
        self._have = {r["key"]: (r["stamp"], r["score"]) for r in db.all("SELECT * FROM grade WHERE ver=?", (VERSION,))}
        self.rest, self.told = REST, lambda: None  # told＝書架上有一本算好了，背景處理要重看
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

    def of(self, key, code=None):
        """code＝這本書現在是哪種語言；用別種語言算的不算數。"""
        stamp, got = self._have.get(key, ("", None))
        lang = stamp.partition(MARK)[2] or "en"
        book = self.books.packs.books.get(lang)
        return place(got, book) if got is not None and book and book.graded and code in (None, lang) else None

    def _ranker(self, book):
        return book.freq or (self._rank if self.dict else None)

    def _loop(self):
        while not self._stop.is_set():
            self._look.clear()
            try:
                self._round()
            except Exception:  # noqa: BLE001 — 只是標示用，出錯不能影響別的
                if not self._stop.is_set():
                    traceback.print_exc()
            self._look.wait(LOOK_EVERY_S)

    def _todo(self):
        """(身分, 檔案版本, 在哪裡（要用才問）, 哪一個語言包（空字串＝沒標，要看內文；None＝沒有那種）, 畫面上是哪一本)"""
        for r in self.db.all("SELECT id, file_stamp, info, g.value AS lang FROM our_book LEFT JOIN book_state g ON g.book_id=id AND g.key='lang' WHERE on_shelf=1 ORDER BY COALESCE(read_at, added_at) DESC"):
            code = self.books.packs.language(json.loads(r["info"]), json.loads(r["lang"]) if r["lang"] else None)
            yield f"b{r['id']}", r["file_stamp"], lambda r=r: self.books._file(r["id"]), code, {"book": r["id"]}
        yield from self.books.library_files()

    def _round(self):
        books = self.books.packs.books
        for key, stamp, path, code, who in self._todo():
            if self._stop.is_set():
                return
            book = books.get(code)
            if code is None or book and not book.graded:
                continue
            was = self._have.get(key, (None,))[0]      # 還沒算過是 None；自己開啟的檔案，版本是空字串
            if was == stamp + self._mark(code) or code == "" and was is not None and was.partition(MARK)[0] == stamp:
                continue
            begin, got = time.monotonic(), None
            try:
                texts, code = sample(path(), book, lambda text: self.books.packs.guess(text, ""))
                book = books.get(code)
                rank = self._ranker(book) if book and book.graded else None
                if code == "zh-Hant" and self.dict:
                    texts = [self.dict.traditional(t) for t in texts]      # 簡體字的書：詞頻表是繁體
                got = score(texts, rank, book) if rank else None
            except (BadEpub, LibraryError, OSError, RecursionError):
                if "book" not in who:  # NAS 剛好斷線也會這樣：這次先跳過，下次開程式再試
                    self._have[key] = (stamp + self._mark(code), None)
                    continue
            stamp += self._mark(code)
            self.db.run("INSERT INTO grade(key,stamp,ver,score) VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET stamp=excluded.stamp, ver=excluded.ver, score=excluded.score", (key, stamp, VERSION, got))
            self._have[key] = (stamp, got)
            if got is not None:
                self.hub.send("grade", **who, grade=place(got, book))
                if "book" in who:
                    self.told()
            self._stop.wait(self.rest * (time.monotonic() - begin))
            if self._look.is_set() and "book" not in who:
                self._look.clear()
                return self._round()  # 書架剛加了書：先做它

    @staticmethod
    def _mark(code):
        return "" if code == "en" else MARK + code

    def _rank(self, word):
        if word not in self._ranks:
            self._ranks[word] = self.dict.rank(word)
        return self._ranks[word]
