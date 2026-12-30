"""複習短文：把要複習的字寫成一頁以內的小片段。

一篇的一輩子：排哪幾個字（pick）→ 請模型寫、找出那些字寫在哪裡（parse）→ 翻譯 → 使用者讀，點過的先記在 marks → 按〔完成〕才寫進複習紀錄（finish）。
離開什麼都不記，文章留著。模型漏寫的字不在 words 裡，所以還留在今天要複習的字裡，下一篇或單字卡會再出現。
這台電腦的模型閒著時先把今天的全部寫好（idle_job）；外部 API 要花錢，按了才寫，使用者打開〔先寫好〕那一組才會自己寫（ahead_outside）。"""
import json
import random
import re
import threading
import time

from . import prompts, segment, who
from .db import dumps
from .dictionary import _bases
from .llm import Numbered
from .review import DAY_S, GOOD, day_start
from .rewrite import NotReady, Superseded
from .text import mark, tr

# 長度 → (大約幾個字, 放幾個要複習的字, 分幾段, 最多寫幾個 token)。token 留給話多的模型：實際大約是字數的 1.5 倍
SIZES = {"short": (150, 8, "3 to 5", 700), "medium": (350, 12, "5 to 8", 1300), "long": (700, 16, "8 to 14", 2400)}
FEW = 4                 # 只剩這麼幾個字時一律用短的：四個字撐不起一長篇
HEAT = 0.8              # 比改寫高：每一篇才會不一樣
ENOUGH = 0.6            # 寫進去的字不到這個比例，這台電腦的模型就再寫一次，挑好的
SHORT = 0.27            # 寫出來不到要的這個比例，不算一篇
CHOICES = 3             # 沒指定類型時，給模型挑的幾種（最久沒寫的）
NO_KIND = 0.5           # 看不出寫的是哪一種：當成少寫這麼多字，這台電腦的模型會再寫一次
WAIT_S = 300
TRIES = 40              # 被查字、改寫插隊之後再排幾次
FAILS_MAX = 2
MISSES_MAX = 2          # 同一個字連續這麼多次沒寫進去，今天就留給單字卡
QUIET_DAYS = 14         # 這麼久沒讀短文，就不再先寫
SAID_WORDS = 30         # 書裡那一句最多給模型看幾個字
MARKS = (0, 1, 2, "known", "remove")   # 忘了、有點難、記得、已經會了、移除

GENRES = {  # 代碼 → (畫面上的名稱, 給模型的說明)；模型怎麼寫類型的名稱見 KINDS
    "mystery": (mark("懸疑偵探"), "a detective or mystery scene: a clue, a lie or something that does not fit"),
    "fantasy": (mark("奇幻"), "a fantasy scene with magic, a strange creature or an impossible place"),
    "scifi": (mark("科幻"), "a science fiction scene: space, robots, time or a technology that changes someone's day"),
    "adventure": (mark("冒險"), "an adventure scene: a journey, a danger and a quick decision"),
    "thriller": (mark("驚悚"), "a tense thriller scene: someone is close to danger; suspense, no gore"),
    "romance": (mark("愛情"), "a romantic scene between two adults: a meeting, a misunderstanding or a confession; keep it sweet"),
    "humor": (mark("日常幽默"), "a funny scene from everyday life where a small thing goes wrong"),
    "history": (mark("歷史"), "a scene set in a real historical period, seen through the eyes of an ordinary invented person"),
    "facts": (mark("知識短文"), "not fiction: a short, true and surprising piece about nature, science, animals or everyday things, written to make the reader curious; use only facts you are sure of"),
}


KINDS = {  # 代碼 → (給模型的名稱, 它可能怎麼寫)
    "mystery": ("mystery", "myster|detective"), "fantasy": ("fantasy", "fantas"), "scifi": ("science fiction", r"scien\w*[ -]*fi|sci-?fi"), "adventure": ("adventure", "adventur"),
    "thriller": ("thriller", "thrill"), "romance": ("romance", "roman"), "humor": ("humor", "humou?r|comed|funny"), "history": ("history", "histor"), "facts": ("facts", "fact"),
}


class BadStory(ValueError):
    pass


def kind_of(raw, genres):
    """模型寫的第一行「Kind: …」→ (哪一種, 其他的內容)。只有一種可以選就是那一種；看不出來是空的。"""
    text = re.sub(r"^```\w*\n|\n```\s*$", "", raw.strip()).lstrip()
    first, _, rest = text.partition("\n")
    m = re.match(r"\W*(?:kind|genre|type)\b[^:\uff1a\n]{0,20}[:\uff1a](.*)", first, re.I)
    said = m[1].lower() if m else ""
    hits = [(at.start(), g) for g in genres for at in [g and re.search(KINDS[g][1], said)] if at]
    return (genres[0] if len(genres) == 1 else min(hits)[1] if hits else ""), (rest if m else text)


