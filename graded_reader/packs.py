"""語言包：一種語言一個包。裡面兩部分可以只做一個：book＝那種語言的書（怎麼切句、怎麼改簡單、有哪幾級），native＝看那種語言的人（怎麼翻譯、查字，介面文字在 ui.json）。
包裡只有資料，不能有程式，也不收正規表示式：包可能是從網路裝來的，寫壞或故意寫的都不能讓小程式卡住或執行別的東西。格式見 docs/語言包.md。"""
import functools
import json
import os
import re
import shutil
import sqlite3
import sys

from . import paths, ranks, segment
from .epub import ONLY, looks_like, written
from .text import tr

FORMAT = 2
FILE_MAX = 512 * 1024
TEXT_MAX = 3000          # 一段提示詞，跟使用者自己改的一樣長
LIST_MAX = 2000
FLAG = re.compile(r"[a-z]{2}")
ISO3 = re.compile(r"[a-z]{3}")
CODE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,2}")
LEVEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9+.-]{0,11}")
TAG = re.compile(r"(ZH|T-[A-Za-z0-9-]{2,20})(?:@([A-Za-z0-9][A-Za-z0-9+.-]{0,11}))?")   # 翻譯存成什麼代碼；@ 後面是指定的難度，沒有＝自動
MIX = re.compile(r"(ZH|T-[A-Za-z0-9-]{2,20})?~([a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,2})@([A-Za-z0-9][A-Za-z0-9+.-]{0,11})")   # 練單字：換在哪一份上（空的＝書自己）～要學的語言＠哪一級
LETTERS = ("ascii", "any", "char")   # 只算 A～Z／任何文字、照空格分／沒有空格，算字元
SCRIPTS = ("han", "latin", "kana", "hangul", "cyrillic", "greek", "thai", "arabic", "hebrew", "devanagari")
POSTS = ("zh-hant",)                 # 程式內建的處理，包裡只能寫名字
DICTIONARIES = ("en",)
LOOK = 1                 # 核對語言的做法變了就加一，書架上的全部再看一次
SURE = 1.3               # 內文要比平常再像這麼多倍，才推翻書檔標的語言


class BadPack(ValueError):
    pass


def _need(ok, where, why):
    if not ok:
        raise BadPack(tr("{0}：{1}", where, why))


def _text(d, key, most=TEXT_MAX, must=(), where=""):
    v = d.get(key)
    _need(isinstance(v, str) and 0 < len(v.strip()) and len(v) <= most, where + key, tr("要是 1～{0} 個字的文字", most))
    for m in must:
        _need(m in v, where + key, tr("裡面要有 {0}", m))
    return v


def _list(d, key, where="", most=LIST_MAX, each=60):
    v = d.get(key, [])
    _need(isinstance(v, list) and len(v) <= most and all(isinstance(x, str) and 0 < len(x) <= each for x in v), where + key, tr("要是文字的清單，最多 {0} 個、每個最多 {1} 個字", most, each))
    return v


def _number(d, key, lo, hi, where="", default=None):
    v = d.get(key, default)
    _need(isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi, where + key, tr("要是 {0}～{1} 的數字", lo, hi))
    return v


def _part(d, key, known):
    v = d.get(key, {})
    _need(isinstance(v, dict), key, tr("要是物件"))
    _known(v, known, f"{key}.")
    return v


def _known(d, known, where=""):
    more = sorted(set(d) - set(known))
    _need(not more, where + ", ".join(more), tr("不認得這個欄位"))


def _quotes(d):
    q = _part(d, "quotes", ("pairs", "straight", "elided"))
    pairs = q.get("pairs", [])
    _need(isinstance(pairs, list) and len(pairs) <= 6 and all(isinstance(p, list) and len(p) == 2 and all(isinstance(c, str) and len(c) == 1 for c in p) and p[0] != p[1] for p in pairs),
          "quotes.pairs", tr("每一對是開頭、收尾兩個不同的字，最多 6 對"))
    _need(all(len(c) == 1 for c in _list(q, "straight", "quotes.", 4)), "quotes.straight", tr("每個只能一個字"))
    _list(q, "elided", "quotes.", 60, 12)
    return segment.Quotes(q)


def _credit(pack, d):
    """誰做的、用哪個模型試過、結果怎樣。可以不寫，沒寫就顯示「還沒有人試過」。"""
    pack.by = _text(d, "by", 100) if "by" in d else ""
    pack.tested = _text(d, "tested", 300) if "tested" in d else ""


