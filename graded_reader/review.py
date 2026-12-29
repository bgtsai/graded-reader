"""單字複習。一個字一筆目前的進度（review），每答一次記一筆（review_log）。

間隔：第一次記得 2 天，之後每次乘 2.3；有點難至少 1 天、乘 1.2；忘了就從頭來，10 分鐘後同一輪再考。
到期算在「那一天」（凌晨 4 點換日），不會因為昨天晚上才答、今天早上就說還沒到。"""
import heapq
import json
import random
import time

from .db import dumps

AGAIN_S = 600
DAY_S = 86400
MAX_DAYS = 365
NEW_DAY_HOUR = 4
FORGOT, HARD, GOOD = 0, 1, 2
WAYS = ("read", "type")     # 單字卡的兩種；短文記成 story（story.py）
STEPS = 5           # 從新字開始，連續記得這麼多次就算熟了
MATURE_DAYS = 35     # 隔這麼多天以上算熟了。配合上面的間隔，新字剛好 STEPS 次；改 step() 的倍數要一起重算
SURE_DAYS = 10       # 隔這麼多天還記得的算很熟：用單字卡看一眼；新的、快忘的寫進短文（story.py）
AHEAD_DAYS = 3650    # 估單字表哪天學完，最多往後推幾天
MERGE_S = 600       # 讀書時連著點同一個字好幾下，只算忘了一次


def day_start(now):
    """這一天從什麼時候開始（當地凌晨 4 點）。"""
    t = time.localtime(now - NEW_DAY_HOUR * 3600)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, NEW_DAY_HOUR, 0, 0, 0, 0, -1))


def step(days, seen, word_id, grade):
    """答完之後隔幾天。0＝這一輪再考。差一點點錯開，同一天加的字才不會永遠同一天到期；同樣的輸入一定得到同樣的結果，按鈕上寫的才會準。"""
    if grade == FORGOT:
        return 0
    n = max(1, days * 1.2) if grade == HARD else max(2, days * 2.3)
    if n >= 4:
        n *= random.Random(f"{word_id}-{seen}-{grade}").uniform(0.9, 1.1)
    return min(MAX_DAYS, round(n))


def left(days, seen, word_id):
    """離熟了還要連續記得幾次。0＝熟了。照真正的間隔往後推，畫面上寫的次數才會跟實際一樣。"""
    n = 0
    while days < MATURE_DAYS and n < STEPS:
        days, seen, n = step(days, seen, word_id, GOOD), seen + 1, n + 1
    return n


def sure(r, now):
    """很熟的字。過期太久（超過原本隔的天數）的不算，多半快忘了。"""
    return bool(r["days"] and r["days"] >= SURE_DAYS and now - r["due"] < r["days"] * DAY_S)


def turns(books, lists, met, listed, room):
    """新字兩邊輪流：讀書收藏的、單字表的。met、listed＝今天已經學了幾個；一邊沒有了就都給另一邊。"""
    out, a, b = [], 0, 0
    while len(out) < room and (a < len(books) or b < len(lists)):
        if b >= len(lists) or a < len(books) and met + a <= listed + b:
            out.append(books[a])
            a += 1
        else:
            out.append(lists[b])
            b += 1
    return out


