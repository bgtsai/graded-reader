"""單詞本，以及查字、整句翻譯的存檔。

一個原形一筆（word），每點一次記一筆（click）：在哪本書、哪一句、什麼時候、看的是哪一級。
模型的回答另外存（answer），同一句只問一次；沒翻的句子等模型閒著時補。"""
import hashlib
import json
import time

from . import prompts, segment, who
from .db import dumps
from .review import STEPS
from .text import tr

KEEP_S = 30 * 86400  # 移除的字在回收桶放這麼久，之後才真的刪掉
ANSWER = {prompts.SENSE: "sense", prompts.SENTENCE: "zh"}  # 提示詞的種類 → answer 表的 kind


def answer_kind(name, native, own=0):
    """繁體中文是最早的，照舊；其他母語後面加代碼，換母語再換回來，以前問過的還在。own＝只給這個人看的（用他自己的提示詞問的、自己重做的）。"""
    kind = name if native.code == "zh-Hant" else f"{name}-{native.code}"
    return f"{kind}@{own}" if own else kind


def mine_sql(kind, person="me()"):
    """自己的、大家的都算（給 SQL 的 IN）。kind 是上面組出來的，不是使用者打的。"""
    return f"('{kind}','{kind}@'||{person})"
WORD_MAX = 80
TEXT_MAX = 2000
IDLE_FAILS = 2
ALONE = "(no sentence; give its most common meaning)"   # 單字表的字沒有句子
EDGE = "\"'“”‘’«»„‹›「」『』()[]{}.,;:!?…。，、；：！？—–-_* "   # 拖曳選字時前後帶到的標點


class BadWord(ValueError):
    pass


def key_of(book, *parts):
    return hashlib.sha256((segment.salt(book) + "\n".join(segment.normal(p) for p in parts)).encode()).hexdigest()[:32]


def zh_key(text, book):
    return key_of(book, text)


def sense_key(word, sentence, book):
    return key_of(book, word.lower(), sentence)


def word_key(name, book):
    """同一個人同一種語言裡不重複。第 1 個人、英文是最早的，照舊；其他的前面加代碼，不同人的同一個字才是兩筆。"""
    key = name.lower() if book.code == "en" else f"{book.code}:{name.lower()}"
    return key if who.me() == who.FIRST else f"{who.me()}|{key}"