COMMON = ("code", "name", "self", "tested", "by")   # 兩部分都用得到的，寫在最外層


class Book:
    """書的語言。"""
    def __init__(self, d):
        _known(d, (*COMMON, "say", "levels", "level", "rewrite", "hints", "split", "words", "names", "quotes", "detect", "grade", "dictionary"))
        self.code, self.name, self.own = _code(d), _text(d, "name", 40), _text(d, "self", 40)
        self.say = d.get("say") or self.code
        _need(isinstance(self.say, str) and CODE.fullmatch(self.say), "say", tr("要是語言代碼，例如 en-US"))
        levels = d.get("levels")
        _need(isinstance(levels, list) and 2 <= len(levels) <= 8 and all(isinstance(x, dict) for x in levels), "levels", tr("要有 2～8 級，由簡單到難"))
        self.levels, self.rules, self.ranks = [], {}, {}
        for i, lv in enumerate(levels, 1):
            where = tr("第 {0} 級的 ", i)
            _known(lv, ("id", "rules", "rank"), where)
            name = lv.get("id")
            _need(isinstance(name, str) and LEVEL.fullmatch(name) and name not in RESERVED and not TAG.fullmatch(name), where + "id", tr("要是 1～12 個英文字母或數字，例如 B1、N3"))
            _need(name not in self.rules, where + "id", tr("跟前面的重複"))
            self.levels.append(name)
            self.rules[name] = _text(lv, "rules", where=where)
            if "rank" in lv:
                self.ranks[name] = _number(lv, "rank", 100, 100_000, where)
        self.level = d.get("level", self.levels[len(self.levels) // 2])
        _need(self.level in self.levels, "level", tr("要是上面其中一級"))
        rewrite = _text(d, "rewrite", must=("{LEVEL}", "{RULES}"))
        self.prompts = {lv: rewrite.replace("{LEVEL}", lv).replace("{RULES}", self.rules[lv]) for lv in self.levels}

        # 從這種語言翻成別種時要注意的（省略主詞、沒有時態、人名怎麼寫）。放在使用者訊息裡，提示詞的版本不會變
        self.hints = _text(d, "hints", 1200) if "hints" in d else ""

        s = _part(d, "split", ("end", "space", "gap", "open", "close", "abbr", "soft", "alone", "glue", "said"))
        for key in ("end", "open", "close"):
            _text(s, key, 40, where="split.")
        for key in ("space", "gap"):
            _need(isinstance(s.get(key, True), bool), f"split.{key}", tr("要是 true 或 false"))
        for key in ("abbr", "soft", "alone", "glue"):
            _list(s, key, "split.")
        said = _part(s, "said", ("verbs", "names", "pronouns", "adverb"))
        _list(said, "verbs", "said.", 200)
        _list(said, "pronouns", "said.", 40)
        _need(isinstance(said.get("names", False), bool), "said.names", tr("要是 true 或 false"))
        _need(isinstance(said.get("adverb", ""), str) and len(said.get("adverb", "")) <= 12, "said.adverb", tr("要是文字"))
        w = _part(d, "words", ("letters", "known", "titles", "elide"))
        self.elide = _list(w, "elide", "words.", 60, 12)  # 黏在字前面的（法文 l’homme 的 l），查字時去掉
        _need(w.get("letters") in LETTERS, "words.letters", tr("只能是 {0}", ", ".join(LETTERS)))
        self.letters, self.titles = w["letters"], set(_list(w, "titles", "words.", 200))
        self.known = _number(w, "known", 0, 100_000, "words.", 0)   # 排名在這之前的，單詞本當成可能早就會的
        # 人名地名是大寫開頭的語言才寫：書加進來就先用大寫掃一遍（names.py）；skip＝也是大寫、但不算名字的
        self.names = frozenset(_list(_part(d, "names", ("skip",)), "skip", "names.", 400)) if "names" in d else None
        _need(self.names is None or self.letters != "char", "names", tr("這種文字沒有大小寫，不能寫"))
        self.quotes = _quotes(d)
        self.cut = segment.Rules(s, self.quotes)

        seen = _part(d, "detect", ("letters", "common", "share"))
        self.common, self.share = frozenset(_list(seen, "common", "detect.")), _number(seen, "share", 0, 1, "detect.", 0.25)
        self.look = seen.get("letters", "latin")
        _need(self.look in ("ascii", *SCRIPTS), "detect.letters", tr("只能是 {0}", ", ".join(('ascii', *SCRIPTS))))
        self.grade = None
        if "grade" in d:
            g = _part(d, "grade", ("easy_rank", "easy_words", "long_step", "edges", "ends"))
            for key, lo, hi in (("easy_rank", 100, 100_000), ("easy_words", 1, 100), ("long_step", 1, 100)):
                _number(g, key, lo, hi, "grade.")
            stops = [*g.get("ends", [])[:1], *g.get("edges", []), *g.get("ends", [])[1:]]
            _need(len(g.get("ends", [])) == 2 and len(stops) == len(self.levels) + 1 and all(isinstance(x, (int, float)) for x in stops) and stops == sorted(set(stops)),
                  "grade.edges", tr("界線要比級數少一個，由小到大，而且在 ends 兩頭中間"))
            self.grade = {**g, "stops": stops}
        self.common_txt = None                                # 詞頻（common.txt 的 bytes 或檔案），load() 接上；英文用詞典的
        _credit(self, d)
        self.dictionary = d.get("dictionary")
        _need(self.dictionary in (None, *DICTIONARIES), "dictionary", tr("沒有這種詞典"))

    @functools.cached_property
    def freq(self):
        """詞頻，用到才讀。沒有附的是 None。"""
        raw = self.common_txt
        return None if raw is None else ranks.Ranks(_common(raw if isinstance(raw, bytes) else raw.read_bytes()), self)

    @property
    def graded(self):
        """估得出一本書多難、一個字在哪一級。沒有的語言包不給裝。"""
        return bool(self.grade) and (self.dictionary is not None or self.common_txt is not None)

    def __repr__(self):
        return f"<書的語言 {self.code}>"


class Native:
    """母語。"""
    def __init__(self, d):
        _known(d, (*COMMON, "short", "wide", "tag", "translate", "sense", "sentence", "sense_only", "sentence_only", "script", "quotes", "post", "languages", "levels"))
        self.code, self.name, self.own = _code(d), _text(d, "name", 40), _text(d, "self", 40)
        _credit(self, d)
        self.words = {}                                       # 介面文字（ui.json），load() 讀的
        self.short = _text(d, "short", 12) if "short" in d else self.own   # 按鈕、清單上寫的
        self.wide = d.get("wide", False)                     # 字比中文長：按鈕、選項照字變寬（gr-ui.css 的 data-wide）
        _need(isinstance(self.wide, bool), "wide", tr("要是 true 或 false"))
        self.tag = d.get("tag") or f"T-{self.code}"          # 存檔時的種類。繁中一直是 ZH，改了就找不到以前做好的
        _need(self.tag == "ZH" if self.code == "zh-Hant" else self.tag == f"T-{self.code}", "tag", tr("不用寫，程式自己會取"))
        self.prompts = {"translate": _text(d, "translate", must=("{BOOK}",)), "sense": _text(d, "sense"), "sentence": _text(d, "sentence")}
        self.only = {k: _text(d, k + "_only", 600) for k in ("sense", "sentence")}
        self.script = d.get("script")
        _need(self.script in SCRIPTS, "script", tr("只能是 {0}", ", ".join(SCRIPTS)))
        self.quotes = _quotes(d)
        self.post = d.get("post")
        _need(self.post in (None, *POSTS), "post", tr("只能是 {0}", ", ".join(POSTS)))
        self.languages = d.get("languages", {})
        _need(isinstance(self.languages, dict) and all(isinstance(v, str) and 0 < len(v) <= 40 for v in self.languages.values()), "languages", tr("要是「代碼：名稱」"))
        self.notes = d.get("levels", {})                      # 替某種書的級數加註：{"en": {"A2": "英檢初級"}}
        _need(isinstance(self.notes, dict) and all(isinstance(v, dict) and all(isinstance(x, str) and len(x) <= 40 for x in v.values()) for v in self.notes.values()), "levels", tr("要是「語言：級數：說明」"))

    def __repr__(self):
        return f"<母語 {self.code}>"


class Language:
    """一個語言包。book、native 沒有做的是 None。"""
    def __init__(self, d):
        _known(d, ("format", "flag", "iso3", "book", "native", *COMMON))
        self.code, self.name, self.own = _code(d), _text(d, "name", 40), _text(d, "self", 40)
        _credit(self, d)
        self.flag = d.get("flag", "")                        # 哪一國的旗（ui/flags/ 裡有的才畫得出來）
        _need(isinstance(self.flag, str) and (not self.flag or FLAG.fullmatch(self.flag)), "flag", tr("要是兩個小寫字母的國碼，例如 fr"))
        self.iso3 = _list(d, "iso3", most=4, each=3)         # 三個字母的代碼：Calibre 用這個標書的語言
        _need(all(ISO3.fullmatch(x) for x in self.iso3), "iso3", tr("要是三個小寫字母的代碼，例如 fra"))
        _need("book" in d or "native" in d, "book, native", tr("至少要有一個"))
        both = {k: d[k] for k in COMMON if k in d}
        part = lambda key, make: make({**_inner(d, key), **both}) if key in d else None
        self.book, self.native = part("book", Book), part("native", Native)

    def __repr__(self):
        return f"<語言 {self.code}>"


def _inner(d, key):
    v = d[key]
    _need(isinstance(v, dict), key, tr("要是物件"))
    _known({k: 0 for k in v if k in COMMON}, (), f"{key}.")  # 名稱、代碼寫在最外層
    return v


def upgrade(*parts):
    """以前書的語言、介面與翻譯分成兩個包（format 1）。parts＝同一種語言的一個或兩個 → 現在的一個。"""
    out = {"format": FORMAT}
    for d in parts:
        out.update({k: d[k] for k in COMMON if k in d and k not in out})
        out[d["kind"]] = {k: v for k, v in d.items() if k not in (*COMMON, "format", "kind")}
    return out


class Pair:
    """一本書要怎麼處理：書的語言＋母語。levels＝可以改寫成的，work＝排程與存檔的種類（加上翻譯）。"""
    def __init__(self, book, native, natives=None, books=None):
        self.book, self.native, self.tag = book, native, native.tag
        self.id = f"{book.code}/{native.code}"
        self.same = book.code.split("-")[0] == native.code.split("-")[0]     # 書就是母語寫的：只有改寫，沒有翻譯
        self.levels, self.work = book.levels, [*book.levels, *([] if self.same else [native.tag])]
        self._natives, self._books, self._to = natives or {native.code: native}, books or {book.code: book}, {}

    @property
    def books(self):
        return self._books

    def practice(self):
        """練單字的〔要學的語言〕：估得出哪個字在哪一級的才行，不含母語。書自己的語言放最前面。"""
        home = self.native.code.split("-")[0]
        ok = [b for b in self._books.values() if b.code.split("-")[0] != home and (b.dictionary == "en" or b.ranks and b.common_txt is not None)]
        return sorted(ok, key=lambda b: b.code != self.book.code)

    def needs(self, kind):
        """做這一份之前要先有哪一份：練單字換在翻譯上，所以翻譯要先好。"""
        m = mixed(kind)
        return m[0] if m else ""

    def slot(self, kind):
        """這一種提示詞改過的存在哪一格：改寫只跟書的語言有關，其他的跟兩邊都有關。翻譯各級共用一格（指定難度的那一段是程式接的）。"""
        if kind in self.levels:
            return f"{self.book.code}/{kind}"
        return f"{self.to(kind).id}/{aim(kind)[0]}" if translated(kind) else f"{self.id}/{kind}"

    # 一份＝語言＋難度，代碼：B1＝改寫、ZH／T-ja＝翻譯（難度自動）、ZH@B1／T-ja@N3＝翻譯成那種語言的那一級
    def to(self, kind):
        """做這一份時，母語換成要翻成的那種語言：人名表、引號、漏詞檢查、提示詞都拿它。改寫、自己母語的就是自己。"""
        tag = aim(kind)[0]
        if not tag or tag == self.tag:
            return self
        if tag not in self._to:
            self._to[tag] = Pair(self.book, next(n for n in self._natives.values() if n.tag == tag), self._natives, self._books)
        return self._to[tag]

    def can(self, kind):
        """做不做得到這一份：那種語言有翻譯的提示詞、不是書自己的語言，指定難度的還要有那一級。"""
        if not isinstance(kind, str):
            return False
        if m := mixed(kind):
            return m[0] == ("" if self.same else self.tag) and any(b.code == m[1] and m[2] in b.levels for b in self.practice())
        tag, level = aim(kind)
        if not tag:
            return kind in self.levels
        native = next((n for n in self._natives.values() if n.tag == tag), None)
        return bool(native) and not self.to(kind).same and (not level or level in self.steps(tag))

    def steps(self, tag):
        """翻成這種語言可以指定哪幾級。那種語言的包沒有 book 的只有自動。"""
        book = self._books.get(self.to(tag).native.code)
        return book.levels if book else []

    def family(self, kind):
        """跟這一種共用一格提示詞的每一份：翻成同一種語言的自動與各級。改寫的就是自己。"""
        if mixed(kind):
            return self.near(kind)
        tag = aim(kind)[0]
        return [tag, *(f"{tag}@{x}" for x in self.steps(tag))] if tag else [kind]

    def rules(self, kind):
        """指定難度的翻譯：接在提示詞後面的那一段。"""
        level = aim(kind)[1]
        if not level:
            return ""
        book = self._books[self.to(kind).native.code]
        return f"\nWrite it for a learner of {book.name} at level {level}. Where the rules below speak of the original or the source, they mean the {self.book.name} sentence. Level rules: {book.rules[level]}"

    def near(self, kind):
        """同一種語言由簡單到難的每一份，換難度時先備著的。難度自動的沒有。"""
        if m := mixed(kind):
            return [f"{m[0]}~{m[1]}@{x}" for x in self._books[m[1]].levels]
        tag, level = aim(kind)
        return self.levels if not tag else [f"{tag}@{x}" for x in self.steps(tag)] if level else [kind]


def aim(kind):
    """一份的代碼 → (翻譯的代碼, 指定的難度)。改寫是 ("", "")，難度自動的第二個是空的。練單字看它換在哪一份上。"""
    if x := mixed(kind):
        return x[0], ""
    m = TAG.fullmatch(kind)
    return (m[1], m[2] or "") if m else ("", "")


def mixed(kind):
    """練單字的代碼 → (換在哪一份上，書自己是空的, 要學的語言, 哪一級)；不是練單字是 None。"""
    m = MIX.fullmatch(kind)
    return (m[1] or "", m[2], m[3]) if m else None


def rewritten(kind):
    """改寫的某一級（不是原文、不是翻譯、不是練單字）。"""
    return bool(kind) and kind != "original" and not translated(kind) and not mixed(kind)


def translated(level):
    """存檔的種類是翻譯，不是改寫的某一級。"""
    return bool(aim(level)[0])


class Packs:
    """有哪些語言包、每本書用哪一個。程式自帶的在 packs/，使用者裝的在 folder。同一種語言用使用者的；他那一包只做了一部分時，另一部分照樣用自帶的。"""
    def __init__(self, settings, folder):
        self.settings, self.folder = settings, folder
        self.all, self.books, self.natives, self.wrong, self.mine, self._pairs = {}, {}, {}, {}, {}, {}
        _merge_old(folder)
        self.look()

    def look(self):
        all_, books, natives, wrong, mine = {}, {}, {}, {}, {}
        for root in (paths.resource_dir() / "packs", self.folder):
            for f in sorted(root.glob("[!.]*/pack.json")):   # 點開頭的是裝到一半的
                try:
                    p = load(f.parent)
                    _need(p.code == f.parent.name, "code", tr("跟資料夾的名字不一樣"))
                except (BadPack, OSError) as e:  # 寫壞的不能讓程式開不起來；記下來給〔設定〕寫
                    wrong[f.parent.name] = str(e)
                    continue
                all_[p.code] = p
                if p.book:
                    books[p.code] = p.book
                if p.native:
                    natives[p.code] = p.native
                if root == self.folder:
                    mine[p.code] = _from(f.parent)
        self.all, self.books, self.natives, self.wrong, self.mine, self._pairs = all_, books, natives, wrong, mine, {}   # mine：使用者裝的 → 從哪裡來

    # ---- 使用者勾選要用的 ----
    @property
    def chosen(self):
        """勾選的語言，一定包含現在的母語。書架的篩選、預設難度、提示詞…都從這裡拿，頁面不寫死。"""
        got = {*(self.settings.get("languages") or ["en"]), self.native.code}
        return [c for c in self.all if c in got]

    def choose(self, codes):
        """改勾選的。留著現在還沒有的（包被移除了，裝回來要記得）。"""
        return list(dict.fromkeys([*codes, self.native.code]))

    @property
    def words(self):
        """介面文字的對照表：這個母語有的用它，沒有的用英文，再沒有就是程式裡的繁體中文。"""
        if self.native.code == "zh-Hant":
            return self.native.words
        return {**(self.natives["en"].words if "en" in self.natives else {}), **self.native.words}

    @property
    def native(self):
        return self.natives.get(self.settings.get("native")) or self.natives["zh-Hant"]

    def pair(self, code=None):
        """沒有給、或那個包不在了：當成英文。"""
        book, native = self.books.get(code) or self.books["en"], self.native
        if (book.code, native.code) not in self._pairs:
            self._pairs[book.code, native.code] = Pair(book, native, self.natives, self.books)
        return self._pairs[book.code, native.code]

    def of_tag(self, tag):
        """書上標的語言（en-US、eng、fr）→ 哪一個包。沒標、標「不確定」是空字串，沒有那種語言的包是 None。"""
        tag = (tag or "").lower().replace("_", "-")
        if not tag or tag in ("und", "zxx", "mul"):
            return ""
        first = tag.split("-")[0]
        three = next((c.split("-")[0] for c, p in self.all.items() if first in p.iso3), None)   # 小眾語言的三個字母由包自己寫
        first = three or SHORT.get(first, first)
        return next((c for c in self.all if c.lower() == tag), None) or next((c for c in self.all if c.split("-")[0] == first), None)

    def of_tags(self, tags):
        """書庫裡的一本標了好幾種語言：給頁面篩選用。都沒標是空字串，標的都沒有包是 None。"""
        got = [self.of_tag(t) for t in tags]
        return next((c for c in got if c), None if got and None in got else "")

    def language(self, info, chosen=None):
        """這本書用哪一個包，None＝沒有合的。chosen＝使用者在書架上選的；info＝epub.py 看出來的。"""
        if chosen:
            return chosen if chosen in self.books else None
        code = self.of_tag(self.tag(info))
        if code == "" and info.get("english"):   # 以前上架的只記了是不是英文
            code = "en"
        return code if code in self.books else None

    @staticmethod
    def tag(info):
        """這本書是哪種語言：內文看出來跟標的不合時以內文為準，沒有不合就是書檔標的。"""
        return info.get("guess") or info.get("lang") or ""

    @property
    def sign(self):
        """核對語言時用的是哪些包：多了、少了一種就要再看一次。"""
        return f"{LOOK}/{','.join(sorted(self.books))}"

    def guess(self, text, tag):
        """內文看起來是哪種語言。跟書檔標的一樣、看不出來都是空字串，照標的。
        標了的要更像才算數（SURE）：西班牙文、加泰隆尼亞文的書裡，法文的常用字也不少。"""
        said, first = self.of_tag(tag), tag.split("-")[0]
        if said in self.books and looks_like(text, self.books[said]):
            return ""
        for b in sorted(self.books.values(), key=lambda b: b.code != "en"):
            if b.code == said or said != "" and not b.common and b.look not in ONLY:   # 沒寫常用字的包，同一種文字的都會像，不能推翻標的
                continue
            if looks_like(text, b, 1 if said == "" else SURE):
                return b.code
        got = "" if said == "" else written(text)
        return "" if got == SHORT.get(first, first) else got

    def tags(self, pair):
        """這本書可以翻成哪幾種：勾選的語言裡有翻譯提示詞的，自己的母語在最前面，不含書自己的語言。"""
        tags = [pair.tag, *(self.natives[c].tag for c in self.chosen if c in self.natives)]
        return [t for t in dict.fromkeys(tags) if pair.can(t)]

    def level(self, book):
        """使用者平常看這種語言的哪一級。"""
        got = self.settings.get("levels").get(book.code)
        return got if got in book.levels else book.level

    def public(self, code):
        """給頁面的：這種語言有哪幾級、代碼是什麼。"""
        if not code:
            return None
        pair = self.pair(code)
        return {"code": pair.book.code, "own": pair.book.own, "levels": pair.levels, "level": self.level(pair.book), "tag": pair.tag, "same": pair.same,
                "into": [{"tag": t, "code": (n := pair.to(t).native).code, "own": n.own, "levels": pair.steps(t)} for t in self.tags(pair)], "mix": [{"code": b.code, "own": b.own, "levels": b.levels} for b in pair.practice() if b.code in self.chosen or b.code == code], "more": [{"tag": n.tag, "code": c, "own": n.own} for c, n in self.natives.items() if c not in self.chosen and pair.can(n.tag)], "usual": self.settings.get("versions").get(pair.book.code) or ["", ""], "say": pair.book.say,
                "notes": pair.native.notes.get(pair.book.code, {}), "spaced": pair.book.letters != "char", "graded": pair.book.graded, "elide": pair.book.elide}


def _from(folder):
    try:
        return str(json.loads((folder / "from.json").read_text(encoding="utf-8"))["source"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


# 三個字母的代碼（Calibre 用的）→ 兩個字母的
SHORT = {"eng": "en", "fra": "fr", "fre": "fr", "deu": "de", "ger": "de", "spa": "es", "ita": "it", "por": "pt", "jpn": "ja", "zho": "zh", "chi": "zh", "kor": "ko", "nld": "nl", "dut": "nl",
         "rus": "ru", "pol": "pl", "swe": "sv", "dan": "da", "nor": "no", "nob": "nb", "fin": "fi", "ces": "cs", "cze": "cs", "tur": "tr", "ell": "el", "gre": "el", "ukr": "uk", "vie": "vi",
         "tha": "th", "ind": "id", "hun": "hu", "ron": "ro", "rum": "ro", "cat": "ca", "lat": "la", "heb": "he", "ara": "ar", "hin": "hi"}


RESERVED = {"SENSE", "SENTENCE", "BOTH", "original", "simple", "zh"}   # 程式自己在用的種類名稱


def _code(d):
    v = d.get("code")
    _need(isinstance(v, str) and CODE.fullmatch(v), "code", tr("要是語言代碼，例如 fr、zh-Hant"))
    return v


def data(raw):
    """pack.json 的 bytes → 現在格式的物件（還沒檢查內容）。以前的格式也收。"""
    _need(len(raw) <= FILE_MAX, "pack.json", tr("太大了，最多 {0} KB", FILE_MAX // 1024))
    try:
        d = json.loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise BadPack(tr("{0}：{1}", "pack.json", tr("不是 UTF-8 的文字檔"))) from None
    except (json.JSONDecodeError, RecursionError) as e:
        raise BadPack(tr("{0}：{1}", "pack.json", tr("第 {0} 行的格式不對", getattr(e, "lineno", "?")))) from None
    _need(isinstance(d, dict), "pack.json", tr("最外層要是物件"))
    if d.get("format") == 1:
        _need(d.get("kind") in ("book", "native"), "kind", tr("要是 book 或 native"))
        return upgrade(d)
    _need(d.get("format") == FORMAT, "format", tr("要是 {0}；數字比較大的話，是給新版程式用的", FORMAT))
    return d


def parse(raw):
    """raw＝pack.json 的 bytes。"""
    return Language(data(raw))


def _common(raw):
    _need(len(raw) <= ranks.FILE_MAX, ranks.FILE, tr("太大了，最多 {0} KB", ranks.FILE_MAX // 1024))
    try:
        return ranks.read(raw)
    except UnicodeDecodeError:
        raise BadPack(tr("{0}：{1}", ranks.FILE, tr("不是 UTF-8 的文字檔"))) from None
    except ValueError:
        raise BadPack(tr("{0}：{1}", ranks.FILE, tr("一行一個詞，最常用的在最前面，要 {0}～{1} 個，每個最多 {2} 個字", ranks.LEAST, ranks.MOST, ranks.WORD_MAX))) from None


def read(raw, ui=None, common=None):
    """pack.json、ui.json、common.txt 的 bytes → 包。安裝時用：common.txt 當場檢查。"""
    pack = parse(raw)
    if pack.book and common is not None:
        _common(common)
        pack.book.common_txt = common
    if pack.native and ui is not None:
        pack.native.words = words(ui)
    return pack


def load(folder):
    ui, common = folder / "ui.json", folder / ranks.FILE
    pack = read((folder / "pack.json").read_bytes(), ui.read_bytes() if ui.exists() else None)
    if pack.book and common.exists():
        pack.book.common_txt = common      # 有幾萬行，用到才讀
    return pack


def built(code):
    """程式自帶的有沒有這一種。"""
    return (paths.resource_dir() / "packs" / code / "pack.json").exists()


def _merge_old(folder):
    """以前裝的：packs/book/<代碼>、packs/native/<代碼> → packs/<代碼>。舊的搬到 packs/.old，不刪。"""
    old = {}
    for kind in ("book", "native"):
        for f in sorted((folder / kind).glob("*/pack.json")):
            old.setdefault(f.parent.name, []).append(f.parent)
    for code, parts in old.items():
        to, new = folder / code, folder / f".{code}.new"
        try:
            if not to.exists():
                got = [json.loads((p / "pack.json").read_text(encoding="utf-8-sig")) for p in parts]
                shutil.rmtree(new, ignore_errors=True)
                new.mkdir()
                (new / "pack.json").write_text(json.dumps(upgrade(*got), ensure_ascii=False), encoding="utf-8")
                for p in parts:
                    for name in ("ui.json", "from.json"):
                        if (p / name).exists():
                            shutil.copyfile(p / name, new / name)
                os.replace(new, to)
            for p in parts:
                away = folder / ".old" / f"{p.parent.name}-{code}"
                shutil.rmtree(away, ignore_errors=True)
                away.parent.mkdir(exist_ok=True)
                os.replace(p, away)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:  # 寫壞的：留在原地，不擋開機
            shutil.rmtree(new, ignore_errors=True)
            print(f"以前裝的語言包 {code} 搬不過來：{type(e).__name__}: {e}", flush=True)


SLOT = re.compile(r"\{(\w+)(\|[^{}|]*\|[^{}|]*)?\}")
TAGS = re.compile(r"<[^<>]*>|[<>&\"`]")


def words(raw):
    """介面文字：原句 → 這個語言的寫法。原句有的 {0} 一個都不能少、不能多；< > & \" ` 要跟原句一模一樣，不然裝一個包就能在頁面上夾帶標籤。"""
    _need(len(raw) <= FILE_MAX, "ui.json", tr("太大了，最多 {0} KB", FILE_MAX // 1024))
    try:
        d = json.loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise BadPack(tr("{0}：{1}", "ui.json", tr("不是 UTF-8 的文字檔"))) from None
    except (json.JSONDecodeError, RecursionError) as e:
        raise BadPack(tr("{0}：{1}", "ui.json", tr("第 {0} 行的格式不對", getattr(e, "lineno", "?")))) from None
    _need(isinstance(d, dict) and len(d) <= 5000, "ui.json", tr("要是「原句：這個語言的寫法」，最多 {0} 句", 5000))
    for key, to in d.items():
        where = tr("{0} 的 ", "ui.json") + key[:40]
        _need(isinstance(to, str) and 0 < len(to.strip()) and len(to) <= max(200, 6 * len(key)), where, tr("要是文字，不能空白、不能長太多"))
        _need({m[1] for m in SLOT.finditer(to)} == {m[1] for m in SLOT.finditer(key)}, where, tr("數字格子（大括號裡的）要跟原句一樣"))
        rest = SLOT.sub("", to)
        _need("{" not in rest and "}" not in rest or "{" in SLOT.sub("", key), where, tr("大括號只能用在數字格子"))
        _need(TAGS.findall(to) == TAGS.findall(key), where, tr("角括號、直的雙引號、反引號、& 要跟原句一樣；引號請用 “ ”"))
    return d


def early(home):
    """小程式建好之前要用的介面文字：直接看設定檔裡的母語，第一次使用看作業系統的。讀不到就是繁體中文，正式的錯誤由後面講。"""
    from .place import SETTINGS
    path = home / SETTINGS
    if not path.exists():
        return Packs({"native": system_native(Packs({"native": ""}, home / "packs").natives) or "zh-Hant"}, home / "packs").words
    try:
        con = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)
        try:
            row = con.execute("SELECT value FROM setting WHERE key='native'").fetchone()
        finally:
            con.close()
        return Packs({"native": json.loads(row[0])}, home / "packs").words if row else {}
    except (sqlite3.Error, ValueError, OSError):
        return {}


def system_language():
    """作業系統的介面是哪種語言（zh-TW、en-US）。只有 Windows 問得到，別的系統是空字串。"""
    if sys.platform != "win32":
        return ""
    from .tray import ui_language
    return ui_language()


def system_native(natives):
    """第一次使用時的母語：作業系統的語言，沒有那種就用英文。問不到是空字串。"""
    tag = system_language().lower().replace("_", "-")
    if not tag:
        return ""
    first, *more = tag.split("-")
    if first == "zh":
        tag = "zh-hant" if {"tw", "hk", "mo", "hant"} & set(more) else "zh-hans"
        return next((c for c in natives if c.lower() == tag), "en")
    return next((c for c in natives if c.lower() == tag), None) or next((c for c in natives if c.split("-")[0] == first), "en")


@functools.cache
def own(kind, code):
    """程式自帶的。kind＝book 或 native。"""
    return getattr(load(paths.resource_dir() / "packs" / code), kind)


EN, ZH_HANT = own("book", "en"), own("native", "zh-Hant")
PAIR = Pair(EN, ZH_HANT)      # 測試與資料庫升級用；平常一律用 Packs.pair()
