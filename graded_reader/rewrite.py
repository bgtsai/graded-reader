"""改寫排程。頁面送來「目前在哪、後面幾頁是哪些段落」，這裡決定先改哪些、什麼時候中斷、結果怎麼存。

一次請求（一批）是一串句子，單位是（段落, 第幾句）。寫好的句子馬上放進 partial，
所以隨時可以中斷：之後從沒寫完的那句接著做，不會白做。"""
import json
import re
import threading
import time
import traceback

from . import checks, heading, prompts, quotes, segment, who
from .db import dumps
from .doubt import Doubt, ask as again
from .llm import Cancelled, Down, Hung, ModelError, Numbered
from .mix import Mix, messages as mix_messages
from .packs import aim, mixed, translated
from .text import mark, tr

ONE_REQUEST_WORDS = 800   # 一次最多送這麼多字（8192 token 裝得下，超長的段落分幾次）
PARTIAL_MAX = 400
FAILS_MAX = 2             # 同一段連續失敗這麼多次就先跳過，等使用者按〔重試〕
GONE_S = 15               # 頁面關掉這麼久就不再替它預先改寫；重新整理不算
KEEP_S = 30 * 86400       # 使用者刪掉的放這麼久，之後才真的刪
DEFAULT_RATE = 19 / 350   # 每個原文字要幾秒，還沒有紀錄時用（實測 350 字 19 秒）


class NotReady(Exception):
    pass


SUPERSEDED = mark("已經改問別的了。")


class Superseded(Exception):
    pass


class BadPlan(ValueError):
    pass


class Store:
    """做好的。rewrite＝大家共用的，rewrite_own＝只給一個人看的（own＝那個人的編號，0＝共用）。
    自己那一份：gone_at＝刪掉了，shared_at＝換成大家共用了（rewrite 裡那一份就是它）；兩個都空的才拿來看。"""
    def __init__(self, db, said):
        self.db, self.prompts = db, said
        old = time.time() - KEEP_S
        db.run("DELETE FROM rewrite_bin WHERE gone_at<?", (old,))
        db.run("DELETE FROM rewrite_own WHERE gone_at<?", (old,))

    def _counts(self, level, pair):
        """共用的哪些算做好了：(SQL 條件, 參數)。使用者改了提示詞、按了〔重做〕的，只算新的提示詞做的；主人之後換上去的那一份也算。"""
        only = self.prompts.only(level, pair, 0)
        if not only:
            return "1", ()
        return ("(prompt=? OR EXISTS(SELECT 1 FROM rewrite_own o WHERE o.person=? AND o.key=rewrite.key AND o.level=rewrite.level AND o.model=rewrite.model AND o.prompt=rewrite.prompt AND o.shared_at>?))",
                (only, who.FIRST, self.prompts.since(level, pair)))

    def have(self, keys, level, pair):
        """哪些段落共用的算做好了。"""
        fits, args = self._counts(level, pair)
        return {r["key"] for r in self._in(f"SELECT DISTINCT key FROM rewrite WHERE {fits} AND level=? AND key IN ({{}})", keys, level, args)}

    def all(self, level, pair):
        fits, args = self._counts(level, pair)
        return {r["key"] for r in self.db.all(f"SELECT DISTINCT key FROM rewrite WHERE {fits} AND level=?", (*args, level))}

    def made(self, level, only=None, own=0):
        """有這一級的段落；only＝只算這個版本的提示詞做的。"""
        table, more, args = ("rewrite_own", " AND person=? AND gone_at IS NULL AND shared_at IS NULL", (own,)) if own else ("rewrite", "", ())
        return {r["key"] for r in self.db.all(f"SELECT DISTINCT key FROM {table} WHERE level=?{more}{' AND prompt=?' if only else ''}", (level, *args, *([only] if only else [])))}

    def older(self, level, prompt, own=0):
        """有這一級、但不是用這個版本的提示詞做的段落。own＝連這個人自己的一起看。"""
        every, new = self.made(level), self.made(level, prompt)
        if own:
            every, new = every | self.made(level, None, own), new | self.made(level, prompt, own)
        return every - new

    def get(self, keys, level, model="", prompt="", own=None):
        """自己的優先，再來是共用的。同一邊有好幾份時：有目前模型與提示詞的就用它，沒有就用最新的一份；不因為換了模型就變回沒改寫。own 沒寫＝現在這個人。"""
        own, best = who.me() if own is None else own, {}
        found = [(0, r) for r in self._in("SELECT * FROM rewrite WHERE level=? AND key IN ({}) ORDER BY at", keys, level)]
        if own:
            found += [(1, r) for r in self._in("SELECT * FROM rewrite_own WHERE person=? AND gone_at IS NULL AND shared_at IS NULL AND level=? AND key IN ({}) ORDER BY at", keys, level, (own,))]
        for mine, r in found:
            rank = (mine, r["model"] == model and r["prompt"] == prompt, r["at"])
            if r["key"] not in best or rank >= best[r["key"]][0]:
                best[r["key"]] = (rank, r)
        return {k: {"out": json.loads(r["out"]), "model": r["model"], "prompt": r["prompt"], "current": rank[1], "mine": bool(rank[0])} for k, (rank, r) in best.items()}

    # ---- 使用者刪掉的：放 30 天，可以復原 ----
    def drop(self, keys, level, own=0):
        now = time.time()
        if own:
            return self._in("UPDATE rewrite_own SET gone_at=? WHERE person=? AND gone_at IS NULL AND shared_at IS NULL AND level=? AND key IN ({})", keys, level, (now, own))
        with self.db.tx():
            self._in("INSERT OR REPLACE INTO rewrite_bin(key,level,model,prompt,out,at,gone_at) SELECT key,level,model,prompt,out,at,? FROM rewrite WHERE level=? AND key IN ({})", keys, level, (now,))
            self._in("DELETE FROM rewrite WHERE level=? AND key IN ({})", keys, level)

    def undrop(self, keys, level, own=0):
        """刪掉之後又做好的留新的。"""
        if own:
            return self._in("UPDATE rewrite_own SET gone_at=NULL WHERE person=? AND gone_at IS NOT NULL AND level=? AND key IN ({})", keys, level, (own,))
        with self.db.tx():
            self._in("INSERT OR IGNORE INTO rewrite SELECT key,level,model,prompt,out,at FROM rewrite_bin WHERE person IS NULL AND level=? AND key IN ({})", keys, level)
            self._in("DELETE FROM rewrite_bin WHERE person IS NULL AND level=? AND key IN ({})", keys, level)

    def dropped(self, keys, level, own=0):
        """使用者刪掉、還能復原的；換成別人那一份時換下來的不算。"""
        gone = {r["key"] for r in self._in("SELECT DISTINCT key FROM rewrite_bin WHERE person IS NULL AND level=? AND key IN ({})", keys, level)}
        return gone | {r["key"] for r in self._in("SELECT DISTINCT key FROM rewrite_own WHERE person=? AND gone_at IS NOT NULL AND level=? AND key IN ({})", keys, level, (own,))} if own else gone

    # ---- 自己的那一份換成大家共用 ----
    def share(self, keys, level, own, model, prompt):
        """回傳換了哪幾段。共用的原本那份放進回收桶，寫著是換誰的，30 天內換得回來。"""
        now, mine = time.time(), {k: r for k, r in self.get(keys, level, model, prompt, own).items() if r["mine"]}
        with self.db.tx():
            self._in("INSERT OR REPLACE INTO rewrite_bin(key,level,model,prompt,out,at,gone_at,person) SELECT key,level,model,prompt,out,at,?,? FROM rewrite WHERE level=? AND key IN ({})", mine, level, (now, own))
            self._in("DELETE FROM rewrite WHERE level=? AND key IN ({})", mine, level)
            for k, r in mine.items():
                self.db.run("INSERT INTO rewrite SELECT key,level,model,prompt,out,at FROM rewrite_own WHERE person=? AND key=? AND level=? AND model=? AND prompt=?", (own, k, level, r["model"], r["prompt"]))
            self._in("UPDATE rewrite_own SET shared_at=? WHERE person=? AND gone_at IS NULL AND shared_at IS NULL AND level=? AND key IN ({})", mine, level, (now, own))
        return set(mine)

    def unshare(self, keys, level, own):
        """換回來：大家看原本的，自己看自己的。"""
        old = time.time() - KEEP_S
        mine = {r["key"] for r in self._in("SELECT DISTINCT key FROM rewrite_own WHERE person=? AND shared_at>? AND level=? AND key IN ({})", keys, level, (own, old))}
        with self.db.tx():
            self._in("DELETE FROM rewrite WHERE EXISTS(SELECT 1 FROM rewrite_own o WHERE o.person=? AND o.key=rewrite.key AND o.level=rewrite.level AND o.model=rewrite.model AND o.prompt=rewrite.prompt AND o.shared_at>?) AND level=? AND key IN ({})", mine, level, (own, old))
            self._in("INSERT OR IGNORE INTO rewrite SELECT key,level,model,prompt,out,at FROM rewrite_bin WHERE person=? AND level=? AND key IN ({})", mine, level, (own,))
            self._in("DELETE FROM rewrite_bin WHERE person=? AND level=? AND key IN ({})", mine, level, (own,))
            self._in("UPDATE rewrite_own SET shared_at=NULL WHERE person=? AND shared_at>? AND level=? AND key IN ({})", mine, level, (own, old))
        return mine

    def owned(self, level, own):
        """自己那一份的段落：(只有自己看得到的, 刪掉還能復原的, 換成大家共用還能換回來的)。"""
        live, gone, given = set(), set(), set()
        for r in self.db.all("SELECT key, gone_at, shared_at FROM rewrite_own WHERE person=? AND level=?", (own, level)):
            if r["gone_at"]:
                gone.add(r["key"])
            elif not r["shared_at"]:
                live.add(r["key"])
            elif r["shared_at"] > time.time() - KEEP_S:
                given.add(r["key"])
        return live, gone - live, given - live

    def _in(self, sql, keys, level, first=()):
        """段落很多時分批問；first＝排在 level 前面的參數。"""
        keys = list(dict.fromkeys(keys))
        out = []
        for i in range(0, len(keys), 500):
            part = keys[i:i + 500]
            out += self.db.all(sql.format(",".join("?" * len(part))), (*first, level, *part))
        return out

    def save(self, key, level, model, prompt, out, own=0):
        if own:
            return self.db.run("INSERT INTO rewrite_own(person,key,level,model,prompt,out,at) VALUES(?,?,?,?,?,?,?)"
                               " ON CONFLICT(person,key,level,model,prompt) DO UPDATE SET out=excluded.out, at=excluded.at, gone_at=NULL, shared_at=NULL", (own, key, level, model, prompt, dumps(out), time.time()))
        return self.db.run("INSERT INTO rewrite(key,level,model,prompt,out,at) VALUES(?,?,?,?,?,?)"
                    " ON CONFLICT(key,level,model,prompt) DO UPDATE SET out=excluded.out, at=excluded.at", (key, level, model, prompt, dumps(out), time.time()))

    def log(self, system, **row):
        names = ",".join(row)
        self.db.run("INSERT OR IGNORE INTO prompt VALUES(?,?)", (row["prompt"], system))
        return self.db.run(f"INSERT INTO batch({names}) VALUES({','.join('?' * len(row))})",
                           [v if isinstance(v, (str, int, float, type(None))) else dumps(v) for v in row.values()])