class Words:
    def __init__(self, db, dictionary, hub, said, packs):
        self.db, self.dict, self.hub, self.prompts, self.packs = db, dictionary, hub, said, packs
        self._fails, self._ranks = {}, {}
        self.review = None       # 由外面接上（review.py）
        self.names = None        # 由外面接上：人名表（names.py）
        self.saved = None        # 由外面接上：收藏的句子（sentences.py）
        self.pair_of = lambda book_id: packs.pair()   # 由外面接上：這本書是哪種語言（books.pair）

    # ---- 模型的回答 ----
    def answer(self, name, key):
        """自己的優先。"""
        kind = answer_kind(name, self.packs.native)
        r = self.db.one(f"SELECT out FROM answer WHERE kind IN {mine_sql(kind)} AND key=? ORDER BY kind=?", (key, kind))
        return json.loads(r["out"]) if r else None

    def _own(self, kind, pair):
        """現在這個人問到的存在哪裡：有自己的提示詞（或自己說要重做）就只給自己。"""
        return who.me() if any(self.prompts.apart(kind, pair, who.me())) else 0

    def _counts(self, kind, version, pair, mine):
        """這個回答還算數嗎：改了提示詞、按了〔重做〕的，下次查到就重問。對照頁翻的中文不是這裡問的，照樣算。mine＝存在自己那一份的。"""
        only = self.prompts.only(kind, pair)
        return not only or mine and not self._own(kind, pair) or version == only or (kind == prompts.SENTENCE and not pair.same and version == self.prompts.version(pair.tag, pair))

    def old(self, kind, version, pair, mine=False):
        """不是用這個版本的提示詞問的有幾個。各種語言的書混在一起存，只數得出「這個版本以外」裡出自這種書的。"""
        other = self.prompts.version(pair.tag, pair) if kind == prompts.SENTENCE and not pair.same else version
        name = answer_kind(ANSWER[kind], pair.native)
        if not mine:
            return self.db.one("SELECT count(*) n FROM answer WHERE kind=? AND prompt NOT IN (?,?) AND lang=?", (name, version, other, pair.book.code))["n"]
        # 只算自己的單詞本裡用得到的：別人查過多少不關他的事
        return self.db.one(f"SELECT count(DISTINCT c.{ANSWER[kind]}_key) n FROM click c JOIN my_word w ON w.id=c.word_id AND w.lang=? JOIN answer a ON a.key=c.{ANSWER[kind]}_key AND a.kind IN {mine_sql(name)}"
                           " WHERE NOT EXISTS(SELECT 1 FROM answer b WHERE b.key=a.key AND b.kind IN " + mine_sql(name) + " AND b.prompt IN (?,?))", (pair.book.code, version, other))["n"]

    def _ready(self, kind, key, pair):
        name = answer_kind(ANSWER[kind], pair.native)
        for r in self.db.all(f"SELECT kind, out, prompt FROM answer WHERE kind IN {mine_sql(name)} AND key=? ORDER BY kind=?", (key, name)):
            if self._counts(kind, r["prompt"], pair, r["kind"] != name):
                return json.loads(r["out"])
        return None

    def _save(self, kind, key, out, model, version, pair, own=0):
        self._write(kind, key, out, model, version, time.time(), pair, own)
        self.hub.send("answer", person=own or None, what=kind, key=key)

    def _write(self, kind, key, out, model, version, at, pair, own=0):
        self.db.run("INSERT INTO answer(kind,key,out,model,prompt,at,lang) VALUES(?,?,?,?,?,?,?) ON CONFLICT(kind,key) DO UPDATE SET out=excluded.out, model=excluded.model, prompt=excluded.prompt, at=excluded.at",
                    (answer_kind(kind, pair.native, own), key, dumps(out), model, version, at, pair.book.code))

    def keep(self, sentences, out, model, version, pair, own=0):
        """對照的中文翻好一段：整句卡片與單詞本用同一份，不另外再問。own＝只給這個人看的。"""
        now = time.time()
        with self.db.tx():
            for s, zh in zip(sentences, out):
                if zh:
                    self._write("zh", zh_key(s, pair.book), {"zh": zh}, model, version, now, pair, own)

    def _clean(self, raw, pair):
        text = " ".join(raw.split())
        return self.dict.traditional(text) if self.dict and pair.native.post == "zh-hant" else text

    def sense(self, word, sentence, simpler, rewriter, pair, book_id=None):
        """這個字在這句話裡的意思。simpler＝同一句的改寫，順便問改寫用了哪個字；改寫裡找不到的不算。"""
        key = sense_key(word, sentence, pair.book)
        old = self._ready(prompts.SENSE, key, pair)
        if old and (not simpler or old["simple"] is not None):
            return old
        system = self.prompts.system(prompts.SENSE, pair)
        raw = rewriter.ask(prompts.sense(system, word, sentence, simpler, pair.same), 80, slot="card", book_id=book_id)
        first, _, rest = raw.strip().partition("\n")
        out = {"zh": self._clean(first, pair), "simple": None}
        if simpler:
            said = " ".join(rest.split()).strip("\"'“”.,;:-– ")
            real = said and said.lower() in simpler.lower() and said.lower() != word.lower()
            out["simple"] = said if real and len(said) < len(simpler) / 2 else ""
        if not out["zh"]:
            return {"zh": "", "simple": ""}
        self._save("sense", key, out, raw.model, prompts.version_of(system), pair, self._own(prompts.SENSE, pair))
        return out

    def translate(self, text, before, rewriter, pair, book_id=None):
        key = zh_key(text, pair.book)
        old, system = self._ready(prompts.SENTENCE, key, pair), self.prompts.system(prompts.SENTENCE, pair)
        if old:
            return old
        names = self.names.of(book_id, [text], pair) if self.names else {}
        raw = rewriter.ask(prompts.translate(system, text, before, self.names.note(names, pair) if names else "", pair.book.hints), 600, slot="card", book_id=book_id)
        got = self._clean(raw, pair)
        out = {"zh": self.names.fix(text, got, names)[0] if names else got}
        if out["zh"]:
            self._save("zh", key, out, raw.model, prompts.version_of(system), pair, self._own(prompts.SENTENCE, pair))
        return out

    def idle_job(self, model, people=(who.FIRST,)):
        """模型閒著時補一句：先補句子的中文，再補詞典裡沒有的字。沒有要補的回傳 None。people＝這個模型替哪些人補。"""
        theirs = f"w.person IN ({','.join(str(int(p)) for p in people)})"
        kinds = {n: answer_kind(n, self.packs.native) for n in ("zh", "sense")}
        for r in self.db.all("SELECT c.sentence, c.zh_key, c.book_id, w.lang, w.person FROM click c JOIN word w ON w.id=c.word_id"
                             f" WHERE {theirs} AND NOT EXISTS(SELECT 1 FROM answer a WHERE a.key=c.zh_key AND a.kind IN {mine_sql(kinds['zh'], 'w.person')}) AND c.sentence<>'' AND w.removed_at IS NULL ORDER BY c.id DESC"):
            pair = self._pair(r["lang"])
            if pair and not pair.same and self._fails.get(r["zh_key"], 0) < IDLE_FAILS:
                return self.sentence_job(r["zh_key"], r["sentence"], r["book_id"], pair, r["person"], model)
        if self.saved:
            job = self.saved.idle_job(model, people)
            if job:
                return job
        for r in self.db.all("SELECT c.surface, c.shown, c.sense_key, w.lang, w.person FROM click c JOIN word w ON w.id=c.word_id"
                             f" WHERE {theirs} AND NOT EXISTS(SELECT 1 FROM answer a WHERE a.key=c.sense_key AND a.kind IN {mine_sql(kinds['sense'], 'w.person')}) AND w.zh='' AND c.shown<>'' AND w.removed_at IS NULL ORDER BY c.id DESC"):
            pair = self._pair(r["lang"])
            if pair and self._fails.get(r["sense_key"], 0) < IDLE_FAILS:
                return self._job("sense", r["sense_key"], prompts.sense(self.prompts.system(prompts.SENSE, pair, whose=r["person"]), r["surface"], r["shown"], same=pair.same), 80, model, lambda zh: {"zh": zh, "simple": None}, pair, r["person"])
        bare = self._bare(kinds["sense"], theirs)
        if bare:
            word, key, pair, person = bare
            return self._job("sense", key, prompts.sense(self.prompts.system(prompts.SENSE, pair, whose=person), word, ALONE, same=pair.same), 80, model, lambda zh: {"zh": zh, "simple": None}, pair, person)
        return None

    def sentence_job(self, key, text, book_id, pair, person, model):
        """補一句的翻譯：單詞本的例句、收藏的句子共用。"""
        names = self.names.of(book_id, [text], pair) if self.names else {}
        return self._job("zh", key, prompts.translate(self.prompts.system(prompts.SENTENCE, pair, whose=person), text, names=self.names.note(names, pair) if names else "", hints=pair.book.hints), 600, model,
                         lambda zh: {"zh": self.names.fix(text, zh, names)[0] if names else zh}, pair, person)

    def _bare(self, name, theirs):
        """單字表裡沒有意思的下一個字：詞典沒有、使用者沒附、讀書時沒查過。沒有是 None。"""
        rows = self.db.all("SELECT DISTINCT w.id, w.word, w.lang, w.person FROM wordlist l JOIN wordlist_word lw ON lw.list_id=l.id JOIN word w ON w.id=lw.word_id WHERE " + theirs + " AND l.gone_at IS NULL AND w.removed_at IS NULL AND w.zh=''"
                           " AND NOT EXISTS(SELECT 1 FROM wordlist_word o WHERE o.word_id=w.id AND o.zh<>'') AND NOT EXISTS(SELECT 1 FROM click c WHERE c.word_id=w.id) ORDER BY l.id, lw.n")
        have = {(r["kind"], r["key"]) for r in self.db.all("SELECT kind, key FROM answer WHERE kind=? OR kind GLOB ?", (name, f"{name}@*"))} if rows else ()
        for r in rows:
            pair = self._pair(r["lang"])
            key = pair and sense_key(r["word"], ALONE, pair.book)
            if pair and not {(name, key), (f"{name}@{r['person']}", key)} & have and self._fails.get(key, 0) < IDLE_FAILS:
                return r["word"], key, pair, r["person"]
        return None

    def meaning(self, word, lang):
        """沒有句子時問過的意思。還沒問過是空的。"""
        pair = self._pair(lang)
        return (self.answer("sense", sense_key(word, ALONE, pair.book)) or {"zh": ""})["zh"] if pair else ""

    def explain(self, word_id, rewriter):
        """單字表的字詞典裡沒有，使用者想馬上知道：現在就問。"""
        r = self.db.one("SELECT word, lang FROM my_word WHERE id=?", (word_id,))
        pair = r and self._pair(r["lang"])
        return self.sense(r["word"], ALONE, "", rewriter, pair) if pair else None

    def _pair(self, lang):
        """那種語言的包拿掉了就先不補，不能拿別種語言的提示詞問。"""
        return self.packs.pair(lang) if lang in self.packs.books else None

    def _job(self, kind, key, messages, size, model, wrap, pair, person):
        """person＝替誰補的：他有自己的提示詞，補的就只給他。"""
        with who.acting(person):
            own = self._own(prompts.SENTENCE if kind == "zh" else prompts.SENSE, pair)

        def done(raw):
            """raw 是 None＝模型出錯；被插隊中斷的不會來這裡。"""
            text = self._clean(raw or "", pair)
            if text:
                self._save(kind, key, wrap(text), model, prompts.version_of(messages[0]["content"]), pair, own)
            else:
                self._fails[key] = self._fails.get(key, 0) + 1
        return messages, size, done

    def lookup(self, text, pair):
        """詞典。沒有那種語言的詞典＝找不到，畫面改問模型；詞典的解釋是中文，母語不是中文就不拿。"""
        if not self.dict or pair.book.dictionary != "en":
            return {"text": " ".join(text.split()).strip(EDGE), "entries": [], "parts": [], "proper": False}
        found = self.dict.lookup(text)
        if pair.native.code != "zh-Hant":
            for e in [*found["entries"], *(e for p in found["parts"] for e in p["entries"])]:
                e.update(zh=[], form="")
        return found

    # ---- 單詞本 ----
    def add(self, d):
        def text(name, size=TEXT_MAX):
            v = d.get(name, "")
            if not isinstance(v, str):
                raise BadWord(tr("{0} 要是文字", name))
            return segment.normal(v)[:size]
        surface, book = text("word", 1000), d.get("book_id")
        if not surface or len(surface) > WORD_MAX:
            raise BadWord(tr("要加入的字是空的，或太長了。"))
        if book is not None and (isinstance(book, bool) or not isinstance(book, int)):
            raise BadWord(tr("book_id 不對"))
        lang, tongue = text("lang", 24), text("tongue", 24)     # tongue＝練單字換進去的字，跟書不是同一種語言
        pair = self.packs.pair(tongue or lang) if tongue or book is None and lang else self.pair_of(book)     # 短文裡的字沒有書，照短文的語言
        found = self.lookup(surface, pair)
        hit = found["entries"][0] if found["entries"] else None
        name = hit["word"] if hit else found["text"] or surface
        sentence, shown = text("sentence"), text("shown") or text("sentence")
        now = time.time()
        with self.db.tx():
            self._purge(now)
            self.db.run("INSERT INTO word(key,word,ipa,zh,added_at,lang,native,person) VALUES(?,?,?,?,?,?,?,me()) ON CONFLICT(key) DO UPDATE SET"
                        " added_at=CASE WHEN removed_at IS NULL AND EXISTS(SELECT 1 FROM click c WHERE c.word_id=word.id) THEN added_at ELSE excluded.added_at END, removed_at=NULL",
                        (word_key(name, pair.book), name, hit["ipa"] if hit else "", hit["zh"][0] if hit and hit["zh"] else "", now, pair.book.code, pair.native.code))
            w = self.db.one("SELECT id FROM word WHERE key=?", (word_key(name, pair.book),))["id"]
            self.db.run("INSERT INTO click(word_id,at,book_id,title,chapter,cfi,surface,sentence,shown,level,zh_key,sense_key) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (w, now, book, text("title", 500), text("chapter", 500), text("cfi", 1000), surface, sentence, shown, text("level", 24),
                         zh_key(sentence, pair.book), sense_key(surface, shown, pair.book)))
            if self.review:
                self.review.met(w, now)
            n = self.db.one("SELECT count(*) n FROM click WHERE word_id=?", (w,))["n"]
        return {"id": w, "word": name, "clicks": n}

    def remove(self, *ids):
        now = time.time()
        with self.db.tx():
            for i in ids:
                self.db.run("UPDATE word SET removed_at=? WHERE id=? AND person=me() AND removed_at IS NULL", (now, i))

    def restore(self, *ids):
        """回傳還在的有幾個（移除太久的已經真的刪掉了）。"""
        with self.db.tx():
            for i in ids:
                self.db.run("UPDATE word SET removed_at=NULL WHERE id=? AND person=me()", (i,))
            return sum(self.db.one("SELECT 1 FROM my_word WHERE id=?", (i,)) is not None for i in ids)

    def removed(self):
        """回收桶：最近移除的在前。until＝什麼時候真的刪掉。"""
        self._purge(time.time())
        return [{**r, "until": r["removed_at"] + KEEP_S} for r in self.db.all(
            "SELECT id, word, zh, removed_at FROM my_word WHERE removed_at IS NOT NULL ORDER BY removed_at DESC, id DESC")]

    def purge(self, *ids):
        """清空回收桶。只刪得掉已經在回收桶裡的。"""
        with self.db.tx():
            for i in ids:
                self.db.run("DELETE FROM word WHERE id=? AND person=me() AND removed_at IS NOT NULL", (i,))

    def _easy(self, word, lang):
        book = self.packs.books.get(lang)
        if not book or not book.known:
            return False
        if (lang, word) not in self._ranks:
            rank = book.freq or (self.dict.rank if self.dict and book.dictionary else None)
            self._ranks[lang, word] = rank(word) if rank else None
        return self._ranks[lang, word] is not None and self._ranks[lang, word] <= book.known

    def _purge(self, now):
        self.db.run("DELETE FROM word WHERE removed_at<?", (now - KEEP_S,))

    def all(self):
        self._purge(time.time())
        # 單字表的字（wordlist.py）開始學了才列出來；own＝使用者自己附的意思，list＝在哪一張表
        rows = self.db.all("SELECT w.id, w.word, w.ipa, w.zh, w.lang, w.added_at, count(c.id) AS clicks, coalesce(max(c.at), w.added_at) AS last_at,"
                           " (SELECT lw.zh FROM wordlist_word lw WHERE lw.word_id=w.id AND lw.zh<>'' ORDER BY lw.list_id LIMIT 1) AS own,"
                           " (SELECT l.name FROM wordlist_word lw JOIN wordlist l ON l.id=lw.list_id WHERE lw.word_id=w.id ORDER BY l.id LIMIT 1) AS list"
                           " FROM my_word w LEFT JOIN click c ON c.word_id=w.id WHERE w.removed_at IS NULL AND (c.id IS NOT NULL OR EXISTS(SELECT 1 FROM review r WHERE r.word_id=w.id))"
                           " GROUP BY w.id ORDER BY w.added_at DESC, w.id DESC")
        books = {}
        # 照時間順序：出處寫第一次遇到它的那本
        for r in self.db.all("SELECT word_id, book_id, title FROM click WHERE word_id IN (SELECT id FROM my_word) GROUP BY word_id, book_id, title ORDER BY min(id)"):
            books.setdefault(r["word_id"], []).append({"id": r["book_id"], "title": r["title"]})
        senses = answer_kind("sense", self.packs.native)   # 同一句自己的、大家的都有時，後面那一筆（自己的）蓋過去
        sense = {r["word_id"]: json.loads(r["out"])["zh"] for r in self.db.all(
            f"SELECT c.word_id, a.out FROM click c JOIN my_word w ON w.id=c.word_id AND w.zh='' JOIN answer a ON a.kind IN {mine_sql(senses)} AND a.key=c.sense_key ORDER BY c.id DESC, a.kind<>?", (senses,))}
        states = self.review.states() if self.review else {}
        return [{**r, **states.get(r["id"], {"state": "new", "due": None, "left": STEPS}), "easy": self._easy(r["word"], r["lang"]), "zh": r["own"] or r["zh"] or sense.get(r["id"]) or self.meaning(r["word"], r["lang"]), "from_model": not (r["own"] or r["zh"]), "books": books.get(r["id"], [])} for r in rows]

    def detail(self, word_id):
        """每次點的句子，新的在前；同一句點好幾次只列一次。"""
        out = {}
        for r in self.db.all("SELECT c.*, b.on_shelf FROM click c JOIN my_word w ON w.id=c.word_id LEFT JOIN my_book b ON b.id=c.book_id WHERE c.word_id=? ORDER BY c.id DESC", (word_id,)):
            same = (r["book_id"], r["zh_key"], r["shown"])
            if same in out:
                out[same]["times"] += 1
                continue
            said = {n: (self.answer(n, r[f"{n}_key"]) or {"zh": ""})["zh"] for n in ("zh", "sense")}
            out[same] = {k: r[k] for k in ("at", "book_id", "title", "chapter", "cfi", "surface", "sentence", "shown", "level")} | {
                "times": 1, "on_shelf": bool(r["on_shelf"]), **said}
        return list(out.values())