class Review:
    def __init__(self, db, settings, words):
        self.db, self.settings, self.words = db, settings, words
        self.stories = None      # 由外面接上：短文（story.py），單字表的字從讀過的短文裡拿例句

    # ---- 有哪些要考 ----
    def _rows(self, where, args=(), order="r.due, w.id", join=""):
        return self.db.all("SELECT w.id, w.word, w.ipa, w.lang, w.zh, r.word_id AS started, r.days, r.due, r.seen, r.known,"
                           " (SELECT count(*) FROM click c WHERE c.word_id=w.id) AS clicks,"
                           " (SELECT lw.zh FROM wordlist_word lw WHERE lw.word_id=w.id AND lw.zh<>'' ORDER BY lw.list_id LIMIT 1) AS own FROM my_word w LEFT JOIN review r ON r.word_id=w.id"
                           f"{join} WHERE w.removed_at IS NULL AND {where} ORDER BY {order}", args)

    # 一天總共考 review_day 個字：先排到期的，有空位才放新字。答過的不管再考幾次都只佔一個位子；漏掉的那幾天不會加到今天。
    def _today(self, now):
        """今天答過的字，與其中從今天開始學的有幾個：{字}, 讀書收藏的, 單字表的。"""
        rows = self.db.all("SELECT word_id, max(before='null') fresh, EXISTS(SELECT 1 FROM click c WHERE c.word_id=l.word_id) met"
                           " FROM review_log l WHERE word_id IN (SELECT id FROM my_word) AND way<>'book' AND at>=? GROUP BY word_id", (day_start(now),))
        return {r["word_id"] for r in rows}, sum(r["fresh"] and r["met"] for r in rows), sum(r["fresh"] and not r["met"] for r in rows)

    def _more(self, now):
        got = self.settings.get("review_more")
        return got["n"] if got.get("day") == day_start(now) and isinstance(got.get("n"), int) else 0

    def more(self, n, now=None):
        """今天多學幾個。只算今天。中途把總量調少的，已經答過的可能比總量多，要從答過的往上加。"""
        now = now or time.time()
        over = len(self._today(now)[0]) - self.settings.get("review_day")
        self.settings.update({"review_more": {"day": day_start(now), "n": max(self._more(now), over) + n}})

    def _plan(self, now, lang=""):
        """今天還要考的：{again 剛剛忘了的, due 到期的, fresh 新的, over 到期但今天排不下的有幾個, waiting 還沒開始學的有幾個}。
        位子是所有語言一起算；lang＝只拿這種語言的。"""
        done, met, listed = self._today(now)
        due = self._rows("r.known=0 AND (r.due<=? OR r.days=0)", (now,), "r.due, w.id")
        again, rest = [r for r in due if r["id"] in done], [r for r in due if r["id"] not in done]
        room = max(0, self.settings.get("review_day") + self._more(now) - len(done))
        ripe = rest[:room]
        books = self._rows("r.word_id IS NULL AND EXISTS(SELECT 1 FROM click c WHERE c.word_id=w.id)", order="clicks DESC, w.added_at DESC, w.id DESC")
        lists = self._listed()
        fresh = turns(books, lists, met, listed, room - len(ripe))
        mine = lambda rows: [r for r in rows if lang in ("", r["lang"])]
        return {"again": mine(again), "due": mine(ripe), "fresh": mine(fresh), "over": len(mine(rest[room:])), "waiting": len(mine(books)) + len(mine(lists)) - len(mine(fresh))}

    def _listed(self):
        """單字表裡還沒開始學、讀書時也沒查過的，照表的順序；暫停、移除的表不算。同一個字在兩張表裡只算一次。"""
        out = {}
        for r in self._rows("r.word_id IS NULL AND l.gone_at IS NULL AND l.paused_at IS NULL AND NOT EXISTS(SELECT 1 FROM click c WHERE c.word_id=w.id)",
                            order="l.id, lw.n", join=" JOIN wordlist_word lw ON lw.word_id=w.id JOIN my_list l ON l.id=lw.list_id"):
            out.setdefault(r["id"], r)
        return list(out.values())

    def ahead(self, more=(), now=None):
        """每個還沒開始的字大約哪一天會開始學：{字: 時間}。從今天起一天一天照真的排法推，每個字都當成記得；more＝正要匯入的字。
        只推到單字表的字都開始為止，推不到的不在裡面。"""
        now = now or time.time()
        done, met, listed = self._today(now)
        books = [r["id"] for r in self._rows("r.word_id IS NULL AND EXISTS(SELECT 1 FROM click c WHERE c.word_id=w.id)", order="clicks DESC, w.added_at DESC, w.id DESC")]
        met_ids = set(books)
        lists = list(dict.fromkeys([*(r["id"] for r in self._listed()), *(i for i in more if i not in met_ids)]))
        wait = {r["word_id"] for r in self.db.all("SELECT lw.word_id FROM wordlist_word lw JOIN my_list l ON l.id=lw.list_id WHERE l.gone_at IS NULL AND l.paused_at IS NULL")} & met_ids | set(lists) | set(more)
        due = [(r["due"], r["word_id"], r["days"], r["seen"]) for r in self.db.all("SELECT r.* FROM review r JOIN my_word w ON w.id=r.word_id WHERE w.removed_at IS NULL AND r.known=0")]
        heapq.heapify(due)
        ours, out, a, b, day = set(lists), {}, 0, 0, day_start(now)
        room = max(0, self.settings.get("review_day") + self._more(now) - len(done))
        for _ in range(AHEAD_DAYS):
            again = []
            while due and due[0][0] < day + DAY_S and (room > 0 or due[0][1] in done):
                _, i, days, seen = heapq.heappop(due)
                room -= i not in done
                days = step(days, seen, i, GOOD)
                again.append((day + days * DAY_S, i, days, seen + 1))
            for i in turns(books[a:a + room], lists[b:b + room], met, listed, room):
                a, b = a + (i not in ours), b + (i in ours)
                out[i] = max(day, now)
                wait.discard(i)
                days = step(0, 0, i, GOOD)
                again.append((day + days * DAY_S, i, days, 1))
            for x in again:
                heapq.heappush(due, x)
            if not wait:
                break
            day, room, done, met, listed = day + DAY_S, self.settings.get("review_day"), (), 0, 0
        return out

    def counts(self, now=None):
        p = self._plan(now or time.time())
        return {"due": len(p["due"]) + len(p["again"]), "new": len(p["fresh"])}

    def queue(self, lang="", now=None):
        """這一輪要考的，照順序：到期的、新的，剛剛忘了的在最後。quick＝用單字卡看一眼就好，不寫進短文：很熟的，與剛剛忘了的（再寫一篇又要等）。lang＝只考這種語言的字；langs＝單詞本裡有哪幾種。"""
        now = now or time.time()
        p = self._plan(now, lang)
        later = self.db.one("SELECT min(r.due) t FROM review r JOIN my_word w ON w.id=r.word_id WHERE w.removed_at IS NULL AND r.known=0 AND r.due>? AND ? IN ('',w.lang)", (now, lang))["t"]
        soon = 0
        if later is not None:
            soon = self.db.one("SELECT count(*) n FROM review r JOIN my_word w ON w.id=r.word_id WHERE w.removed_at IS NULL AND r.known=0 AND r.due>? AND r.due<? AND ? IN ('',w.lang)",
                               (now, day_start(later) + DAY_S, lang))["n"]
        shown = self.db.one("SELECT count(*) n FROM my_word w WHERE w.removed_at IS NULL AND (EXISTS(SELECT 1 FROM click c WHERE c.word_id=w.id) OR EXISTS(SELECT 1 FROM review r WHERE r.word_id=w.id)"
                            " OR EXISTS(SELECT 1 FROM wordlist_word lw JOIN my_list l ON l.id=lw.list_id WHERE lw.word_id=w.id AND l.gone_at IS NULL))")["n"]
        return {"cards": [{**self.card(r), "quick": sure(r, now)} for r in p["due"] + p["fresh"]] + [{**self.card(r), "quick": True} for r in p["again"]],
                "words": shown,
                "langs": [r["lang"] for r in self.db.all("SELECT DISTINCT lang FROM my_word WHERE removed_at IS NULL ORDER BY lang")],
                "waiting": p["waiting"], "over": p["over"], "next": {"at": later, "count": soon}}

    def card(self, r):
        """一張卡片。例句每次換一句，學的是字，不是背下那一句。"""
        seen = r["seen"] or 0
        said = [c for c in self.words.detail(r["id"]) if c["shown"]]
        c = said[seen % len(said)] if said else self.stories.met(r["id"], seen) if self.stories else {}
        zh = r["own"] or r["zh"] or next((x["sense"] for x in said if x["sense"]), "") or self.words.meaning(r["word"], r["lang"])
        book = self.words.packs.books.get(r["lang"])
        return {"id": r["id"], "word": r["word"], "lang": r["lang"], "say": book.say if book else r["lang"], "ipa": r["ipa"], "zh": zh, "from_model": not (r["own"] or r["zh"]), "clicks": r["clicks"], "new": r["started"] is None, "due": r["due"], "days": r["days"] or 0,
                "next": [step(r["days"] or 0, seen, r["id"], g) for g in (FORGOT, HARD, GOOD)],
                "seen": {k: c.get(k) for k in ("surface", "shown", "zh", "sense", "title", "chapter", "book_id", "cfi", "on_shelf")} if c else None}

    def _one(self, word_id):
        rows = self._rows("w.id=?", (word_id,))
        return self.card(rows[0]) if rows else None

    # ---- 答題 ----
    def _state(self, word_id):
        return self.db.one("SELECT r.* FROM review r JOIN my_word w ON w.id=r.word_id WHERE r.word_id=?", (word_id,))

    def _put(self, word_id, days, due, seen, known, at):
        self.db.run("INSERT INTO review VALUES(?,?,?,?,?,?) ON CONFLICT(word_id) DO UPDATE SET days=excluded.days, due=excluded.due, seen=excluded.seen, known=excluded.known, at=excluded.at",
                    (word_id, days, due, seen, known, at))

    def _log(self, word_id, way, grade, before, now):
        return self.db.run("INSERT INTO review_log(word_id,at,way,grade,before) VALUES(?,?,?,?,?)", (word_id, now, way, grade, dumps(before)))

    def grade(self, word_id, grade, way, now=None):
        """回傳 {log, card}；這個字已經移除就回傳 None。log 給〔上一題〕用。"""
        now = now or time.time()
        with self.db.tx():
            if not self.db.one("SELECT 1 FROM my_word WHERE id=? AND removed_at IS NULL", (word_id,)):
                return None
            old = self._state(word_id)
            seen = old["seen"] if old else 0
            days = step(old["days"] if old else 0, seen, word_id, grade)
            log = self._log(word_id, way, grade, old, now)
            self._put(word_id, days, day_start(now) + days * DAY_S if days else now + AGAIN_S, seen + 1, 0, now)
        return {"log": log, "card": self._one(word_id)}

    def undo(self, log):
        """收回一次作答，只收得回那個字最後的一次。"""
        with self.db.tx():
            r = self.db.one("SELECT * FROM review_log WHERE id=? AND word_id IN (SELECT id FROM my_word) AND id=(SELECT max(id) FROM review_log WHERE word_id=(SELECT word_id FROM review_log WHERE id=?))", (log, log))
            if not r:
                return None
            old = json.loads(r["before"])
            if old:
                self._put(old["word_id"], old["days"], old["due"], old["seen"], old["known"], old["at"])
            else:
                self.db.run("DELETE FROM review WHERE word_id=?", (r["word_id"],))
            self.db.run("DELETE FROM review_log WHERE id=?", (log,))
        return self._one(r["word_id"])

    def met(self, word_id, now=None):
        """讀書時又查了這個字：開始複習過的（或說已經會了的）就當成忘了，馬上排回來。還沒開始複習的不用管。"""
        now = now or time.time()
        old = self._state(word_id)
        if not old or (not old["known"] and (old["days"] == 0 or now - old["at"] < MERGE_S)):
            return
        self._log(word_id, "book", FORGOT, old, now)
        self._put(word_id, 0, now, old["seen"], 0, now)

    def know(self, ids, known, now=None):
        """已經會了：留在單詞本，不再考。取消時回到原本的進度，從來沒複習過的就當新字。"""
        now = now or time.time()
        with self.db.tx():
            for i in ids:
                old = self._state(i)
                if known:
                    if self.db.one("SELECT 1 FROM my_word WHERE id=?", (i,)):
                        self._put(i, old["days"] if old else 0, old["due"] if old else 0, old["seen"] if old else 0, 1, old["at"] if old else 0)
                elif old and old["seen"]:
                    self.db.run("UPDATE review SET known=0 WHERE word_id=?", (i,))
                elif old:
                    self.db.run("DELETE FROM review WHERE word_id=?", (i,))

    def states(self, now=None):
        """單詞本用：{字: 狀態}。new 還沒開始／due 該複習／learning 學習中／known 已經會了"""
        now = now or time.time()
        return {r["word_id"]: {"state": "known" if r["known"] else "due" if r["due"] <= now or not r["days"] else "learning", "due": r["due"],
                               "left": left(r["days"], r["seen"], r["word_id"])}
                for r in self.db.all("SELECT r.* FROM review r JOIN my_word w ON w.id=r.word_id")}