class Plan:
    """頁面送來的一份狀態。level＝選的難度，show＝畫面上要哪幾樣（改寫、中文）。"""
    def __init__(self, d, pair_of):
        """pair_of(書號)＝這本書的語言＋母語。"""
        def bad(why):
            raise BadPlan(why)
        self.client = str(d.get("client", ""))[:100]
        self.book_id = d.get("book_id") if isinstance(d.get("book_id"), int) else None
        self.pair = pair_of(self.book_id)
        self.level = d.get("level")
        if not self.pair.can(self.level):
            bad(tr("level 不對"))
        show = d.get("show", ["simple"])
        if not isinstance(show, list) or not show or not all(x in ("simple", "zh") for x in show):
            bad(tr("show 不對"))
        # 畫面上最多兩份：simple 是第 1 格（level）、zh 是第 2 格（other，沒給＝母語的翻譯），各自可以是任何一份（語言＋難度）
        self.other = d.get("other") or self.pair.tag
        if d.get("other") and not self.pair.can(self.other):
            bad(tr("level 不對"))
        # 前面的先做：改寫能讓人先讀下去，中文隨後補
        self.show = list(dict.fromkeys(lv for name, lv in (("simple", self.level), ("zh", self.other)) if name in show and self.pair.can(lv)))
        if not self.show:
            bad(tr("這本書就是母語寫的，沒有翻譯"))
        self.title = str(d.get("title", ""))[:300]
        self.before = str(d.get("before", ""))[-5000:]
        paras, pages = d.get("paras"), d.get("pages")
        if not isinstance(paras, list) or len(paras) > 1000 or not isinstance(pages, list) or not pages:
            bad(tr("paras 或 pages 不對"))
        self.paras = []
        for p in paras:
            if not isinstance(p, dict) or not isinstance(p.get("text"), str) or len(p["text"]) > 100_000:
                bad(tr("段落不對"))
            sents = segment.sentences(p["text"], self.pair.book)
            self.paras.append({"key": segment.key_of(p["text"], self.pair.book), "text": segment.normal(p["text"]), "sents": sents,
                               "words": segment.words(p["text"], self.pair.book), "chapter": str(p.get("chapter", ""))[:300]})
        for page in pages:
            if not isinstance(page, list) or not all(isinstance(i, int) and 0 <= i < len(paras) for i in page):
                bad(tr("pages 裡的段落編號不對"))
        self.pages = pages
        self.at = 0.0

    def worth(self, i, level):
        """太短的不用改寫，但翻中文時一個字也要翻。"""
        return self.paras[i]["words"] >= (1 if translated(level) else segment.MIN_WORDS)

    def order(self, s):
        """[(階段, 難度, 段落編號)]，前面的先做。"""
        out, seen = [], set()

        def add(stage, level, pages):
            for page in pages:
                for i in page:
                    if (level, i) not in seen and self.worth(i, level):
                        seen.add((level, i))
                        out.append((stage, level, i))
        first = s["pages_first"]

        def shown(stage, pages):
            for page in pages:  # 一頁一頁備齊，中文不會等到所有頁都改寫完才開始
                for lv in self.show:
                    if need := self.pair.needs(lv):  # 練單字換在翻譯上：翻譯先做
                        add(stage, need, [page])
                    add(stage, lv, [page])
        shown("now", self.pages[:1])
        shown("next", self.pages[1:1 + first])
        levels = self.pair.near(self.level)
        at = levels.index(self.level)
        for d in range(1, (s["near_levels"] if self.level in self.show else 0) + 1):
            for j in (at - d, at + d):
                if 0 <= j < len(levels):
                    add("near", levels[j], self.pages[:1 + s["near_pages"]])
        shown("stock", self.pages[1 + first:1 + s["pages_stock"]])
        return out


class Ask:
    """查字、整句翻譯：插隊，做完把答案交回去。slot＝同一個地方問的，新的來了舊的就不用做。
    on_done＝模型閒著時自己找的事，不是有人在等。person＝誰問的，None＝沒有特別是誰（閒著時補的）。meek＝有人在等，但要寫很久：查字、改寫來了就先讓（story.py 自己再排）。"""
    def __init__(self, messages, max_tokens, slot=None, on_done=None, note=None):
        self.messages, self.max_tokens, self.slot, self.on_done = messages, max_tokens, slot, on_done
        self.person = None if on_done else who.me()
        self.note, self.meek = {"kind": "ask", **(note or {})}, on_done is not None or slot == "story"
        self.done = threading.Event()
        self.answer = self.error = None
        self.dropped = False


class Own:
    """一個人對某一級的看法：哪些段落對他來說算做好了。只有他自己的規矩跟大家不同時才有東西。"""
    def __init__(self, store, level, person, text, only):
        self.text, self.only = text, only          # 有自己的提示詞、自己說要重做的版本
        self.keys = store.made(level, only, person)
        self.old = store.made(level, None, person) - self.keys                              # 自己有，但要重做的
        self.plus = store.made(level, only) - self.old if text or only else None            # 共用的哪些算數；None＝照大家的

    def shared(self, key, version):
        """共用的多做好一段。"""
        if self.plus is not None and key not in self.old and self.only in (None, version):
            self.plus.add(key)


class Lane:
    """一個模型一條線：自己的執行緒、自己手上的一批。要做什麼、做好的存在哪裡是大家共用的。
    第 0 條是使用者選的模型來源，永遠都在；之後的由 join() 加進來。"""
    def __init__(self, engine):
        self.engine = engine
        self.new = None           # 換模型來源：等手上這一批停下來才換
        self.taken = False        # 手上有事
        self.running = None       # 正在做的一批
        self.main = {}            # 在做什麼（給書架看的）
        self.idling = ""          # idle＝正在做閒著時找的事，誰來都讓；meek＝在寫短文，讓查字與改寫
        self.call = None
        self.why = ""             # 中斷原因
        self.gone = False
        self.thread = None

    @property
    def source(self):
        return self.new or self.engine

    @property
    def free(self):
        """馬上就能接新的事：沒事做，或手上的剛被中斷。"""
        return self.engine.ready and not self.gone and (not self.taken or self.call is not None and self.call.cancelled)

    def holds(self, key, level, own):
        return self.running is not None and (key, level, own) in self.running["busy"]

    def cheap(self):
        """要請一條線讓開時先挑哪一條：數字小的先。"""
        if self.idling:
            return 0 if self.idling == "idle" else 1
        return {"book": 2, "stock": 3, "near": 4, "next": 5}.get(self.running["stage"], 6) if self.running else 7