def clean(raw):
    """模型的回答 → (標題, [段落])，標記 ** 還留著。"""
    text = re.sub(r"^```\w*\n|\n```\s*$", "", raw.strip())
    lines = text.split("\n")
    title = plain(re.sub(r"^\W*(?:title|標題)\s*[:：]\s*", "", lines[0].strip().strip("#").strip().replace("**", ""), flags=re.I)).strip("\"“”「」『』*_ ")
    body = "\n".join(lines[1:]).strip()
    parts = re.split(r"\n\s*\n", body) if re.search(r"\n\s*\n", body) else body.split("\n")
    return title[:120], [p for p in (segment.normal(x) for x in parts) if re.search(r"\w", p)]


def plain(text):
    return segment.normal(text.replace("*", ""))


def unmark(text):
    """拿掉 **，回傳 (乾淨的字, [標記的起迄])。"""
    out, spans, at, start = "", [], 0, None
    for m in re.finditer(r"\*\*", text):
        out += text[at:m.start()].replace("*", "")
        at = m.end()
        if start is None:
            start = len(out)
        else:
            if start < len(out):
                spans.append((start, len(out)))
            start = None
    return out + text[at:].replace("*", ""), spans


class Finder:
    """要複習的字寫在文章的哪裡。英文靠詞典把變化形對回原形；別種語言看模型的標記與一模一樣的寫法。"""
    def __init__(self, dictionary, book):
        self.dict, self.book = dictionary if book.dictionary == "en" else None, book
        self._seen = {}

    def forms(self, token):
        """這個字可能是哪些原形。"""
        t = token.lower().replace("’", "'")
        if t not in self._seen:
            out = {t}
            if self.dict:
                bare = re.sub(r"'s?$", "", t)
                out |= {bare, *(r[0] for r in self.dict._lemmas(bare))}
                if len(out - {t}) <= 1 and not self.dict._entries(bare):
                    out |= set(_bases(bare))
            self._seen[t] = out
        return self._seen[t]

    def spans(self, text, marked, targets):
        """[(起, 迄, 第幾個字)]，不重疊。targets＝[單字]。"""
        found = []
        if self.book.letters == "char":
            for n, w in enumerate(targets):
                found += [(m.start(), m.end(), n) for m in re.finditer(re.escape(w), text)]
        tokens = [(m.start(), m.end(), self.forms(m[0])) for m in segment.WORD["any"].finditer(text)]
        goals = [[m[0].lower().replace("’", "'") for m in segment.WORD["any"].finditer(w)] for w in targets]
        for n, goal in enumerate(goals):
            for i in range(len(tokens) - len(goal) + 1 if goal else 0):
                part = tokens[i:i + len(goal)]
                if all(g in t[2] for g, t in zip(goal, part)) and not re.search(r"[.!?,;:]", text[part[0][0]:part[-1][1]]):
                    found.append((part[0][0], part[-1][1], n))
        for a, b in marked:
            if any(x < b and a < y for x, y, _ in found):
                continue
            inside = [t for t in tokens if t[0] >= a and t[1] <= b]
            for n, goal in enumerate(goals):
                rest = iter(inside)
                if goal and all(any(g in t[2] for t in rest) for g in goal):     # gave it up：中間夾著別的字
                    found.append((a, b, n))
                    break
            else:
                if self.dict:
                    continue
                near = [(alike(text[a:b].lower(), w.lower()), n) for n, w in enumerate(targets)]
                best = max(near, default=(0, 0))
                if best[0] >= 0.5:                                              # 變化形對不回去的語言：開頭有一半一樣就算
                    found.append((a, b, best[1]))
        out = []
        for a, b, n in sorted(found, key=lambda x: (x[0], -x[1])):
            if not out or a >= out[-1][1]:
                out.append((a, b, n))
        return out


def alike(a, b):
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n / max(1, len(b))


