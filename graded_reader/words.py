"""單詞本，以及查字、整句翻譯的存檔。

一個原形一筆（word），每點一次記一筆（click）：在哪本書、哪一句、什麼時候、看的是哪一級。
模型的回答另外存（answer），同一句只問一次；沒翻的句子等模型閒著時補。"""
import hashlib
import json
import time

from . import prompts, segment
from .db import dumps
from .dictionary import LEVEL_RANK
from .review import STEPS
from .settings import ZH

KEEP_S = 30 * 86400  # 移除的字在回收桶放這麼久，之後才真的刪掉
ANSWER = {prompts.SENSE: "sense", prompts.SENTENCE: "zh"}  # 提示詞的種類 → answer 表的 kind
WORD_MAX = 80
TEXT_MAX = 2000
IDLE_FAILS = 2
EASY_RANK = LEVEL_RANK["B1"]  # 常見字：排名在這之前，可能早就會


class BadWord(ValueError):
    pass


def key_of(*parts):
    return hashlib.sha256("\n".join(segment.normal(p) for p in parts).encode()).hexdigest()[:32]


def zh_key(text):
    return key_of(text)


def sense_key(word, sentence):
    return key_of(word.lower(), sentence)


class Words:
    def __init__(self, db, dictionary, hub, said):
        self.db, self.dict, self.hub, self.prompts = db, dictionary, hub, said
        self._fails, self._ranks = {}, {}
        self.review = None       # 由外面接上（review.py）

    # ---- 模型的回答 ----
    def answer(self, kind, key):
        r = self.db.one("SELECT out FROM answer WHERE kind=? AND key=?", (kind, key))
        return json.loads(r["out"]) if r else None

    def _counts(self, kind, version):
        """這個回答還算數嗎：改了提示詞、按了〔重做〕的，下次查到就重問。對照頁翻的中文不是這裡問的，照樣算。"""
        only = self.prompts.only(kind)
        return not only or version == only or (kind == prompts.SENTENCE and version == self.prompts.version(ZH))

    def old(self, kind, version):
        """不是用這個版本的提示詞問的有幾個。"""
        other = self.prompts.version(ZH) if kind == prompts.SENTENCE else version
        return self.db.one("SELECT count(*) n FROM answer WHERE kind=? AND prompt NOT IN (?,?)", (ANSWER[kind], version, other))["n"]

    def _ready(self, kind, key):
        r = self.db.one("SELECT out, prompt FROM answer WHERE kind=? AND key=?", (ANSWER[kind], key))
        return json.loads(r["out"]) if r and self._counts(kind, r["prompt"]) else None

    def _save(self, kind, key, out, model, version):
        self._write(kind, key, out, model, version, time.time())
        self.hub.send("answer", what=kind, key=key)

    def _write(self, kind, key, out, model, version, at):
        self.db.run("INSERT INTO answer VALUES(?,?,?,?,?,?) ON CONFLICT(kind,key) DO UPDATE SET out=excluded.out, model=excluded.model, prompt=excluded.prompt, at=excluded.at",
                    (kind, key, dumps(out), model, version, at))

    def keep(self, sentences, out, model, version):
        """對照的中文翻好一段：整句卡片與單詞本用同一份，不另外再問。"""
        now = time.time()
        with self.db.tx():
            for s, zh in zip(sentences, out):
                if zh:
                    self._write("zh", zh_key(s), {"zh": zh}, model, version, now)

    def _clean(self, raw):
        text = " ".join(raw.split())
        return self.dict.traditional(text) if self.dict else text

    def sense(self, word, sentence, simpler, rewriter, book_id=None):
        """這個字在這句話裡的意思。simpler＝同一句的改寫，順便問改寫用了哪個字；改寫裡找不到的不算。"""
        key = sense_key(word, sentence)
        old = self._ready(prompts.SENSE, key)
        if old and (not simpler or old["simple"] is not None):
            return old
        system = self.prompts.system(prompts.SENSE)
        raw = rewriter.ask(prompts.sense(system, word, sentence, simpler), 80, slot="card", book_id=book_id)
        first, _, rest = raw.strip().partition("\n")
        out = {"zh": self._clean(first), "simple": None}
        if simpler:
            said = " ".join(rest.split()).strip("\"'“”.,;:-– ")
            real = said and said.lower() in simpler.lower() and said.lower() != word.lower()
            out["simple"] = said if real and len(said) < len(simpler) / 2 else ""
        if not out["zh"]:
            return {"zh": "", "simple": ""}
        self._save("sense", key, out, rewriter.source.model, prompts.version_of(system))
        return out

    def translate(self, text, before, rewriter, book_id=None):
        key = zh_key(text)
        old, system = self._ready(prompts.SENTENCE, key), self.prompts.system(prompts.SENTENCE)
        if old:
            return old
        out = {"zh": self._clean(rewriter.ask(prompts.translate(system, text, before), 600, slot="card", book_id=book_id))}
        if out["zh"]:
            self._save("zh", key, out, rewriter.source.model, prompts.version_of(system))
        return out

    def idle_job(self, model):
        """模型閒著時補一句：先補句子的中文，再補詞典裡沒有的字。沒有要補的回傳 None。"""
        for r in self.db.all("SELECT c.sentence, c.zh_key FROM click c JOIN word w ON w.id=c.word_id LEFT JOIN answer a ON a.kind='zh' AND a.key=c.zh_key"
                             " WHERE a.key IS NULL AND c.sentence<>'' AND w.removed_at IS NULL ORDER BY c.id DESC"):
            if self._fails.get(r["zh_key"], 0) < IDLE_FAILS:
                return self._job("zh", r["zh_key"], prompts.translate(self.prompts.system(prompts.SENTENCE), r["sentence"]), 600, model, lambda zh: {"zh": zh})
        for r in self.db.all("SELECT c.surface, c.shown, c.sense_key FROM click c JOIN word w ON w.id=c.word_id LEFT JOIN answer a ON a.kind='sense' AND a.key=c.sense_key"
                             " WHERE a.key IS NULL AND w.zh='' AND c.shown<>'' AND w.removed_at IS NULL ORDER BY c.id DESC"):
            if self._fails.get(r["sense_key"], 0) < IDLE_FAILS:
                return self._job("sense", r["sense_key"], prompts.sense(self.prompts.system(prompts.SENSE), r["surface"], r["shown"]), 80, model, lambda zh: {"zh": zh, "simple": None})
        return None

    def _job(self, kind, key, messages, size, model, wrap):
        def done(raw):
            """raw 是 None＝模型出錯；被插隊中斷的不會來這裡。"""
            text = self._clean(raw or "")
            if text:
                self._save(kind, key, wrap(text), model, prompts.version_of(messages[0]["content"]))
            else:
                self._fails[key] = self._fails.get(key, 0) + 1
        return messages, size, done

    # ---- 單詞本 ----
    def add(self, d):
        def text(name, size=TEXT_MAX):
            v = d.get(name, "")
            if not isinstance(v, str):
                raise BadWord(f"{name} 要是文字")
            return segment.normal(v)[:size]
        surface, book = text("word", 1000), d.get("book_id")
        if not surface or len(surface) > WORD_MAX:
            raise BadWord("要加入的字是空的，或太長了。")
        if book is not None and (isinstance(book, bool) or not isinstance(book, int)):
            raise BadWord("book_id 不對")
        found = self.dict.lookup(surface) if self.dict else {"text": surface, "entries": []}
        hit = found["entries"][0] if found["entries"] else None
        name = hit["word"] if hit else found["text"] or surface
        sentence, shown = text("sentence"), text("shown") or text("sentence")
        now = time.time()
        with self.db.tx():
            self._purge(now)
            self.db.run("INSERT INTO word(key,word,ipa,zh,added_at) VALUES(?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET"
                        " added_at=CASE WHEN removed_at IS NULL THEN added_at ELSE excluded.added_at END, removed_at=NULL",
                        (name.lower(), name, hit["ipa"] if hit else "", hit["zh"][0] if hit else "", now))
            w = self.db.one("SELECT id FROM word WHERE key=?", (name.lower(),))["id"]
            self.db.run("INSERT INTO click(word_id,at,book_id,title,chapter,cfi,surface,sentence,shown,level,zh_key,sense_key) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (w, now, book, text("title", 500), text("chapter", 500), text("cfi", 1000), surface, sentence, shown, text("level", 2),
                         zh_key(sentence), sense_key(surface, shown)))
            if self.review:
                self.review.met(w, now)
            n = self.db.one("SELECT count(*) n FROM click WHERE word_id=?", (w,))["n"]
        return {"id": w, "word": name, "clicks": n}

    def remove(self, *ids):
        now = time.time()
        with self.db.tx():
            for i in ids:
                self.db.run("UPDATE word SET removed_at=? WHERE id=? AND removed_at IS NULL", (now, i))

    def restore(self, *ids):
        """回傳還在的有幾個（移除太久的已經真的刪掉了）。"""
        with self.db.tx():
            for i in ids:
                self.db.run("UPDATE word SET removed_at=NULL WHERE id=?", (i,))
            return sum(self.db.one("SELECT 1 FROM word WHERE id=?", (i,)) is not None for i in ids)

    def removed(self):
        """回收桶：最近移除的在前。until＝什麼時候真的刪掉。"""
        self._purge(time.time())
        return [{**r, "until": r["removed_at"] + KEEP_S} for r in self.db.all(
            "SELECT id, word, zh, removed_at FROM word WHERE removed_at IS NOT NULL ORDER BY removed_at DESC, id DESC")]

    def purge(self, *ids):
        """清空回收桶。只刪得掉已經在回收桶裡的。"""
        with self.db.tx():
            for i in ids:
                self.db.run("DELETE FROM word WHERE id=? AND removed_at IS NOT NULL", (i,))

    def _easy(self, word):
        if word not in self._ranks:
            self._ranks[word] = self.dict.rank(word) if self.dict else None
        return self._ranks[word] is not None and self._ranks[word] <= EASY_RANK

    def _purge(self, now):
        self.db.run("DELETE FROM word WHERE removed_at<?", (now - KEEP_S,))

    def all(self):
        self._purge(time.time())
        rows = self.db.all("SELECT w.id, w.word, w.ipa, w.zh, w.added_at, count(c.id) AS clicks, max(c.at) AS last_at FROM word w JOIN click c ON c.word_id=w.id"
                           " WHERE w.removed_at IS NULL GROUP BY w.id ORDER BY w.added_at DESC, w.id DESC")
        books = {}
        # 照時間順序：出處寫第一次遇到它的那本
        for r in self.db.all("SELECT word_id, book_id, title FROM click GROUP BY word_id, book_id, title ORDER BY min(id)"):
            books.setdefault(r["word_id"], []).append({"id": r["book_id"], "title": r["title"]})
        sense = {r["word_id"]: json.loads(r["out"])["zh"] for r in self.db.all(
            "SELECT c.word_id, a.out FROM click c JOIN word w ON w.id=c.word_id AND w.zh='' JOIN answer a ON a.kind='sense' AND a.key=c.sense_key ORDER BY c.id DESC")}
        states = self.review.states() if self.review else {}
        return [{**r, **states.get(r["id"], {"state": "new", "due": None, "left": STEPS}), "easy": self._easy(r["word"]), "zh": r["zh"] or sense.get(r["id"], ""), "from_model": not r["zh"], "books": books.get(r["id"], [])} for r in rows]

    def detail(self, word_id):
        """每次點的句子，新的在前；同一句點好幾次只列一次。"""
        out = {}
        for r in self.db.all("SELECT c.*, z.out AS zh, s.out AS sense, b.on_shelf FROM click c LEFT JOIN answer z ON z.kind='zh' AND z.key=c.zh_key"
                             " LEFT JOIN answer s ON s.kind='sense' AND s.key=c.sense_key LEFT JOIN book b ON b.id=c.book_id WHERE c.word_id=? ORDER BY c.id DESC", (word_id,)):
            same = (r["book_id"], r["zh_key"], r["shown"])
            if same in out:
                out[same]["times"] += 1
                continue
            out[same] = {k: r[k] for k in ("at", "book_id", "title", "chapter", "cfi", "surface", "sentence", "shown", "level")} | {
                "times": 1, "on_shelf": bool(r["on_shelf"]), "zh": json.loads(r["zh"])["zh"] if r["zh"] else "", "sense": json.loads(r["sense"])["zh"] if r["sense"] else ""}
        return list(out.values())