class Seat:
    """一台裝置正在看的地方。同一台裝置開好幾頁時，最後翻頁的那一頁算數。"""
    def __init__(self):
        self.plan = self.next = None
        self.served = 0           # 上次輪到它是第幾次，小的先


STAGES = ("now", "next", "near", "stock")


def seen_by(person, doing):
    """別人在讀什麼、查什麼字不講，只說模型在忙他的。person 是 None＝沒有特別是誰的（閒著時補的）。"""
    if doing and doing["person"] not in (None, person):
        return {"what": "other"}
    return {k: v for k, v in doing.items() if k != "person"}


def _errand(note, idle=None, person=None):
    return {"person": None if idle else person, "what": "story" if (note or {}).get("kind", "").startswith("STORY") else "words" if idle else "ask"}


class Answer(str):
    """模型的回答；model＝是哪一個模型回答的（好幾個一起做時不一定是使用者選的那個）。"""
    model = ""

    def __new__(cls, text, model):
        out = super().__new__(cls, text)
        out.model = model
        return out


class Rewriter:
    def __init__(self, db, settings, engine, hub, dictionary, said, pair_of):
        self.store, self.db, self.settings, self.hub, self.dict, self.prompts = Store(db, said), db, settings, hub, dictionary, said
        self.doubt = Doubt(dictionary)
        self.lanes = [Lane(engine)]
        self.pair_of = pair_of
        self.may = lambda engine, person: True   # 由外面接上：這個人能不能用這個模型（server.py 的 may_use）
        self._cv = threading.Condition(threading.RLock())
        self._seats, self._served = {}, 0   # 裝置 → 正在看的地方
        self._have = {}           # (語言, 難度) → 已經有存檔的段落（共用的）
        self._owns = {}           # (人, 語言, 難度) → 那個人自己的（Own），用到才讀
        self.owned = 0            # 有人自己那一份整個變過幾次：數過的要不要重數（prep.py）
        # 下面四個的一段＝(段落, 難度, 哪一份)：0 是共用的，其他是只給那個人看的
        self._partial = {}        # 一段 → {第幾句: 文字}
        self._by = {}             # 一段 → 寫到一半的是哪個模型寫的：換一個模型接手就從頭寫，一段裡不混兩個模型
        self._forced = set()      # 使用者按了〔重新改寫〕，有存檔也要做
        self._fails = {}
        self._asks = []
        self._aside = {}          # 外部 API：跟改寫同時進行的查字，slot → 請求
        self._edited = {}         # 剛改過提示詞的 (語言, 難度) → 語言：跟換模型一樣，等手上這一批停下來才換
        self._side, self._told = [], {}  # 跟排隊的同時跑的（外部 API 的查字與短文）、上次推出去的「在做什麼」
        self.idle_job = None      # 由外面接上：回傳 (messages, max_tokens, on_done) 或 None。外部 API 要錢，那時能做什麼由 server.py 的 _idle() 決定
        self.prep = None          # 由外面接上：背景處理（prep.py）
        self.names = None         # 由外面接上：人名表（names.py）
        self.mix = Mix(dictionary, self.store)
        self._stop = False
        self.on_chinese = None    # 由外面接上：中文翻好一段時呼叫
        self.rate = {zh: self._past_rate(zh) for zh in (False, True)}  # 翻中文跟改寫的速度不同
        self.waits = 0            # 翻到還沒改寫好的頁幾次
        self._run(self.lanes[0])

    def _run(self, lane):
        lane.thread = threading.Thread(target=self._loop, args=(lane,), daemon=True)
        lane.thread.start()

    def join(self, engine):
        """多一個模型一起做。"""
        with self._cv:
            lane = Lane(engine)
            self.lanes = [*self.lanes, lane]
        self._run(lane)
        return lane

    def leave(self, lane):
        """這個模型不做了：手上那一批停下來，寫好的段落都留著，剩下的別人接手。"""
        with self._cv:
            lane.gone = True
            self.lanes = [x for x in self.lanes if x is not lane]
            self._interrupt("離開了", lane)
            self._cv.notify_all()

    # ---- 第 0 條線、最近翻頁的那一頁：只有一個模型、一台裝置時就是全部 ----
    engine = property(lambda self: self.lanes[0].engine)
    _new_engine = property(lambda self: self.lanes[0].new)
    _running = property(lambda self: self.lanes[0].running)
    _idling = property(lambda self: self.lanes[0].idling)

    def _latest(self):
        return max(self._seats.values(), key=lambda x: max(p.at for p in (x.plan, x.next) if p), default=None)

    @property
    def plan(self):
        x = self._latest()
        return x and x.plan

    @property
    def _next_plan(self):
        return min((x.next for x in self._seats.values() if x.next), key=lambda p: p.at, default=None)

    def close(self):
        with self._cv:
            self._stop = True
            self._interrupt("結束")
            self._cv.notify_all()
        for lane in self.lanes:
            lane.thread.join(5)

    def wake(self):
        """模型狀態變了。"""
        with self._cv:
            self._cv.notify_all()

    # ---- 頁面呼叫 ----
    def set_plan(self, data, device=0):
        """device＝哪台裝置，0 是這台電腦。"""
        plan = Plan(data, self.pair_of)
        plan.person = who.me()
        now = bool(data.get("now"))
        with self._cv:
            plan.at = time.monotonic() + (0 if now else self.settings.get("dwell_ms") / 1000)
            self._seats.setdefault(device, Seat()).next = plan
            self._make_room("要改寫了", lambda lane: lane.idling, plan.person)
            keys = [p["key"] for p in plan.paras]
            for lv in dict.fromkeys([*plan.pair.work, *plan.show, *(plan.pair.near(plan.level))]):
                self._have.setdefault((plan.pair.id, lv), set()).update(self.store.have(keys, lv, plan.pair))
                self._own(plan.person, plan.pair, lv)
            self._cv.notify_all()
            out = self.progress(plan)
        if self.prep and plan.book_id is not None and plan.pages[0]:
            self.prep.place(plan.book_id, plan.paras[plan.pages[0][0]]["key"])
        return out

    def redo(self, keys, level, pair=None, kind="redo"):
        """重新改寫／重試。舊的照樣留著顯示，新的好了才蓋掉。
        好幾個人用時，重新改寫只換自己看到的；重試是補沒做成的，照原本那一份做。"""
        me, pair = who.me(), pair or self.pair_of(None)
        with self._cv:
            o = self._own(me, pair, level)
            apart = o.text or kind != "retry" and len(who.everyone(self.db)) > 1
            for k in keys:
                own = me if apart or k in o.keys or k in o.old else 0
                x = k, level, own
                self._forced.add(x)
                self._partial.pop(x, None)
                self._fails.pop(x, None)
                for lane in self._handling([k], level, own):
                    self._interrupt("重新改寫", lane)
            self._cv.notify_all()

    def use(self, engine):
        """換成另一個模型來源。寫到一半的丟掉，免得一段裡混了兩個模型。"""
        with self._cv:
            self.lanes[0].new = engine
            for c in self._aside.values():
                c.cancel()
            self._interrupt("換模型", self.lanes[0])
            self._cv.notify_all()

    def edited(self, level, pair):
        """這一級的提示詞改了（或要重做）。寫到一半的丟掉，免得一段裡混了兩種提示詞。"""
        with self._cv:
            self._edited[pair.id, level] = pair
            for lane in self.lanes:
                if lane.running and self._slot(lane.running) == (pair.id, level):
                    self._interrupt("改了提示詞", lane)
            self._cv.notify_all()

    @property
    def source(self):
        """使用者選的模型來源。手上那一批停下來之前（Windows 上連一個關掉的埠要兩秒）engine 還是舊的：
        寫存檔、紀錄用 engine；問「現在要不要錢、能不能問」一律用這個，不然剛換過去選的書會記成沒付錢的。"""
        return self._new_engine or self.engine

    @property
    def ready(self):
        """現在這個人有沒有哪一個模型可以用：使用者選的，或別台來幫忙的。"""
        return self.ready_for(who.me())

    def ready_for(self, person):
        return any(lane.source.ready and self.may(lane.source, person) for lane in self.lanes)

    def serves(self, lane, person):
        """這條線做不做這個人的事。person 是 None＝沒有特別是誰的，挑的時候已經看過了。"""
        if person is None:
            return True
        # 他自己的電腦接的外部 API 要花錢：有不用錢的就不找它
        return self.may(lane.engine, person) and not (lane.engine.outside and lane is not self.lanes[0] and self._free(person))

    def pays(self, person=None):
        """這個人的事會送到主機上設的外部 API（可以跟別的事同時做）。"""
        return self.source.outside and self.may(self.source, person or who.me())

    def _free(self, person):
        """這個人現在有不用錢的模型可以用。"""
        return any(lane.source.ready and not lane.source.outside and self.may(lane.source, person) for lane in self.lanes)

    def costs(self, person=None):
        """這個人的事要花錢：主機上設的外部 API，或他自己的電腦替他接的那一個（hand.py），又沒有不用錢的可以用。"""
        person = person or who.me()
        return self.pays(person) or any(lane.engine.outside and self.may(lane.engine, person) for lane in self.lanes[1:]) and not self._free(person)

    @property
    def wanted(self):
        """有人在這台電腦上等模型：正在看的頁、查字。閒著時自己找的事、背景處理不算（hand.py 用）。"""
        with self._cv:
            return any(not a.on_done for a in self._asks) or any(lane.taken and not lane.idling == "idle" and not (lane.running and lane.running["stage"] == "book") for lane in self.lanes)

    def _swap(self, lane):
        if lane.new:
            lane.engine, lane.new = lane.new, None
            self._fails.clear()  # 寫到一半的不用清：換了模型接手本來就從頭寫（_half）
        # 別條線還在用舊的提示詞做：等它也停下來
        done = {slot: pair for slot, pair in self._edited.items() if not any(x.running and self._slot(x.running) == slot for x in self.lanes if x is not lane)}
        for (_, lv), pair in done.items():
            for x in (self._partial, self._fails):  # 別種語言的同一級也清掉，頂多重做一段
                for k in [k for k in x if k[1] == lv]:
                    del x[k]
            self._have[pair.id, lv] = self.store.all(lv, pair)
            self._forget(lv)
        if done:
            self._edited = {k: v for k, v in self._edited.items() if k not in done}
            if self.prep:
                self.prep.recount()

    def drop(self, keys, level, pair, back=False, shared=True):
        """使用者刪掉（back＝復原）這些段落的這一種：自己的那一份，shared＝連共用的。寫到一半的也丟掉；全程拿著鎖，正在做的那批不會又存回來。"""
        me = who.me()

        def change():
            for own in (0, me) if shared else (me,):
                (self.store.undrop if back else self.store.drop)(keys, level, own)
        self._change(set(keys), level, pair, change, () if back else (0, me) if shared else (me,), "刪掉了")

    def share(self, keys, level, pair, back=False):
        """自己的那一份換成大家共用（back＝換回來）。回傳換了哪幾段。"""
        me = who.me()
        return self._change(set(keys), level, pair, lambda: self.store.unshare(keys, level, me) if back else self.store.share(keys, level, me, self.source.model, self.prompts.version(level, pair)),
                            (0, me), "換成大家共用")

    def _change(self, gone, level, pair, change, owns, why):
        """拿著鎖改存檔：owns 那幾份正在做的停下來、寫到一半的丟掉，哪些算做好了重新看過。"""
        with self._cv:
            for own in owns:
                for lane in self._handling(gone, level, own):
                    lane.running["dropped"] = True  # 還在路上的字不要再收
                    self._interrupt(why, lane)
            out = change()
            for x in (self._partial, self._fails):
                for k in [k for k in x if k[1] == level and k[0] in gone]:
                    del x[k]
            self._forced -= {(k, level, own) for k in gone for own in owns}
            self._have[pair.id, level] = self._have.get((pair.id, level), set()) - gone | self.store.have(gone, level, pair)
            self._forget(level)
            self._cv.notify_all()
            return out

    def hush(self, keys, level, change):
        """這些段落的這一種先停手（寫到一半的丟掉、正在做的停下來重做），拿著鎖做 change()。改譯名用。"""
        with self._cv:
            same = {level, *(x for x in [k[1] for k in self._partial] + [lane.running["level"] for lane in self.lanes if lane.running] if aim(x)[0] == level)}   # 指定難度的也用同一份人名表
            for lane in dict.fromkeys(lane for x in same for lane in self._handling(keys, x)):
                lane.running["dropped"] = True
                self._interrupt("改了譯名", lane)
            for k in [k for k in self._partial if k[1] in same and k[0] in keys]:
                del self._partial[k]
            out = change()
            self._cv.notify_all()
            return out

    def forgive(self):
        """使用者重新啟動模型：之前跳過的都再試一次。"""
        with self._cv:
            self._fails.clear()

    def ask(self, messages, max_tokens=300, timeout=60, slot=None, book_id=None, note=None):
        if self.pays():
            return self._ask_outside(messages, max_tokens, slot, book_id, note)
        a = Ask(messages, max_tokens, slot, note=note)
        with self._cv:
            if not self.ready:
                raise NotReady(tr("模型還沒好。"))
            for old in [x for x in self._asks if slot and x.slot == slot]:
                self._asks.remove(old)
                old.error = SUPERSEDED
                old.done.set()
            self._asks.append(a)
            self._make_room("查字插隊", lambda lane: not a.meek or self._gives_way(lane), a.person)
            self._cv.notify_all()
        if not a.done.wait(timeout):
            with self._cv:
                a.dropped = True
                if a in self._asks:
                    self._asks.remove(a)
            raise NotReady(tr("模型太久沒有回答，再試一次。"))
        if a.error:
            raise Superseded(tr(SUPERSEDED)) if a.error is SUPERSEDED else NotReady(a.error)
        return a.answer

    @staticmethod
    def _gives_way(lane):
        """正在做的連寫短文也要讓：背景處理，或閒著時自己找的事。"""
        return lane.running["stage"] == "book" if lane.running else lane.idling == "idle"

    def _handling(self, keys, level, own=None):
        """手上正在做這些段落的線。own 沒寫＝哪一份都算。"""
        return [lane for lane in self.lanes if lane.running and (own is None or lane.running["own"] == own) and any(lane.holds(k, level, lane.running["own"]) for k in keys)]

    def _elsewhere(self, key, level, own, lane):
        """正在別條線手上。"""
        return lane is not None and any(x.holds(key, level, own) for x in self.lanes if x is not lane)

    def _make_room(self, why, may, person):
        """這個人有事要馬上做：有空著、他能用的線就讓它來，沒有才請一條停下來。"""
        lanes = [lane for lane in self.lanes if self.serves(lane, person)]
        if any(lane.free for lane in lanes):
            return
        found = min((lane for lane in lanes if lane.call and may(lane)), key=Lane.cheap, default=None)
        if found:
            self._interrupt(why, found)

    def _ask_outside(self, messages, max_tokens, slot, book_id, note=None):
        """外部 API 可以同時做好幾件事，不用插隊，也不用讓正在改寫的那批白花錢。"""
        engine = self.source
        if not engine.ready:
            raise NotReady(tr("模型還沒好。"))
        call = engine.call(messages, max_tokens, {"kind": "ask", "book_id": book_id, "person": who.me(), **(note or {})})
        with self._cv:
            old = self._aside.get(slot)
            if old:
                old.cancel()
            self._aside[slot] = call
        step, side = engine.journal.step("查字或整句"), _errand(note, person=who.me())
        with self._cv:
            self._side.append(side)
        self._doing()
        try:
            return Answer(call.text().strip(), engine.model)
        except Cancelled as e:
            raise Superseded(tr(SUPERSEDED)) from e
        except Down as e:
            engine.down(e)
            raise NotReady(str(e)) from e
        except ModelError as e:
            raise NotReady(tr("模型沒有回答，再試一次。")) from e
        finally:
            step.end("中斷" if call.cancelled else "完成" if call.finish else "失敗")
            with self._cv:
                if self._aside.get(slot) is call:
                    del self._aside[slot]
                self._side.remove(side)
            self._doing()

    @property
    def doing(self):
        """模型現在在做什麼：{what: near 正在讀的那幾頁／book 背景處理／ask 查字／words 單詞本的中文／story 短文, book_id, title, level}，沒事是空的。"""
        return next((lane.main for lane in self.lanes if lane.main), None) or (self._side[-1] if self._side else {})

    def _doing(self, lane=None, main=None):
        """有變就推給頁面。一件接著一件做的時候中間不會變成空的：真的沒有下一件才叫這裡清掉。"""
        with self._cv:
            if main is not None:
                lane.main = main
            now = self.doing
            if now != self._told:
                self._told = now
                for person in self.hub.people():
                    self.hub.send("doing", person=person, doing=seen_by(person, now))

    def _tell(self):
        """每一頁只收到自己的進度。"""
        with self._cv:
            told = {p.client: self.progress(p) for p in (x.next or x.plan for x in self._seats.values())}
        for client, out in told.items():
            self.hub.send("progress", to=client, **out)

    def progress_of(self, client):
        """這一頁自己的進度；還沒說過看到哪裡是 None。"""
        with self._cv:
            plan = next((p for x in self._seats.values() for p in (x.next, x.plan) if p and p.client == client), None)
            return self.progress(plan) if plan else None

    def progress(self, plan=None):
        """目前頁的進度與往後備好幾頁。沒說是哪一頁就是最近翻的那一頁。"""
        with self._cv:
            x = self._latest()
            plan = plan or x and (x.next or x.plan)
            if not plan:
                return None
            total = done = 0
            left = dict.fromkeys(plan.show, 0)
            for lv in plan.show:
                for i in plan.pages[0]:
                    p = plan.paras[i]
                    if not plan.worth(i, lv):
                        continue
                    n = len(p["sents"])
                    total += n
                    if self._done(p["key"], lv, plan.pair, plan.person):
                        done += n
                        continue
                    have = self._partial.get((p["key"], lv, self._whose(p["key"], lv, plan.pair, plan.person)), {})
                    done += len(have)
                    left[lv] += sum(segment.words(s, plan.pair.book) for j, s in enumerate(p["sents"]) if j not in have)
            ahead = 0
            for page in plan.pages[1:]:
                if not all(self._done(plan.paras[i]["key"], lv, plan.pair, plan.person) or not plan.worth(i, lv) for i in page for lv in plan.show):
                    break
                ahead += 1

            def failed(lv):
                keys = [plan.paras[i]["key"] for i in plan.pages[0]]
                return [k for k in keys if self._fails.get((k, lv, self._whose(k, lv, plan.pair, plan.person)), 0) >= FAILS_MAX]
            # 剩幾秒說的是正在等的那一樣：改寫先好就能先讀
            eta = next((words * self.rate[translated(lv)] for lv, words in left.items() if words), 0)
            return {"level": plan.level, "show": plan.show, "sentences": total, "done": done, "ahead": ahead, "eta_s": round(eta),
                    "failed": failed(plan.level) if plan.level in plan.show else [], "failed_zh": failed(plan.other) if plan.other in plan.show else []}

    def stats(self):
        rows = self.db.all("SELECT seconds, words FROM batch WHERE status='ok' ORDER BY id DESC LIMIT 20")
        with self._cv:
            return {"batch_s": round(sum(r["seconds"] for r in rows) / len(rows), 1) if rows else None, "waits": self.waits,
                    "running": {k: self._running[k] for k in ("stage", "level")} if self._running else None, "progress": self.progress()}

    # ---- 內部 ----
    def _past_rate(self, chinese):
        r = self.db.one("SELECT sum(seconds) s, sum(words) w FROM (SELECT seconds, words FROM batch WHERE status='ok' AND level NOT LIKE '%~%' AND (level='ZH' OR level LIKE 'ZH@%' OR level LIKE 'T-%')=? ORDER BY id DESC LIMIT 20)", (chinese,))
        return r["s"] / r["w"] if r and r["w"] else DEFAULT_RATE

    def _own(self, person, pair, level):
        """這個人對這一級的看法，用到才讀。"""
        k = person, pair.id, level
        o = self._owns.get(k)
        if o is None:
            with self._cv:  # 讀跟記要一起：中間剛好存了新的一段會漏掉
                o = self._owns.get(k) or self._owns.setdefault(k, Own(self.store, level, person, *self.prompts.apart(level, pair, person)))
        return o

    def _forget(self, level):
        """有人自己那一份、或提示詞變了：用到再重讀。"""
        self.owned += 1
        for k in [k for k in self._owns if k[2] == level]:
            del self._owns[k]

    def _whose(self, key, level, pair, person):
        """這個人的這一段要做的話，做的是哪一份：0＝共用的，不然就是只給他自己看的。"""
        o = self._own(person, pair, level)
        if o.text or key in o.old or (key, level, person) in self._forced:
            return person
        return person if o.only and key in self._have.get((pair.id, level), ()) else 0   # 自己說要重做以前的；還沒有人做過的就做成共用的

    def _done(self, key, level, pair, person):
        """這個人的這一段算不算做好了。自己的優先；沒有自己的才看共用的。"""
        o = self._own(person, pair, level)
        if (key, level, person) in self._forced:
            return False
        if key in o.keys:
            return True
        return self._fits(o, key, level, pair) and (o.plus is not None or (key, level, 0) not in self._forced)

    def _fits(self, o, key, level, pair):
        return key in (self._have.get((pair.id, level), ()) if o.plus is None else o.plus)

    # ---- 給背景處理用 ----
    @staticmethod
    def _slot(job):
        return job["plan"].pair.id, job["level"]

    def know(self, keys, levels, pair):
        """這些段落有沒有存檔，先問好。"""
        for lv in levels:
            have = self.store.have(keys, lv, pair)
            with self._cv:
                self._have.setdefault((pair.id, lv), set()).update(have)

    def has(self, key, level, pair, person=None):
        o = self._own(person or who.me(), pair, level)
        return key in o.keys or self._fits(o, key, level, pair)

    def count(self, level, pair, person=None):
        """做好的變了沒有：數字跟上次一樣就是沒變。"""
        o = self._own(person or who.me(), pair, level)
        return len(self._have.get((pair.id, level), ())), len(o.keys), len(o.plus or ())

    def lacks(self, key, level, pair, lane=None, person=None):
        person = person or who.me()
        if self._done(key, level, pair, person):
            return False
        if (need := pair.needs(level)) and not self._done(key, need, pair, person):
            return False   # 要先有翻譯才能挑
        own = self._whose(key, level, pair, person)
        return self._fails.get((key, level, own), 0) < FAILS_MAX and not self._elsewhere(key, level, own, lane)

    def _live(self):
        """還開著的頁面。"""
        return [x for x in self._seats.values() if x.plan and self.hub.gone_for(x.plan.client) <= GONE_S]

    def _front(self, lane):
        """大家眼前的頁還有沒有要做的。越急的先，一樣急的輪流。"""
        best = None
        for x in self._live():
            job = self._pick(x.plan, lane) if self.serves(lane, x.plan.person) else None
            if job:
                rank = STAGES.index(job["stage"]), x.served
                if best is None or rank < best[0]:
                    best = rank, {**job, "seat": x}
        return best and best[1]

    def _interrupt(self, why, lane=None):
        """沒說哪一條就是全部。"""
        for x in [lane] if lane else self.lanes:
            if x.call and not x.call.cancelled:
                x.why = why
                x.call.cancel()

    def _loop(self, lane):
        while True:
            with self._cv:
                job, lane.taken = None, False
                while not self._stop and not lane.gone:
                    self._swap(lane)
                    job = self._choose(lane)
                    if job:
                        lane.taken = True
                        if not isinstance(job, Ask):
                            lane.running = job  # 放開鎖之前就記好，別條線才不會挑到同一段
                        break
                    # 等：新的狀態、模型好了，或停留時間到
                    self._doing(lane, {})
                    p = self._next_plan
                    wait = max(0.01, p.at - time.monotonic()) if p else 5
                    self._cv.wait(wait)
                if self._stop or lane.gone:
                    return self._doing(lane, {})
            try:
                if isinstance(job, Ask):
                    self._do_ask(lane, job)
                else:
                    self._do_batch(lane, job)
            except Exception:  # noqa: BLE001 — 排程執行緒不能死，不然之後全部不會動
                traceback.print_exc()
                lane.running = None
                time.sleep(1)

    def _adopt(self):
        """停留時間到了，換成新的狀態；正在做的那批如果不該先做就中斷。"""
        for x in self._seats.values():
            if x.next and time.monotonic() >= x.next.at:
                self._turned(x)

    def _turned(self, x):
        old, x.plan, x.next = x.plan, x.next, None
        p = x.plan
        g = self.progress(p)
        if old and g["done"] < g["sentences"] and old.pages[0] and p.pages[0] and old.paras[old.pages[0][0]]["key"] != p.paras[p.pages[0][0]]["key"]:
            self.waits += 1

    def _choose(self, lane):
        self._adopt()
        if not lane.engine.ready:
            return None
        mine = [a for a in self._asks if self.serves(lane, a.person)]
        ask = next((a for a in mine if not a.meek), None)
        job = ask or self._front(lane)
        if job and not ask:
            self._served += 1
            job.pop("seat").served = self._served
        if not job and not self._next_plan:
            job = ask = next(iter(mine), None)
        if ask:
            self._asks.remove(ask)
        if job or self._next_plan:
            return job
        behind = self.prep is not None and self.prep.any_on
        alone = not any(x.idling == "idle" for x in self.lanes if x is not lane)  # 兩條線同時問會拿到同一件
        found = self.idle_job(lane.engine, [p for p in who.everyone(self.db) if self.may(lane.engine, p)]) if self.idle_job and alone else None
        if found:
            return Ask(*found[:2], on_done=found[2], note=found[3] if len(found) > 3 else None)
        return self.prep.job(lane) if behind else None

    def _rules(self, lane=None):
        s = self.settings.all()
        return {**s, "near_levels": 0} if (lane or self.lanes[0]).engine.outside and not s["api_near"] else s

    def _half(self, key, level, own, lane):
        """寫到一半的句子。別的模型寫的不算。"""
        x = key, level, own
        mine = lane is None or self._by.get(x, lane.engine.model) == lane.engine.model
        return self._partial.get(x, {}) if mine else {}

    def _pick(self, plan, lane=None):
        s = self._rules(lane)
        order = plan.order(s)
        for at, (stage, level, i) in enumerate(order):
            if not self._wanted(plan, level, i, lane):
                continue
            units, words, last, used = [], 0, i - 1, set()
            own = self._whose(plan.paras[i]["key"], level, plan.pair, plan.person)
            for _, lv, j in order[at:]:
                # 一批要連續、同一級：中間隔著不改寫的段落沒關係
                if lv != level or j <= last or any(plan.worth(x, lv) for x in range(last + 1, j)) or not self._wanted(plan, lv, j, lane):
                    break
                p = plan.paras[j]
                if self._whose(p["key"], level, plan.pair, plan.person) != own:
                    break  # 一批只做同一份：提示詞可能不一樣，做好的也存在不同地方
                if units and (self._fails.get((p["key"], level, own)) or self._fails.get((plan.paras[i]["key"], level, own))):
                    break  # 失敗過的單獨送，才知道是哪一段的問題，也不拖累別段
                if p["key"] in used:  # 內文一模一樣的段落只做一次
                    last = j
                    continue
                have = {**self._half(p["key"], level, own, lane), **self._label(p)}
                rest = [(p["key"], n, t) for n, t in enumerate(p["sents"]) if n not in have]
                size = sum(segment.words(t, plan.pair.book) for _, _, t in rest)
                if units and words + size > s["batch_words"]:
                    break
                for u in rest:
                    w = segment.words(u[2], plan.pair.book)
                    if units and words + w > ONE_REQUEST_WORDS:
                        break
                    units.append(u)
                    words += w
                used.add(p["key"])
                last = j
                if words >= s["batch_words"]:
                    break
            return {"stage": stage, "level": level, "own": own, "units": units, "words": words, "plan": plan, "first": i, "retries": s["retries"], "busy": {(u[0], level, own) for u in units}}
        return None

    @staticmethod
    def _label(p):
        """目錄號碼自己一句的（`VI.`）：不用問模型，直接填。"""
        no = heading.label(p["sents"])
        return {0: f"{no} "} if no and heading.alone(p["sents"], no) else {}

    def _wanted(self, plan, level, i, lane=None):
        k = plan.paras[i]["key"]
        return self.lacks(k, level, plan.pair, lane, plan.person)

    def check_running(self, lane):
        """有新狀態時由監看執行緒呼叫：該讓路就中斷。別條線空著時不用讓，那一條會去做。"""
        with self._cv:
            self._adopt()
            r = lane.running
            if not r:
                return
            def spare():
                """有別條空著、而且真的能去做眼前的（給別人用的那台幫不上忙）。"""
                return any(x.free and self._front(x) for x in self.lanes if x is not lane)
            if not self.serves(lane, r["plan"].person):
                return self._interrupt("不給他用了", lane)
            if r["stage"] == "book":  # 背景處理：眼前要用的一來就讓路
                if self._front(lane) and not spare():
                    self._interrupt("目前頁要先做", lane)
                elif not self.prep.still(r["plan"]):
                    self._interrupt("不用準備這本了", lane)
                elif self.prep.jumping(r["plan"]):
                    self._interrupt("別本要先做", lane)
                return
            if not self.plan:
                return
            plans, rules, busy = [x.plan for x in self._live() if self.serves(lane, x.plan.person)], self._rules(lane), r["busy"]
            if not plans:
                return self._interrupt("頁面關掉了", lane)

            def one(plan, i, lv):
                key = plan.paras[i]["key"]
                return key, lv, self._whose(key, lv, plan.pair, plan.person)
            wanted = {one(plan, i, lv) for plan in plans for _, lv, i in plan.order(rules)}
            now = {one(plan, i, lv) for plan in plans for lv in plan.show for i in plan.pages[0] if plan.worth(i, lv) and self._wanted(plan, lv, i, lane)}
            if now and not now & busy and not spare():
                self._interrupt("目前頁要先做", lane)
            elif not busy & wanted:
                self._interrupt("翻到別的地方了", lane)

    def _do_ask(self, lane, a):
        if a.dropped:
            return
        lane.idling = "idle" if a.on_done else "meek" if a.meek else ""
        what = _errand(a.note, a.on_done, a.person)
        self._doing(lane, what)
        call = self._begin(lane, {"story": "複習短文", "words": "補單詞本的中文", "ask": "查字或整句"}[what["what"]], a.messages, a.max_tokens, {**a.note, "person": a.person})
        try:
            a.answer = Answer(call.text().strip(), lane.engine.model)
        except Cancelled:
            a.error = SUPERSEDED
            with self._cv:
                if lane.gone and not self._stop and not a.on_done and self.ready_for(a.person):  # 幫忙的那台忽然走了，有人在等：給別人接
                    a.error = None
                    self._asks.insert(0, a)
                    self._cv.notify_all()
        except ModelError as e:
            a.error = tr("模型沒有回答，再試一次。")
            self._trouble(lane, e)
        finally:
            self._end_call(lane)
            lane.idling = ""
            if a.error or a.answer is not None:
                a.done.set()
        if a.on_done and a.error is not SUPERSEDED:
            a.on_done(a.answer)

    def _begin(self, lane, what, messages, max_tokens, note):
        """what＝寫進當機記錄的說明，不能有書的內文。"""
        call = lane.engine.call(messages, max_tokens, note)
        call.step = lane.engine.journal.step(what)
        with self._cv:
            lane.why = ""
            lane.call = call
            changed = lane.running and self._slot(lane.running) in self._edited
            if self._stop or lane.gone or lane.new or changed:
                self._interrupt("換模型" if lane.new else "改了提示詞" if changed else "離開了", lane)
            elif (lane.running or lane.idling) and any((not a.meek or self._gives_way(lane)) and self.serves(lane, a.person) and not any(x.free and self.serves(x, a.person) for x in self.lanes if x is not lane) for a in self._asks):
                self._interrupt("查字插隊", lane)  # 兩次請求之間來的，那時沒有東西可以中斷
        return call

    def _end_call(self, lane):
        with self._cv:
            call, lane.call = lane.call, None
        speed = call.timings.get("predicted_per_second")
        call.step.end("中斷" if call.cancelled else "完成" if call.finish else "失敗", f"{speed:.0f} token/秒" if speed else "")

    @staticmethod
    def _trouble(lane, e):
        if isinstance(e, Hung):
            lane.engine.hung()
        elif isinstance(e, Down):
            lane.engine.down(e)

    def _context(self, job):
        """這批第一句前面的原文。"""
        plan, (key, n, _) = job["plan"], job["units"][0]
        i = next(x for x, p in enumerate(plan.paras) if p["key"] == key)
        text = " ".join(plan.paras[i]["sents"][:n])
        while i > 0 and segment.words(text, plan.pair.book) < prompts.CONTEXT_WORDS:
            i -= 1
            text = plan.paras[i]["text"] + " " + text
        if i == 0 and segment.words(text, plan.pair.book) < prompts.CONTEXT_WORDS:
            text = plan.before + " " + text
        return prompts.tail(text)

    def _take_over(self, job, model):
        """開始寫之前：別的模型寫到一半的丟掉；不用問的號碼先填好。"""
        paras = {p["key"]: p for p in job["plan"].paras}
        for x in job["busy"]:
            if self._by.get(x, model) != model:
                self._partial.pop(x, None)
            self._by[x] = model
            label = self._label(paras[x[0]])
            if label:
                self._partial.setdefault(x, {}).update(label)

    def _do_batch(self, lane, job):
        level, plan, own = job["level"], job["plan"], job["own"]
        system = self.prompts.system(level, plan.pair, whose=own)  # 一批從頭到尾用同一份，做到一半改了提示詞也不會記錯版本
        model, version, context = lane.engine.model, prompts.version_of(system), self._context(job)
        job.update(system=system, version=version, model=model, names={}, held={}, hold=False, doubt={}, again=not lane.engine.outside, result={})  # again＝可疑的句子要不要重送（外部 API 要錢，只記下來）；result＝已經存檔的句子，寫紀錄用
        if mixed(level):
            job["again"] = False
        elif self.names and translated(level):
            job.update(names=self.names.of(plan.book_id, [u[2] for u in job["units"]], plan.pair.to(level)), hold=job["retries"] > 0 and not lane.engine.outside)  # 外部 API 重送要錢，不為了人名重送
        with self._cv:
            lane.running = job
            self._take_over(job, model)
        attempts, status, reason = [], "ok", None
        begin = time.monotonic()
        units = job["units"]
        self.hub.send("batch", level=level, stage=job["stage"])
        self._doing(lane, {"person": plan.person, "what": "book" if job["stage"] == "book" else "near", "book_id": plan.book_id, "title": plan.title, "level": level})
        watcher = threading.Event()
        threading.Thread(target=self._guard, args=(lane, watcher), daemon=True).start()
        try:
            for turn in range(job["retries"] + 1):
                self._request(lane, level, units, context if turn == 0 else self._context({**job, "units": units}), attempts, fresh=turn > 0)
                # 已經存檔的段落不在 partial 裡，要先排除
                short = [k for k in dict.fromkeys(u[0] for u in units) if (k, 0) not in job["result"]
                         and any(u[0] == k and u[1] not in self._partial.get((k, level, own), {}) for u in units)]
                if not short:
                    break
                # 漏句：只重送有漏的段落，整段一起送模型才知道前後
                # 只是譯名沒照寫的，重送那一句就好
                held = job["held"]
                gaps = {u[0] for u in units if u[0] in short and u[1] not in self._partial.get((u[0], level, own), {}) and u[:2] not in held}
                units = [u for u in job["units"] if u[0] in gaps or u[0] in short and u[:2] in held]
        except Cancelled:
            status, reason = "interrupted", lane.why
        except Down as e:  # 不是這一段的問題，不算它失敗
            status, reason = "interrupted", str(e)
            self._trouble(lane, e)
        except ModelError as e:
            status, reason = "failed", str(e)
            self._trouble(lane, e)
        finally:
            watcher.set()
        seconds = time.monotonic() - begin
        with self._cv:
            if status == "ok" and not job.get("dropped"):
                self._fill(job)
                if not mixed(level):   # 練單字只寫幾個字，快很多，不能拿來估翻譯
                    self.rate[translated(level)] = self.rate[translated(level)] * 0.7 + seconds / max(1, job["words"]) * 0.3
                if hasattr(lane.engine, "paced") and plan.pair.book.code == "en" and not translated(level) and not mixed(level):   # 一頁幾秒照英文改寫算，別種語言的字數不能比
                    lane.engine.paced(model, job["words"], seconds)
            elif status == "failed":
                # 模型當掉也算這一段的：連續兩次就先跳過，不讓一段有問題的文字把模型一直弄掛。
                # 如果其實是顯示卡的問題，後面的段落也會當，由 engine 的次數上限停下來
                for k in dict.fromkeys(u[0] for u in units):
                    self._fails[k, level, own] = self._fails.get((k, level, own), 0) + 1
            out = [job["result"].get((u[0], u[1])) or self._partial.get((u[0], level, own), {}).get(u[1]) for u in job["units"]]
            while len(self._partial) > PARTIAL_MAX:
                self._partial.pop(next(iter(self._partial)))
        source = [u[2] for u in job["units"]]
        inspected = checks.inspect(level, source, out, self.dict, plan.pair) if status == "ok" and not mixed(level) else {}
        self.store.log(
            system,
            at=time.time(), book_id=plan.book_id, title=plan.title, chapter=plan.paras[job["first"]]["chapter"], level=level, stage=job["stage"],
            model=model, engine=lane.engine.version, prompt=version, params={"temperature": 0.3, "retries": job["retries"], "batch_words": self.settings.get("batch_words")},
            source=[[u[0], u[1], u[2]] for u in job["units"]], context=context, attempts=attempts, result=out,
            checks=inspected, words=job["words"], seconds=round(seconds, 2),
            tok_s=next((a["tok_s"] for a in attempts if a.get("tok_s")), None), status=status, reason=reason, person=own)
        if status == "failed":
            self.hub.send("failed", person=own or None, level=level, keys=list(dict.fromkeys(u[0] for u in units)), message=reason)
            time.sleep(0.5)
        with self._cv:
            lane.running = None
        self._tell()
        if self.prep:
            self.prep.tell()

    def _guard(self, lane, done):
        while not done.wait(0.1):
            self.check_running(lane)

    def _request(self, lane, level, units, context, attempts, fresh):
        """送一次。寫完的句子邊收邊放進 partial；fresh＝重送，比原本完整才換掉。"""
        if mixed(level):
            return self._pick_words(lane, level, units, attempts)
        sents = [re.sub(r"\s*\[\d+\]", "", u[2]) for u in units]  # 原文的註腳號碼會跟句子編號混在一起
        job, pair, own = lane.running, lane.running["plan"].pair.to(level), lane.running["own"]   # 翻成別種語言時，pair.native 就是那種語言
        texts = {p["key"]: p["sents"] for p in job["plan"].paras}
        labels = {n: no for n, u in enumerate(units, 1) if u[1] == 0 and (no := heading.label(texts[u[0]]))}  # 號碼跟名稱同一句的：只送名稱
        sents = [s[len(labels[n]):].strip() if n in labels else s for n, s in enumerate(sents, 1)]
        chinese = translated(level) and self.names is not None
        ask = self.names.unknown(job["plan"].book_id, sents, pair) if chinese and not fresh else set()
        parser = Numbered(len(units), zero=bool(ask))
        count = sum(segment.words(s, pair.book) for s in sents)
        what = f"{'翻譯' if translated(level) else f'改寫 {level}'}　書 {job['plan'].book_id} 第 {job['first'] + 1} 段起　{len(units)} 句 {count} 字　{'背景處理' if job['stage'] == 'book' else '閱讀中'}"
        extra = {"names": self.names.note(job["names"], pair), "ask": self.names.request(pair) if ask else ""} if chinese else {}
        if fresh and (why := again({n: d["why"] for n, u in enumerate(units, 1) if (d := job["doubt"].get(u[:2]))})):
            extra["ask"] = extra.get("ask", "") + why
        call = self._begin(lane, what, prompts.messages(level, sents, pair, context, job["system"], **extra), 300 + 4 * count + (200 if ask else 0), {"kind": level, "book_id": job["plan"].book_id, "words": count, "person": job["plan"].person})
        record = {"units": [[u[0], u[1]] for u in units]}
        attempts.append(record)
        begin = time.monotonic()
        got = {}

        def take(found):
            if self.dict and (pair.native.post == "zh-hant" if translated(level) else pair.book.code == "zh-Hant"):   # 改寫中文書也會混進簡體字
                found = {n: self.dict.traditional(t) for n, t in found.items()}
            found = {n: heading.put(labels[n], t) if n in labels else t for n, t in found.items()}
            if job["names"]:
                found = {n: t for n, t in ((n, self._named(job, units[n - 1], t, fresh)) for n, t in found.items()) if t}
            found = {n: t for n, t in ((n, self._sure(job, units, sents, n, t, got | found, fresh)) for n, t in sorted(found.items())) if t}
            got.update(found)
            if not found or fresh:
                return
            with self._cv:
                if job.get("dropped"):
                    return
                for n, text in found.items():
                    key, j, _ = units[n - 1]
                    self._partial.setdefault((key, level, own), {})[j] = text
                    self._settle(job, key, level)
            self._tell()
        try:
            for piece in call.stream():
                take(parser.feed(piece))
            take(parser.finish(call.finish not in (None, "length")))
            if ask:
                self.names.asked(ask)
                clash = self.names.learn(job["plan"].book_id, parser.zero, [(sents[n - 1], t) for n, t in got.items()], pair)
                if clash:
                    self._agree(job, level, units, got, clash)
            if fresh:
                self._better(job, level, units, got)
        finally:
            self._end_call(lane)
            if odd := [[*u[:2], job["doubt"][u[:2]]] for u in units if u[:2] in job["doubt"]]:
                record["doubt"] = json.loads(json.dumps(odd))      # 這一次之後的樣子：第一次有 why、was；重送完多了 now、left（還可疑的）、kept
            record.update(raw=parser.raw, extra=parser.extra, finish=call.finish, timings=call.timings, seconds=round(time.monotonic() - begin, 2),
                          tok_s=round(call.timings.get("predicted_per_second", 0), 1) or None)

    def _pick_words(self, lane, level, units, attempts):
        """練單字：請模型挑哪個詞換成哪個字。沒有回答的句子＝沒有可以換的，不用重送。"""
        job = lane.running
        plan, own, pair = job["plan"], job["own"], job["plan"].pair
        need, keys = pair.needs(level), list(dict.fromkeys(u[0] for u in units))
        made = {k: r["out"] for k, r in self.store.get(keys, need, own=own or who.FIRST).items()} if need else {}
        originals = [u[2] for u in units]
        sents = [(made.get(u[0]) or [])[u[1]:u[1] + 1] for u in units] if need else [[t] for t in originals]
        sents = [x[0] if x and x[0] else "" for x in sents]     # 那一句沒有翻好：沒有東西可以換
        hints, used = self.mix.hints(level, pair, originals, sents), self.mix.used(plan.book_id, level, lambda: [k for k, _ in self.prep.sizes(plan.book_id)] if self.prep else [])
        said = {s for t in originals for s in self.names.of(plan.book_id, [t], pair).values() if s} if self.names and not pair.same else set()
        parser, count = Numbered(len(units)), sum(segment.words(s, pair.book) for s in originals)
        what = f"練單字 {level}　書 {plan.book_id} 第 {job['first'] + 1} 段起　{len(units)} 句"
        call = self._begin(lane, what, mix_messages(job["system"], sents, hints, self.mix.seen(used, sents)), 200 + 2 * count, {"kind": level, "book_id": plan.book_id, "words": count, "person": plan.person})
        record, begin = {"units": [[u[0], u[1]] for u in units]}, time.monotonic()
        attempts.append(record)

        def take(found):
            with self._cv:
                if job.get("dropped"):
                    return
                for n, text in sorted(found.items()):
                    key, j, source = units[n - 1]
                    one = self.mix.check(text, source, sents[n - 1], level, pair, hints[n - 1], said, used)
                    for a, b in (x.split("=", 1) for x in one.split("|") if x):
                        used.setdefault(a, b)
                    self._partial.setdefault((key, level, own), {})[j] = one
                    self._settle(job, key, level)
            self._tell()
        try:
            for piece in call.stream():
                take(parser.feed(piece))
            take(parser.finish(call.finish not in (None, "length")))
            take({n: "" for n, u in enumerate(units, 1) if u[1] not in self._partial.get((u[0], level, own), {}) and (u[0], u[1]) not in job["result"]})
        finally:
            self._end_call(lane)
            record.update(raw=parser.raw, finish=call.finish, timings=call.timings, seconds=round(time.monotonic() - begin, 2), tok_s=round(call.timings.get("predicted_per_second", 0), 1) or None)

    def _agree(self, job, level, units, got, clash):
        """別的模型剛好先回報了同一個名字、寫法不一樣：這一批照先到的改。段落可能已經存檔、也推給頁面了。"""
        plan, change = job["plan"], {}
        for n, u in enumerate(units, 1):
            text = got.get(n)
            new = text and self.names.swap(u[2], text, clash)
            if new and new != text:
                got[n] = new
                change[u[0], u[1]] = new
        with self._cv:
            if job.get("dropped"):
                return
            for (key, j), text in change.items():
                part = self._partial.get((key, level, job["own"]))
                if part and j in part:
                    part[j] = text
            for key in dict.fromkeys(k for k, _ in change):
                sents = next(p["sents"] for p in plan.paras if p["key"] == key)
                if (key, len(sents) - 1) not in job["result"]:
                    continue
                out = [quotes.fix(level, s, change[key, j], plan.pair.book, plan.pair.to(level).native) if (key, j) in change else job["result"][key, j] for j, s in enumerate(sents)]
                self.store.save(key, level, job["model"], job["version"], out, job["own"])
                if self.on_chinese:
                    self.on_chinese(sents, out, job["model"], job["version"], plan.pair, job["own"])
                job["result"].update({(key, j): t for j, t in enumerate(out)})
                self._show(job, key, out)

    def _show(self, job, key, out):
        """做好一段就推給頁面：只給自己看的只推給自己；共用的不推給「這一段有自己的」和「在等自己那一份」的人，不然會蓋掉。"""
        level, own = job["level"], job["own"]
        for person in [own] if own else self.hub.people():
            o = self._own(person, job["plan"].pair, level)
            if own or key not in o.keys and key not in o.old and self._done(key, level, job["plan"].pair, person):
                self.hub.send("para", person=person, level=level, key=key, out=out)

    def _sure(self, job, units, sents, n, text, got, fresh):
        """看起來漏了、對錯行的句子先扣著，重送一次（doubt.py）；重送完沒有比較好就用原本的。"""
        key, level = units[n - 1][:2], job["level"]
        odd = self.doubt.look(level, sents[n - 1], text, job["plan"].pair.to(level), (sents[n - 2], got.get(n - 1, "")) if n > 1 else ("", ""))
        if not fresh:
            if odd:
                job["doubt"][key] = {"why": odd, "was": text}
                if job["again"]:
                    job["held"].setdefault(key, text)
                    return None
            return text
        if d := job["doubt"].get(key):
            better = len(odd) < len(d["why"]) or not odd or sum(len(x) for _, x in odd) < sum(len(x) for _, x in d["why"])
            d.update(now=text, left=odd, kept="now" if better else "was")
            return text if better else d["was"]
        return text

    def _named(self, job, unit, text, fresh):
        """譯文裡的人名照表上寫。連原文的寫法都找不到的先扣著，重送那一句一次；還是沒有就用原本的。"""
        text, miss = self.names.fix(unit[2], text, job["names"])
        if miss and job["hold"] and not fresh:
            job["held"][unit[0], unit[1]] = text
            return None
        return text

    def _better(self, job, level, units, got):
        """重送的結果：每段各自比，漏得比較少才整段換掉。"""
        with self._cv:
            if job.get("dropped"):
                return
            for key in dict.fromkeys(u[0] for u in units):
                mine = {u[1]: got[n] for n, u in enumerate(units, 1) if u[0] == key and n in got}
                asked = {u[1] for u in units if u[0] == key}
                old = self._partial.setdefault((key, level, job["own"]), {})
                if len(mine) > len(asked & old.keys()):
                    for j in asked:
                        old.pop(j, None)
                    old.update(mine)
                self._settle(job, key, level)

    def _settle(self, job, key, level, gaps=False):
        """整段都有了就存檔。gaps＝重送過還是漏，缺的記成 null，畫面顯示原文。"""
        plan, version, own = job["plan"], job["version"], job["own"]
        x = key, level, own
        part = self._partial.get(x, {})
        sents = next(p["sents"] for p in plan.paras if p["key"] == key)
        if len(part) < len(sents) and not gaps:
            return
        out = [part.get(j) or "" for j in range(len(sents))] if mixed(level) else [quotes.fix(level, s, part.get(j), plan.pair.book, plan.pair.to(level).native) for j, s in enumerate(sents)]
        self.store.save(key, level, job["model"], version, out, own)
        if level == plan.pair.tag and self.on_chinese:
            self.on_chinese(sents, out, job["model"], version, plan.pair, own)
        for j, t in enumerate(out):
            job["result"][(key, j)] = t
        if own:
            o = self._own(own, plan.pair, level)
            o.keys.add(key)
            o.old.discard(key)
        else:
            self._have.setdefault((plan.pair.id, level), set()).add(key)
            for (_, pair, lv), o in self._owns.items():
                if (pair, lv) == (plan.pair.id, level):
                    o.shared(key, version)
        self._forced.discard(x)
        for d in (self._partial, self._by, self._fails):
            d.pop(x, None)
        self._show(job, key, out)

    def _fill(self, job):
        """正常做完，還有漏的補成 null。超長段落只送了一部分時，沒送的不算漏。"""
        level, own = job["level"], job["own"]
        for (key, j), text in job["held"].items():
            if (key, 0) not in job["result"]:
                self._partial.setdefault((key, level, own), {}).setdefault(j, text)
        for key in dict.fromkeys(u[0] for u in job["units"]):
            if (key, 0) in job["result"]:
                continue
            sents = next(p["sents"] for p in job["plan"].paras if p["key"] == key)
            part = self._partial.setdefault((key, level, own), {})
            asked = {u[1] for u in job["units"] if u[0] == key}
            if asked | part.keys() >= set(range(len(sents))):
                self._settle(job, key, level, gaps=True)
            else:
                for j in asked - part.keys():
                    part[j] = None