def parse(raw, targets, pair, dictionary, genres=("",)):
    """→ {title, paras, found, genre}。genres＝讓模型挑的幾種。一段是一串句子，一句是 {"bits": [字, {"w": 第幾個字, "t": 寫法}, …], "zh": 翻譯}：頁面照順序放就好，不用算位置。"""
    genre, raw = kind_of(raw, genres)
    title, blocks = clean(raw)
    finder, paras, found = Finder(dictionary, pair.book), [], set()
    for block in blocks:
        text, marked = unmark(block)
        said, spans = [], finder.spans(text, marked, targets)
        for a, b in segment.split(text, pair.book):
            bits, at = [], a
            for x, y, n in spans:
                if a <= x and y <= b:
                    bits += [text[at:x], {"w": n, "t": text[x:y]}]
                    found.add(n)
                    at = y
            said.append({"bits": [t for t in [*bits, text[at:b]] if t], "zh": ""})
        if said:
            paras.append(said)
    return {"title": title, "paras": paras, "found": sorted(found), "genre": genre}


def said(sentence):
    return "".join(b if isinstance(b, str) else b["t"] for b in sentence["bits"])


def messages(system, pair, level, genres, targets, avoid=(), size="short"):
    """genres＝好幾種就請模型照這些字挑一種。targets＝[{word, zh, seen}]，seen＝書裡那一句。avoid＝最近幾篇的標題。"""
    rank = pair.book.ranks.get(level)
    lines = []
    for n, w in enumerate(targets, 1):
        seen = " ".join(w["seen"].split()[:SAID_WORDS])
        lines.append(f"{n}. {w['word']}" + (f" = {w['zh']}" if w["zh"] else "") + (f" (as in: {seen})" if seen else ""))
    words, _, paras, _ = SIZES[size]
    kinds = [f"{KINDS[g][0]}: {GENRES[g][1]}" for g in genres]
    kind = f"Kind of piece: {kinds[0]}\n" if len(kinds) == 1 else "Kind of piece: choose the one of these that suits the words on the list best:\n" + "".join(f"- {k}\n" for k in kinds)
    body = (f"Reader's level: {level}" + (f" (about the {rank:,} most common words)" if rank else "") + f"\nLength: about {words} words, in {paras} short paragraphs\n" + kind
            + (f"Do not repeat the people or ideas of these recent pieces: {'; '.join(avoid)}\n" if avoid else "") + "Words to use:\n" + "\n".join(lines))
    return [{"role": "system", "content": system}, {"role": "user", "content": body}]


def _own(name, first):
    """每個人各自一份的狀態；是誰的看 who.me()。"""
    def get(self):
        return self._each.get(who.me(), {}).get(name, first)

    def put(self, value):
        self._each.setdefault(who.me(), {})[name] = value
    return property(get, put)


