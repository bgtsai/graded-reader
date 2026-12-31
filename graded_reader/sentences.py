"""收藏的句子：每個字都懂、整句看不懂的那種，收起來反覆讀。

存收藏當時的內容（原文、看到的改寫、翻譯），之後書刪掉、重新改寫都不會變。
什麼時候再讀跟單字同一套間隔（review.step），但是自己算自己的，不占每天幾個字的額度。"""
import json
import time

from . import prompts, segment
from .db import dumps
from .review import DAY_S, GOOD, STEPS, day_start, left, step
from .text import tr
from .words import IDLE_FAILS, KEEP_S, TEXT_MAX, BadWord, zh_key

AGAIN, GOT = 0, 1        # 還不懂、看懂了
STATE = ("days", "due", "seen", "known")


class Sentences:
    def __init__(self, db, words, packs, store):
        self.db, self.words, self.packs, self.store = db, words, packs, store

    def _pair(self, d):
        return self.packs.pair(d["lang"]) if d.get("book_id") is None and d.get("lang") else self.words.pair_of(d.get("book_id"))

    # ---- 收藏 ----
    def find(self, text, pair):
        """這一句收藏過沒有：編號，沒有是 None。"""
        r = self.db.one("SELECT id FROM my_saved WHERE key=? AND removed_at IS NULL", (zh_key(text, pair.book),))
        return r and r["id"]

    def add(self, d):
        def text(name, size=TEXT_MAX):
            v = d.get(name, "")
            if not isinstance(v, str):
                raise BadWord(tr("{0} 要是文字", name))
            return segment.normal(v)[:size]
        said, book, n = text("text"), d.get("book_id"), d.get("n")
        if not said:
            raise BadWord(tr("要收藏的句子是空的。"))
        if book is not None and (isinstance(book, bool) or not isinstance(book, int)):
            raise BadWord(tr("book_id 不對"))
        pair = self._pair({"book_id": book, "lang": text("lang", 24)})
        level, shown, key = text("level", 24), text("shown"), zh_key(said, pair.book)
        if level not in pair.levels:
            level = shown = ""
        elif not shown and type(n) is int and n >= 0:   # 點的是原文或翻譯：拿那一段存著的改寫
            got = self.store.get([text("key", 80)], level).get(text("key", 80))
            shown = (got["out"][n] or "") if got and n < len(got["out"]) else ""
        zh = "" if pair.same else text("zh") or (self.words.answer("zh", key) or {"zh": ""})["zh"]
        now = time.time()
        with self.db.tx():
            self._purge(now)
            self.db.run("INSERT INTO saved(person,key,book_id,title,chapter,cfi,lang,text,level,shown,zh,native,added_at) VALUES(me(),?,?,?,?,?,?,?,?,?,?,?,?)"
                        " ON CONFLICT(person,key) DO UPDATE SET removed_at=NULL, added_at=excluded.added_at, book_id=excluded.book_id, title=excluded.title, chapter=excluded.chapter, cfi=excluded.cfi,"
                        " level=CASE WHEN excluded.shown<>'' THEN excluded.level ELSE level END, shown=CASE WHEN excluded.shown<>'' THEN excluded.shown ELSE shown END,"
                        " zh=CASE WHEN excluded.zh<>'' THEN excluded.zh ELSE zh END, native=excluded.native",
                        (key, book, text("title", 500), text("chapter", 500), text("cfi", 1000), pair.book.code, said, level if shown else "", shown, zh, pair.native.code, now))
            return {"id": self.find(said, pair)}

    # ---- 一次處理一句或好幾句 ----
    def remove(self, *ids):
        now = time.time()
        with self.db.tx():
            for i in ids:
                self.db.run("UPDATE saved SET removed_at=? WHERE id=? AND person=me() AND removed_at IS NULL", (now, i))

    def restore(self, *ids):
        """回傳還在的有幾句。"""
        with self.db.tx():
            for i in ids:
                self.db.run("UPDATE saved SET removed_at=NULL WHERE id=? AND person=me()", (i,))
            return sum(self.db.one("SELECT 1 FROM my_saved WHERE id=?", (i,)) is not None for i in ids)

    def purge(self, *ids):
        with self.db.tx():
            for i in ids:
                self.db.run("DELETE FROM saved WHERE id=? AND person=me() AND removed_at IS NOT NULL", (i,))

    def know(self, ids, known):
        with self.db.tx():
            for i in ids:
                self.db.run("UPDATE saved SET known=? WHERE id=? AND person=me()", (int(known), i))

    def _purge(self, now):
        self.db.run("DELETE FROM saved WHERE removed_at<?", (now - KEEP_S,))

    def removed(self):
        self._purge(time.time())
        return [{**r, "until": r["removed_at"] + KEEP_S} for r in self.db.all("SELECT id, text, removed_at FROM my_saved WHERE removed_at IS NOT NULL ORDER BY removed_at DESC, id DESC")]

    # ---- 給頁面 ----
    def _fill(self):
        """收藏時還沒翻好的：別的地方翻好了就抄進來，從此固定。"""
        for r in self.db.all("SELECT id, key FROM my_saved WHERE zh='' AND native=?", (self.packs.native.code,)):
            got = self.words.answer("zh", r["key"])
            if got and got["zh"]:
                self.db.run("UPDATE saved SET zh=? WHERE id=?", (got["zh"], r["id"]))

    def _card(self, r, now):
        book = self.packs.books.get(r["lang"])
        rest = left(r["days"], r["seen"], r["id"])
        state = "known" if r["known"] or not rest else "new" if r["due"] is None else "due" if r["due"] <= now else "learning"
        return {k: r[k] for k in ("id", "text", "level", "shown", "zh", "why", "title", "chapter", "book_id", "cfi", "lang", "added_at", "due", "seen")} | {
            "say": book.say if book else r["lang"], "same": bool(book) and self.packs.pair(r["lang"]).same, "on_shelf": bool(r["on_shelf"]), "left": 0 if state == "known" else rest, "state": state,
            "next": [1, self._next(r)]}

    def _next(self, r):
        return step(r["days"], r["seen"], r["id"], GOOD)

    def _rows(self, where, args=(), order="s.added_at DESC, s.id DESC"):
        return self.db.all(f"SELECT s.*, b.on_shelf FROM my_saved s LEFT JOIN my_book b ON b.id=s.book_id WHERE s.removed_at IS NULL AND {where} ORDER BY {order}", args)

    def all(self):
        now = time.time()
        self._purge(now)
        self._fill()
        return [self._card(r, now) for r in self._rows("1")]

    def one(self, i):
        self._fill()
        rows = self._rows("s.id=?", (i,))
        return self._card(rows[0], time.time()) if rows else None

    # ---- 反覆讀 ----
    def queue(self, lang="", now=None):
        """今天要讀的：到期的在前，再來是還沒讀過的，先收藏的先讀。"""
        now = now or time.time()
        self._fill()
        cards = [self._card(r, now) for r in self._rows("s.known=0 AND (s.due IS NULL OR s.due<=?) AND ? IN ('',s.lang)", (now, lang), "s.due IS NULL, s.due, s.added_at, s.id")]
        later = self.db.one("SELECT min(due) t FROM my_saved WHERE removed_at IS NULL AND known=0 AND due>? AND ? IN ('',lang)", (now, lang))["t"]
        soon = self.db.one("SELECT count(*) n FROM my_saved WHERE removed_at IS NULL AND known=0 AND due>? AND due<? AND ? IN ('',lang)", (now, day_start(later) + DAY_S, lang))["n"] if later else 0
        return {"cards": cards, "total": self.db.one("SELECT count(*) n FROM my_saved WHERE removed_at IS NULL")["n"],
                "langs": [r["lang"] for r in self.db.all("SELECT DISTINCT lang FROM my_saved WHERE removed_at IS NULL ORDER BY lang")], "next": {"at": later, "count": soon}}

    def grade(self, i, grade, now=None):
        """回傳 {log, card}；已經移除是 None。還不懂＝明天再讀、間隔從頭來。"""
        now = now or time.time()
        with self.db.tx():
            r = self.db.one("SELECT * FROM my_saved WHERE id=? AND removed_at IS NULL", (i,))
            if not r:
                return None
            days = self._next(r) if grade == GOT else 1
            log = self.db.run("INSERT INTO saved_log(saved_id,at,grade,before) VALUES(?,?,?,?)", (i, now, grade, dumps({k: r[k] for k in STATE})))
            self.db.run("UPDATE saved SET days=?, due=?, seen=seen+1, known=0 WHERE id=?", (days, day_start(now) + days * DAY_S, i))
        return {"log": log, "card": self.one(i)}

    def undo(self, log):
        """收回一次，只收得回那一句最後的一次。"""
        with self.db.tx():
            r = self.db.one("SELECT l.* FROM saved_log l JOIN my_saved s ON s.id=l.saved_id WHERE l.id=? AND l.id=(SELECT max(id) FROM saved_log WHERE saved_id=l.saved_id)", (log,))
            if not r:
                return None
            was = json.loads(r["before"])
            self.db.run("UPDATE saved SET days=?, due=?, seen=?, known=? WHERE id=?", (*(was[k] for k in STATE), r["saved_id"]))
            self.db.run("DELETE FROM saved_log WHERE id=?", (log,))
        return self.one(r["saved_id"])

    # ---- 難在哪裡 ----
    def why(self, i, rewriter, again=False):
        """問過一次就存起來；again＝再問一次。這一句不在了是 None。"""
        r = self.db.one("SELECT * FROM my_saved WHERE id=? AND removed_at IS NULL", (i,))
        pair = r and self.words._pair(r["lang"])
        if not pair:
            return None
        if not r["why"] or again:
            raw = rewriter.ask(prompts.why(self.words.prompts.system(prompts.WHY, pair), r["text"], r["shown"], r["zh"]), 500, slot="why", book_id=r["book_id"])
            points = [self.words._clean(x.strip().lstrip("-*•‧・ "), pair) for x in raw.strip().splitlines()]
            said = "\n".join(x for x in points if x)
            if said:
                self.db.run("UPDATE saved SET why=? WHERE id=?", (said, i))
        return self.one(i)

    # ---- 模型閒著時 ----
    def idle_job(self, model, people):
        """補一句還沒有的翻譯。沒有要補的是 None。"""
        for r in self.db.all(f"SELECT key, text, book_id, lang, person FROM saved WHERE zh='' AND removed_at IS NULL AND native=? AND person IN ({','.join(str(int(p)) for p in people)}) ORDER BY id DESC LIMIT 50", (self.packs.native.code,)):
            pair = self.words._pair(r["lang"])
            if pair and not pair.same and not self.words.answer("zh", r["key"]) and self.words._fails.get(r["key"], 0) < IDLE_FAILS:
                return self.words.sentence_job(r["key"], r["text"], r["book_id"], pair, r["person"], model)
        return None
