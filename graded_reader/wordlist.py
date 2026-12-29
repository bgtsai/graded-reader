"""匯入的單字表：貼上或選檔案，一行一個字，後面有附意思就用使用者的。

某一級的字也是一張表（kind＝level:B1），來源是 levels.py。
表裡的字也在 word 裡（跟單詞本同一筆，讀書時查到就接得上），每天跟讀書收藏的輪流排進新字（review.py 的 turns()）。
還沒開始學、讀書時也沒查過的，單詞本裡看不到，幾千個字才不會把它淹掉。
移除一張表放 30 天；學過的字照樣複習，使用者附的意思也留著。"""
import csv
import itertools
import re
import time

from . import levels
from .dictionary import NAME, _only_form
from .text import tr
from .words import EDGE, KEEP_S, WORD_MAX, word_key

LEVEL = "level:"       # kind 的開頭：某一級的字
RARE = 10 ** 6         # 沒有排名的字排在最後
WORDS_MAX = 10000      # 一張表最多幾個字
ZH_MAX = 200
PHRASE_MAX = 6         # 超過這麼多個字的是句子，不是片語
SAMPLES, WRONG = 5, 3
CJK = "\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
_POS = r"(?:n|v|vt|vi|adj|adv|a|ad|prep|conj|pron|int|interj|num|aux|phr|abbr|art|det)\."
# 單字寫到哪裡為止：分隔的符號、音標、詞性、第一個中日韓的字
_END = re.compile(rf"[\t,;:=|，；：＝—]|\s[-–]+\s|\s*\[|\s+/[^/]+/|\s+\(?{_POS}|\s*[（(【《「]?[{CJK}]")
_END_CHAR = re.compile(r"[\s,;:=|，；：＝—（(【\[]")     # 字跟字中間沒有空格的語言
_HEAD = re.compile(r"^\s*(?:\(?\d{1,5}[.)、．:：]\s*|\d{1,5}\t|[•·●▪*\-–]\s+)")
_SOUND = re.compile(r"^(?:\[[^\]]*\]|/[^/]+/)")
_SEP = " \t,;:=|，；：＝-–—\"“”"
_TITLES = {"word", "words", "english", "vocabulary", "term", "front", "單字", "单词", "英文"}


class BadList(ValueError):
    pass


def line_of(line, char=False):
    """一行 → (單字, 附的意思)；看不懂是 None，空行與說明是 ()。char＝那種語言字跟字中間沒有空格。"""
    text = re.sub(r"<[^>]{1,40}>", " ", line.replace("\ufeff", "").replace("\u00a0", " ")).strip(" \r\n")
    if not text.strip() or text.startswith("#"):
        return ()
    text = _HEAD.sub("", text)
    if text.startswith('"'):                    # 試算表存出來的：意思裡可以有逗號
        cells = next(csv.reader([text], delimiter="\t" if "\t" in text else ","), [])
        text = "\t".join(cells)
    m = (_END_CHAR if char else _END).search(text)
    word, rest = (text[:m.start()], text[m.start():]) if m else (text, "")
    word = " ".join(word.split()).strip(EDGE)
    rest = _SOUND.sub("", rest.strip(_SEP)).strip(_SEP)
    zh = " ".join(re.sub(r"\s*\t[\s\t]*", "；", rest).split())[:ZH_MAX]
    if not re.search(r"[^\W\d_]", zh):          # 只有頁碼、次數
        zh = ""
    word = re.sub(r"\s+\d+$", "", word)
    if not re.search(r"[^\W\d_]", word) or len(word) > WORD_MAX or len(word.split()) > PHRASE_MAX:
        return None
    return word, zh


def read(text, char=False):
    """→ ([(單字, 意思)], [看不懂的行])。只有一行、用逗號隔開好幾個字的，一個一個算。"""
    lines = [x for x in text.splitlines() if x.strip()]
    if len(lines) == 1 and not re.search(rf"[\t{'' if char else CJK}]", lines[0]):
        parts = [p for p in re.split(r"[,;，；、]", lines[0]) if p.strip()]
        lines = parts if len(parts) > 2 else lines
    got, bad = [], []
    for n, x in enumerate(lines):
        one = line_of(x, char)
        if one is None:
            if n or not any(t in x.lower() for t in _TITLES):     # 第一行是欄位的名稱
                bad.append(" ".join(x.split())[:80])
        elif one and not (n == 0 and one[0].lower() in _TITLES and re.fullmatch(r"(?i)[\w；]*(meaning|definition|translation|chinese|back|中文|意思|解釋|解释|翻譯|翻译)[\w；]*", one[1])):
            got.append(one)
    return got, bad