class Stories:
    def __init__(self, db, settings, words, review, books, said, dictionary, hub):
        self.db, self.settings, self.words, self.review, self.books, self.prompts, self.dict, self.hub = db, settings, words, review, books, said, dictionary, hub
        self.rewriter = None                       # 由外面接上
        self._lock = threading.RLock()
        self._each = {}                            # 每個人各自的：{人: {now, error, fails, day}}，用下面的 _now、_error… 拿
        self._turning = set()                      # 正在翻譯哪幾篇
        self._missed = {}                          # {字: 沒寫進去幾次}
        self._tried = set()                        # 外部 API 自己補翻過哪幾篇：一篇只補一次

    _now = _own("now", None)        # 正在寫哪一種：{"source", "lang"}
    _error = _own("error", "")
    _fails = _own("fails", 0)       # 先寫時連續失敗幾次
    _day = _own("day", 0)           # 失敗的次數一天算一次

    # ---- 有哪些字 ----
    def _rows(self, where, *args):
        return [{**r, "paras": json.loads(r["paras"]), "words": json.loads(r["words"]), "marks": json.loads(r["marks"])} for r in self.db.all(f"SELECT * FROM my_story WHERE {where}", args)]

    def _pool(self, source, lang, now):
        """要排進短文的字，照複習的順序；一篇只有一種語言。很熟的、剛剛忘了的留給單字卡。"""
        return self._words([c for c in self.review.queue(lang=lang, now=now)["cards"] if not c["quick"]])

    def _words(self, cards):
        cards = [c for c in cards if c["lang"] in self.words.packs.books]
        return [{"id": c["id"], "word": c["word"], "lang": c["lang"], "zh": (c["seen"] or {}).get("sense") or c["zh"], "seen": (c["seen"] or {}).get("shown") or "" if c["clicks"] else ""}
                for c in cards if c["lang"] == cards[0]["lang"]]

    def met(self, word_id, seen=0):
        """讀過的短文裡用到這個字的一句，給沒在書裡遇過的字當例句。沒有是 {}。"""
        rows = self._rows("done_at IS NOT NULL AND words LIKE ? ORDER BY id DESC", f'%"id":{word_id},%')
        if not rows:
            return {}
        s = rows[seen % len(rows)]
        n = next(i for i, w in enumerate(s["words"]) if w["id"] == word_id)
        for p in s["paras"]:
            for x in p:
                hit = next((b["t"] for b in x["bits"] if not isinstance(b, str) and b["w"] == n), None)
                if hit:
                    return {"surface": hit, "shown": said(x), "zh": x["zh"], "sense": "", "title": tr("短文《{0}》", s["title"])}
        return {}

    def pick(self, source, lang, now=None):
        """下一篇放哪幾個字。已經排進還沒讀的那幾篇的不算；分得平均一點，最後一篇才不會只剩一個字。"""
        now = now or time.time()
        taken = {w["id"] for s in self.unread(source, lang, now) for w in s["words"]}
        pool = self._pool(source, lang, now)
        left = [w for w in pool if w["id"] not in taken]
        # 寫好之後又收藏了新的字，今天的位子可能換人：寫好的那幾個照樣佔位子，不然會寫超過一天的量
        left = left[:max(0, len(left) - len(taken - {w["id"] for w in pool}))]
        left = [w for w in left if self._missed.get(w["id"], 0) < MISSES_MAX]
        return left[:share(len(left), SIZES[self.settings.get("story_size")][1])]

    def size(self, count):
        """放 count 個字的一篇寫多長。"""
        return "short" if count <= FEW else self.settings.get("story_size")

    def _alive(self, story, now):
        """文章裡還要複習的字：後來在單字卡考過、移除、說已經會了的就不算。[第幾個]"""
        out = []
        for n, w in enumerate(story["words"]):
            r = self.db.one("SELECT w.removed_at, r.days, r.due, r.known, r.word_id FROM my_word w LEFT JOIN review r ON r.word_id=w.id WHERE w.id=?", (w["id"],))
            if r and r["removed_at"] is None and (r["word_id"] is None or not r["known"] and (not r["days"] or r["due"] <= now)):
                out.append(n)
        return out

    def unread(self, source, lang, now=None):
        """寫好還沒讀完的，先寫的在前。大半的字都已經不用複習的就不要了。"""
        now, out = now or time.time(), []
        for s in self._rows("source=? AND native=? AND ? IN ('',lang) AND done_at IS NULL AND gone_at IS NULL ORDER BY id", source, self.words.packs.native.code, lang):
            if s["lang"] in self.words.packs.books and len(self._alive(s, now)) * 2 >= len(s["words"]):
                out.append(s)
            else:
                self.db.run("UPDATE story SET gone_at=? WHERE person=me() AND id=?", (now, s["id"]))
        return out

    def level(self, book):
        got = self.settings.get("levels").get(book.code)
        return got if got in book.levels else book.level

    def genres(self):
        """這一篇可以寫哪幾種：勾了好幾種（或都沒勾）就給最久沒寫的三種，由模型照這些字挑。"""
        chosen = [g for g in self.settings.get("story_genres") if g in GENRES] or list(GENRES)
        last = {r["genre"]: r["n"] for r in self.db.all("SELECT genre, max(id) n FROM my_story GROUP BY genre")}
        return sorted(chosen, key=lambda g: (last.get(g, 0), random.random()))[:CHOICES]

    # ---- 寫 ----
    def _ask(self, targets, genres, size=None):
        """→ (請求, 最多幾個 token, pair, 難度, 記用量的說明)。"""
        pair, size = self.words.packs.pair(targets[0]["lang"]), size or self.size(len(targets))
        system, level = self.prompts.system(prompts.STORY, pair), self.level(pair.book)
        recent = [r["title"] for r in self.db.all("SELECT title FROM my_story WHERE lang=? ORDER BY id DESC LIMIT 4", (pair.book.code,))]
        return messages(system, pair, level, genres, targets, recent, size), SIZES[size][3], pair, level, {"kind": "STORY", "words": SIZES[size][0], "temperature": HEAT}

    def _good(self, raw, targets, pair, genres):
        """看得懂就回傳 (多好, 結果)，不像一篇文章是 None。多好＝寫進去的比例。"""
        got = parse(raw or "", [w["word"] for w in targets], pair, self.dict, genres)
        size = sum(segment.words(said(s), pair.book) for p in got["paras"] for s in p)
        enough = size >= SHORT * SIZES[self.size(len(targets))][0]
        return (len(got["found"]) / len(targets) - (0 if got["genre"] else NO_KIND), got) if got["title"] and enough and got["found"] else None

    def _save(self, got, source, targets, pair, level, system, model):
        self._fails = 0
        for n, w in enumerate(targets):
            if n in got["found"]:
                self._missed.pop(w["id"], None)
            else:
                self._missed[w["id"]] = self._missed.get(w["id"], 0) + 1
        place = {n: i for i, n in enumerate(got["found"])}     # 漏寫的拿掉之後，重新編號
        for p in got["paras"]:
            for s in p:
                s["bits"] = [b if isinstance(b, str) else {**b, "w": place[b["w"]]} for b in s["bits"]]
        words = [{k: targets[n][k] for k in ("id", "word", "zh")} for n in got["found"]]
        return self.db.run("INSERT INTO story(person,at,source,lang,native,level,genre,title,paras,words,model,prompt,translated) VALUES(me(),?,?,?,?,?,?,?,?,?,?,?,?)",
                           (time.time(), source, pair.book.code, pair.native.code, level, got["genre"], got["title"], dumps(got["paras"]), dumps(words), model, prompts.version_of(system), int(pair.same)))

    def _zh_ask(self, story):
        pair = self.words.packs.pair(story["lang"])
        sents = [said(s) for p in story["paras"] for s in p]
        system = self.prompts.system(pair.tag, pair)
        return prompts.messages(pair.tag, sents, pair, system=system), 300 + 6 * sum(segment.words(s, pair.book) for s in sents), sents, pair, system

    def _zh_save(self, story, raw, sents, pair, system, model):
        """漏掉的句子留空白，頁面點那一句時再問。翻好的整句卡片、單詞本也用同一份。"""
        got = Numbered(len(sents))
        lines = {**got.feed(raw or ""), **got.finish(True)}
        out = [self.words._clean(lines.get(n, ""), pair) for n in range(1, len(sents) + 1)]
        at = iter(out)
        for p in story["paras"]:
            for s in p:
                s["zh"] = next(at)
        self.db.run("UPDATE story SET paras=?, translated=1 WHERE person=me() AND id=?", (dumps(story["paras"]), story["id"]))
        self.words.keep(sents, out, model, prompts.version_of(system), pair, who.me() if any(self.prompts.apart(pair.tag, pair, who.me())) else 0)

    def write(self, source, lang, genre=""):
        """使用者按了：在背景寫，寫好、翻好各推一次。已經在寫就不重複。"""
        if genre and genre not in GENRES:
            raise BadStory(tr("沒有這種類型。"))
        with self._lock:
            if self._now:
                return
            if not self.rewriter.ready:
                raise NotReady(tr("模型還沒好。"))
            targets = self.pick(source, lang)
            if not targets:
                raise BadStory(tr("現在沒有可以寫的字。"))
            self._now, self._error = {"source": source, "lang": lang}, ""
        threading.Thread(target=who.carry(self._write), args=(source, targets, [genre] if genre else self.genres()), daemon=True).start()

    def _patient(self, ask, size, note):
        """有人要查字、要改寫就先讓，讓完再排。"""
        # 外部 API 可以同時做好幾件；同一個名字的，後來的會把前面的中斷，錢就白花了
        slot = f"story-{threading.get_ident()}" if self.rewriter.pays() else "story"
        for _ in range(TRIES):
            try:
                return self.rewriter.ask(ask, size, WAIT_S, slot=slot, note=note)
            except Superseded:
                if self.rewriter.pays():
                    raise
                time.sleep(0.2)
        raise NotReady(tr("模型一直在忙別的，等一下再試。"))

    def _write(self, source, targets, genres, ahead=False):
        """ahead＝沒有人按，自己先寫的：失敗要算次數，不能一直花錢。"""
        if ahead:
            self.hub.send("story", person=who.me())       # 正停在「還沒寫」的頁面換成「正在寫」
        try:
            ask, most, pair, level, note = self._ask(targets, genres)
            best = None
            for _ in range(1 if self.rewriter.costs() else 2):   # 外部 API 重寫要再付一次錢，不自己重來
                raw = self._patient(ask, most, note)
                got = self._good(raw, targets, pair, genres)
                best = max((x for x in (best, got) if x), key=lambda x: x[0], default=None)
                if best and best[0] >= ENOUGH:
                    break
            if not best:
                raise NotReady(tr("模型寫的不能用，再試一次。"))
            number = self._save(best[1], source, targets, pair, level, ask[0]["content"], raw.model)
            self._done()
            if not pair.same:
                self._translate(number)
        except Exception as e:  # noqa: BLE001 — 背景執行緒：什麼錯都要讓頁面知道
            self._fails += ahead
            self._done(str(e) if isinstance(e, (NotReady, BadStory, Superseded)) else tr("寫短文時出錯了：{0}", e))
        self.rewriter.wake()     # 先寫好下一篇

    def _done(self, error=""):
        with self._lock:
            self._now, self._error = None, error
        self.hub.send("story", person=who.me())

    def _translate(self, number):
        with self._lock:
            if number in self._turning:
                return
            self._turning.add(number)
        try:
            story = self._rows("id=?", number)[0]
            ask, size, sents, pair, system = self._zh_ask(story)
            raw = self._patient(ask, size, {"kind": "STORY-ZH", "words": near(sum(segment.words(s, pair.book) for s in sents))})
            self._zh_save(story, raw, sents, pair, system, raw.model)
        except (NotReady, Superseded):
            pass        # 還是讀得了；閒著時再補，使用者也可以按〔看翻譯〕再要一次
        finally:
            with self._lock:
                self._turning.discard(number)
            self.hub.send("story", person=who.me())

    def translate(self, number):
        """使用者要看整篇翻譯，但還沒翻好（上次模型沒空、出錯）：再翻一次。正在翻就等它。"""
        story = self._open(number)
        if story["translated"]:
            return
        if not self.rewriter.ready:
            raise NotReady(tr("模型還沒好。"))
        threading.Thread(target=who.carry(self._translate), args=(number,), daemon=True).start()

    # ---- 先寫好 ----
    def ahead(self):
        """要不要先寫好。這台電腦的模型預設要；外部 API 要錢，每一組各自打開才算（記著什麼時候打開的）。"""
        source = self.rewriter.source
        return str(source.id) in self.settings.get("story_paid") if self.rewriter.pays() else self.settings.get("story_ahead")

    def set_ahead(self, on):
        source = self.rewriter.source
        if self.rewriter.pays():
            paid = {k: v for k, v in self.settings.get("story_paid").items() if k != str(source.id)}
            self.settings.update({"story_paid": {**paid, **({str(source.id): time.time()} if on else {})}})
        else:
            self.settings.update({"story_ahead": on})
        self._fails = 0
        self.rewriter.wake()

    def _next(self):
        """今天還有什麼可以先做：("zh", 哪一篇) 或 ("write", 來源, 單字)。沒讀過短文的人用不到；很久沒讀就停。"""
        now, native = time.time(), self.words.packs.native.code
        if day_start(now) != self._day:
            self._day, self._fails = day_start(now), 0
        if self._now or self._fails >= FAILS_MAX:
            return None
        last = self.db.one("SELECT source, lang, native, read_at FROM my_story WHERE read_at IS NOT NULL ORDER BY read_at DESC LIMIT 1")
        last = last if last and last["native"] == native else None
        source = self.rewriter.source
        opened = self.settings.get("story_paid").get(str(source.id), 0) if self.rewriter.pays() else 0     # 自己打開的，還沒讀過第一篇也先寫
        if now - max(last["read_at"] if last else 0, opened) > QUIET_DAYS * DAY_S:
            return None
        kind, lang = (last["source"], last["lang"]) if last else ("due", "")
        for s in self.unread(kind, lang, now):
            if s["id"] in self._turning:
                return None
            if not s["translated"] and s["id"] not in self._tried:
                return "zh", s
        targets = self.pick(kind, lang, now) if self.ahead() else None
        return ("write", kind, targets) if targets else None

    @staticmethod
    def _anyone(fn, people):
        """一個人一個人問有沒有事做，問到就停。"""
        for person in people:
            with who.acting(person):
                got = fn()
            if got:
                return got
        return None

    def idle_job(self, model, people=(who.FIRST,)):
        return self._anyone(lambda: self._idle(model), people)

    def _idle(self, model):
        """這台電腦的模型閒著時先把今天要寫的全部寫好，一次一篇，讀完一篇才不用等下一篇。"""
        what, *rest = self._next() or [None]
        if what == "zh":
            s = rest[0]
            ask, size, sents, pair, system = self._zh_ask(s)

            def told(raw):
                if raw:
                    self._zh_save(s, raw, sents, pair, system, model)
                    self.hub.send("story", person=who.me())
                else:
                    self._fails += 1
            return ask, size, who.carry(told), {"kind": "STORY-ZH"}
        if not what:
            return None
        source, targets = rest
        genres = self.genres()
        ask, most, pair, level, note = self._ask(targets, genres)

        def done(raw):
            got = self._good(raw, targets, pair, genres)
            if not got:
                self._fails += 1
                return
            self._save(got[1], source, targets, pair, level, ask[0]["content"], model)
            self.hub.send("story", person=who.me())
        return ask, most, who.carry(done), note

    def ahead_outside(self, people=(who.FIRST,)):
        self._anyone(self._outside, people)

    def _outside(self):
        """外部 API 打開了〔先寫好〕：另外開一條去寫，不佔改寫的位子，翻頁、查字也不會把寫到一半的中斷（中斷了一樣要付錢）。"""
        source = self.rewriter.source
        if not self.rewriter.pays() or not source.ready or not self.ahead():
            return
        with self._lock:
            what, *rest = self._next() or [None]
            if what == "zh":
                self._tried.add(rest[0]["id"])
                run = self._translate, (rest[0]["id"],)
            elif what:
                kind, targets = rest
                self._now, self._error = {"source": kind, "lang": targets[0]["lang"]}, ""
                run = self._write, (kind, targets, self.genres(), True)
            else:
                return False
        threading.Thread(target=who.carry(run[0]), args=run[1], daemon=True).start()
        return True

    # ---- 給頁面 ----
    def look(self, source, lang, read=True):
        """現在這一篇（沒有就是 null）、在不在寫、還有幾個字、外部 API 一篇大約多少。read＝使用者打開來看了。"""
        now = time.time()
        ready = self.unread(source, lang, now)
        story = ready[0] if ready else None
        if story and read and story["read_at"] is None:
            self.db.run("UPDATE story SET read_at=? WHERE person=me() AND id=?", (now, story["id"]))
            self.rewriter.wake()     # 可以開始寫下一篇了
        with self._lock:
            writing, error = bool(self._now) and self._now["source"] == source and (not lang or self._now["lang"] in ("", lang)), self._error
        targets = [] if story else self.pick(source, lang, now)
        queue = self.review.queue(lang=lang, now=now)
        source_ = self.rewriter.source
        return {"story": self._public(story, now) if story else None, "writing": writing, "error": error, "ready": self.rewriter.ready, "words": len(queue["cards"]), "quick": sum(c["quick"] for c in queue["cards"]), "langs": queue["langs"], "next": [w["word"] for w in targets],
                "outside": self.rewriter.pays(), "price": self.price(source, lang) if self.rewriter.pays() else None,
                "genres": [{"id": g, "name": tr(name)} for g, (name, _) in GENRES.items()]}

    def _public(self, s, now):
        pair, alive = self.words.packs.pair(s["lang"]), set(self._alive(s, now))
        words = []
        for n, w in enumerate(s["words"]):
            card = self.review._one(w["id"]) if n in alive else None
            words.append({"word": w["word"], "on": n in alive, "said": w["zh"], **({k: card[k] for k in ("id", "ipa", "zh", "from_model", "clicks", "next", "seen")} if card else {})})
        return {**{k: s[k] for k in ("id", "at", "lang", "level", "genre", "title", "paras", "marks")}, "words": words, "translated": bool(s["translated"]), "translating": s["id"] in self._turning, "pack": self.words.packs.public(s["lang"]), "gap": " " if pair.book.cut.space else ""}

    def options(self):
        """〔短文設定〕：長度、類型、先寫好。外部 API 每一種長度各要多少、一天大約幾篇。"""
        source, day = self.rewriter.source, self.settings.get("review_day")
        return {"size": self.settings.get("story_size"), "few": FEW,
                "sizes": [{"id": k, "words": v[0], "put": v[1], "a_day": -(-day // v[1]), "price": self.price("due", "", k) if self.rewriter.pays() else None} for k, v in SIZES.items()],
                "genres": [{"id": g, "name": tr(name), "on": g in self.settings.get("story_genres")} for g, (name, _) in GENRES.items()],
                "outside": self.rewriter.pays(), "ahead": self.ahead(), "quiet": QUIET_DAYS}

    def price(self, source, lang, size=None):
        """外部 API 寫一篇（加翻譯）大約多少。這個長度用過兩篇以上就拿實際的平均，不然從字元數推。沒給 size＝下一篇的長度。"""
        targets = self.pick(source, lang)
        size = size or self.size(len(targets))
        words = SIZES[size][0]
        real, known = [0, 0], True
        number = self.rewriter.source.id
        for kind in ("STORY", "STORY-ZH"):
            r = self.db.one("SELECT count(*) n, avg(tok_in) a, avg(tok_out) b FROM usage WHERE source_id=? AND kind=? AND words=? AND exact=1", (number, kind, words))
            known = known and r["n"] >= 2
            real = [real[0] + (r["a"] or 0), real[1] + (r["b"] or 0)]
        if not known:
            targets = (targets * SIZES[size][1])[:SIZES[size][1]] or [{"id": 0, "lang": "en", "word": "word", "zh": "", "seen": "word " * 12}] * SIZES[size][1]
            pair = self.words.packs.pair(targets[0]["lang"])
            sent = sum(guess(m["content"]) for m in self._ask(targets, self.genres(), size)[0])
            real = [sent + (0 if pair.same else guess(self.prompts.system(pair.tag, pair)) + 2 * words), 1.9 * words + (0 if pair.same else 2.5 * words)]
        r = self.db.one("SELECT name, price_in, price_out, currency FROM source WHERE id=?", (number,)) or {}
        cost = None if r.get("price_in") is None or r.get("price_out") is None else (real[0] * r["price_in"] + real[1] * r["price_out"]) / 1e6
        return {"tokens": round(sum(real)), "cost": cost, "currency": r.get("currency", "USD"), "known": known, "name": r.get("name", "")}

    def _open(self, number):
        rows = self._rows("id=? AND done_at IS NULL AND gone_at IS NULL", number)
        if not rows:
            raise BadStory(tr("這一篇已經不在了。"))
        return rows[0]

    def _marks(self, story, marks):
        if not isinstance(marks, dict) or not all(isinstance(k, str) and k.isdecimal() and int(k) < len(story["words"]) and not isinstance(v, bool) and v in MARKS for k, v in marks.items()):
            raise BadStory(tr("marks 不對"))
        return marks

    def note(self, number, marks):
        """讀到一半：點過哪幾個字、選了什麼。還不算作答。"""
        with self._lock:
            self.db.run("UPDATE story SET marks=? WHERE person=me() AND id=?", (dumps(self._marks(self._open(number), marks)), number))

    def skip(self, number):
        """換一篇：這一篇不要了，字還在今天要複習的裡面。"""
        with self._lock:
            self._open(number)
            self.db.run("UPDATE story SET gone_at=? WHERE person=me() AND id=?", (time.time(), number))
        if self.rewriter.pays():
            self.rewriter.wake()     # 打開了〔先寫好〕：接著寫下一篇

    def keep(self, number):
        """按錯了〔換一篇〕：拿回來。"""
        with self._lock:
            if not self._rows("id=? AND done_at IS NULL AND gone_at IS NOT NULL", number):
                raise BadStory(tr("這一篇收不回來了。"))
            self.db.run("UPDATE story SET gone_at=NULL WHERE person=me() AND id=?", (number,))

    def finish(self, number, marks, now=None):
        """按了〔完成〕：沒點過的當作記得，一次全部記錄。回傳給〔復原〕用的東西。"""
        now = now or time.time()
        with self._lock:
            story = self._open(number)
            marks = self._marks(story, marks)
            alive = self._alive(story, now)
            self.db.run("UPDATE story SET done_at=?, marks=? WHERE person=me() AND id=?", (now, dumps(marks), number))     # 先記：連按兩下不會記兩次
            did = {"logs": [], "known": [], "removed": []}
            for n in alive:
                how, i = marks.get(str(n), GOOD), story["words"][n]["id"]
                if how == "known":
                    self.review.know([i], True, now)
                    did["known"].append(i)
                elif how == "remove":
                    self.words.remove(i)
                    did["removed"].append(i)
                else:
                    did["logs"].append(self.review.grade(i, how, "story", now)["log"])
        self.rewriter.wake()
        return {"undo": did, "count": len(alive)}

    def undo(self, number, did):
        """收回剛才的〔完成〕：回到還沒按之前，選過的都在。"""
        with self._lock:
            rows = self._rows("id=? AND done_at IS NOT NULL", number)
            if not rows or not isinstance(did, dict) or not all(isinstance(did.get(k), list) and all(type(i) is int for i in did[k]) for k in ("logs", "known", "removed")):
                raise BadStory(tr("這一篇收不回來了。"))
            for log in reversed(did["logs"]):
                self.review.undo(log)
            self.review.know(did["known"], False)
            self.words.restore(*did["removed"])
            self.db.run("UPDATE story SET done_at=NULL WHERE person=me() AND id=?", (number,))


def share(n, most):
    """還有 n 個字、一篇最多 most 個時，下一篇放幾個。"""
    return -(-n // -(-n // most)) if n else 0


def near(count):
    """這麼多字的一篇算哪一種長度：費用照長度分開記。"""
    return min((v[0] for v in SIZES.values()), key=lambda w: abs(w - count))


def guess(text):
    """大約幾個 token：英文 4 個字元一個，中文一個字一個。"""
    wide = sum(ord(c) > 0x24F for c in text)
    return round((len(text) - wide) / 4 + wide)