class WordLists:
    def __init__(self, db, words, review, packs):
        self.db, self.words, self.review, self.packs = db, words, review, packs

    # ---- 匯入 ----
    def _find(self, word, pair):
        """詞典裡的那一條。表上寫什麼就用什麼：left 是「左邊」，不換成 leave；只寫著「X 的過去式」的、人名（rivers）才換成原形。"""
        found = self.words.lookup(word, pair)["entries"]
        same = [e for e in found if e["word"].lower() == word.lower() and not e["form"] and not _only_form(e) and not (e["zh"] and NAME.search(e["zh"][0]))]
        hit = next(iter(same or found), None)
        return (hit["word"], hit["ipa"], hit["zh"][0] if hit["zh"] else "") if hit else (word, "", "")

    def levels(self):
        """現成的分級單字：{語言: [{id, count, on 已經在學了}]}。"""
        on = {(r["lang"], r["kind"]) for r in self.db.all("SELECT lang, kind FROM my_list WHERE gone_at IS NULL")}
        return {lang: [{"id": k, "count": len(v), "on": (lang, LEVEL + k) in on} for k, v in got.items()] for lang in self.packs.books if lang in self.packs.chosen for got in [levels.read(lang)] if got}

    def _level(self, level, lang):
        """那一級的字，常用的在前。"""
        words = levels.read(lang).get(level)
        if words is None:
            raise BadList(tr("沒有這一級的單字。"))
        rank = self.words.dict.common if self.words.dict else lambda w: None
        return [(w, "") for w in sorted(words, key=lambda w: rank(w) or RARE)]

    def _read(self, d):
        text, lang, level = d.get("text", ""), d.get("lang"), d.get("level", "")
        if not isinstance(text, str) or not isinstance(lang, str) or not isinstance(level, str):
            raise BadList(tr("text、lang 不對"))
        if lang not in self.packs.books:
            raise BadList(tr("沒有這種語言的語言包。"))
        pair = self.packs.pair(lang)
        got, bad = (self._level(level, lang), []) if level else read(text, pair.book.letters == "char")
        if len(got) > WORDS_MAX:
            raise BadList(tr("一張表最多 {0} 個字，分成幾張再匯入。", WORDS_MAX))
        out, again = {}, 0
        for word, own in got:
            name, ipa, zh = self._find(word, pair)
            key = word_key(name, pair.book)
            if key in out:
                again += 1
                out[key]["own"] = out[key]["own"] or own
            else:
                out[key] = {"key": key, "word": name, "ipa": ipa, "zh": zh, "own": own}
        return out, bad, again, pair

    def look(self, d, now=None):
        """先給使用者看會匯入什麼，還沒存。"""
        out, bad, again, _ = self._read(d)
        old = {r["key"]: r for r in self.db.all("SELECT w.id, w.key, r.word_id IS NOT NULL AS started, EXISTS(SELECT 1 FROM click c WHERE c.word_id=w.id) AS met"
                                                " FROM my_word w LEFT JOIN review r ON r.word_id=w.id WHERE w.removed_at IS NULL")} if out else {}
        new = itertools.count((self.db.one("SELECT max(id) m FROM word")["m"] or 0) + 1)     # 猜存進去之後的編號：間隔的零頭跟編號有關，估的日期才會前後一樣
        ids = [old[k]["id"] if k in old else next(new) for k in out if not (k in old and old[k]["started"])]
        words = list(out.values())
        return {"count": len(out), "own": sum(bool(w["own"]) for w in words), "dict": sum(bool(w["zh"]) and not w["own"] for w in words), "model": sum(not (w["zh"] or w["own"]) for w in words),
                "had": sum(k in old and bool(old[k]["started"] or old[k]["met"]) for k in out), "again": again, "bad": bad[:WRONG], "wrong": len(bad),
                "sample": [{"word": w["word"], "zh": w["own"] or w["zh"]} for w in words[:SAMPLES]], "done": self._last(ids, self.review.ahead(ids, now)) if ids else None}

    def add(self, d):
        out, *_, pair = self._read(d)
        if not out:
            raise BadList(tr("沒有看到單字。一行寫一個字，意思寫在後面。"))
        name = d.get("name")
        name = " ".join(name.split())[:80] if isinstance(name, str) else ""
        level = d.get("level", "")
        kind = LEVEL + level if level else "mine"
        if level and self.db.one("SELECT 1 FROM my_list WHERE kind=? AND lang=? AND gone_at IS NULL", (kind, pair.book.code)):
            raise BadList(tr("這一級已經在學了。"))
        now = time.time()
        with self.db.tx():
            number = self.db.run("INSERT INTO wordlist(person,at,name,kind,lang) VALUES(me(),?,?,?,?)", (now, name or (tr("{0} 單字", level) if level else tr("單字表")), kind, pair.book.code))
            for n, w in enumerate(out.values()):
                self.db.run("INSERT INTO word(key,word,ipa,zh,added_at,lang,native,person) VALUES(?,?,?,?,?,?,?,me()) ON CONFLICT(key) DO UPDATE SET removed_at=NULL",
                            (w["key"], w["word"], w["ipa"], w["zh"], now, pair.book.code, pair.native.code))
                self.db.run("INSERT INTO wordlist_word(list_id,word_id,n,zh) SELECT ?,id,?,? FROM word WHERE key=?", (number, n, w["own"], w["key"]))
        return {"id": number, "count": len(out)}

    # ---- 進度 ----
    @staticmethod
    def _last(ids, plan):
        """最後一個字是哪一天開始學的。None＝十年內學不完。"""
        days = [plan.get(i) for i in ids]
        return None if None in days else max(days)

    def all(self, now=None):
        """每一張表：學過幾個、還剩幾個、大約哪天學完。移除的放 30 天。"""
        now = now or time.time()
        self._purge(now)
        rows = self.db.all("SELECT l.id, l.name, l.kind, l.lang, l.at, l.paused_at, l.gone_at, count(w.id) total, count(r.word_id) learned FROM my_list l"
                           " LEFT JOIN wordlist_word lw ON lw.list_id=l.id LEFT JOIN my_word w ON w.id=lw.word_id AND w.removed_at IS NULL LEFT JOIN review r ON r.word_id=w.id"
                           " WHERE l.gone_at IS NULL OR l.gone_at>=? GROUP BY l.id ORDER BY l.id", (now - KEEP_S,))
        going = [r["id"] for r in rows if not r["gone_at"] and not r["paused_at"] and r["learned"] < r["total"]]
        plan = self.review.ahead(now=now) if going else {}
        out = []
        for r in rows:
            done = self._last([x["word_id"] for x in self.db.all(
                "SELECT lw.word_id FROM wordlist_word lw JOIN my_word w ON w.id=lw.word_id LEFT JOIN review r ON r.word_id=lw.word_id WHERE lw.list_id=? AND w.removed_at IS NULL AND r.word_id IS NULL",
                (r["id"],))], plan) if r["id"] in going else None
            out.append({k: r[k] for k in ("id", "name", "kind", "lang", "total", "learned")} | {
                "left": r["total"] - r["learned"], "paused": bool(r["paused_at"]), "until": r["gone_at"] + KEEP_S if r["gone_at"] else None, "done": done})
        return out

    # ---- 暫停、移除 ----
    def pause(self, number, on):
        self.db.run("UPDATE wordlist SET paused_at=? WHERE person=me() AND id=? AND gone_at IS NULL", (time.time() if on else None, number))

    def remove(self, number):
        self.db.run("UPDATE wordlist SET gone_at=? WHERE person=me() AND id=? AND gone_at IS NULL", (time.time(), number))

    def restore(self, number):
        """還在不在。"""
        self.db.run("UPDATE wordlist SET gone_at=NULL WHERE person=me() AND id=? AND gone_at>=?", (number, time.time() - KEEP_S))
        return self.db.one("SELECT 1 FROM my_list WHERE id=? AND gone_at IS NULL", (number,)) is not None

    def _purge(self, now):
        """移除滿 30 天的表：沒學過、沒查過、別張表也沒有的字才刪掉。學過的字還用得到使用者附的意思，那樣的表留著、只是看不到。"""
        for r in self.db.all("SELECT id FROM wordlist WHERE gone_at<?", (now - KEEP_S,)):
            with self.db.tx():
                self.db.run("DELETE FROM word WHERE id IN (SELECT word_id FROM wordlist_word WHERE list_id=?) AND NOT EXISTS(SELECT 1 FROM click c WHERE c.word_id=word.id)"
                            " AND NOT EXISTS(SELECT 1 FROM review r WHERE r.word_id=word.id) AND NOT EXISTS(SELECT 1 FROM wordlist_word o WHERE o.word_id=word.id AND o.list_id<>?)", (r["id"], r["id"]))
                self.db.run("DELETE FROM wordlist WHERE id=? AND NOT EXISTS(SELECT 1 FROM wordlist_word lw WHERE lw.list_id=wordlist.id AND lw.zh<>'')", (r["id"],))
