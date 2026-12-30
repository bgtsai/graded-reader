"""練單字：把看得懂的文字裡的幾個詞，換成要學的語言、某一級的字。
代碼 `~en@B2`＝母語寫的書直接換；`ZH~en@B2`＝換在母語的翻譯上，所以翻譯要先有。
模型只挑「哪個詞可以換成哪個字」，這裡核對過才收；一句存成 `遼闊=vast|草原=prairie`，沒有是空字串。
換多少、先換哪幾個由頁面決定（web/reader/mix.js），所以拉比例、翻譯重做、改譯名都不用再問模型。"""
import re
import threading

from . import levels
from .packs import mixed

BASE_MAX = 12                # 一個詞最多幾個字（沒有空格的語言）
BASE_WORDS = 3               # 有空格的語言一次最多換幾個詞
HINTS = 6                    # 每句最多給幾個建議
USED = 30
PAIR = re.compile(r"\s*(.+?)\s*=\s*(.+?)\s*")
WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
HAN = re.compile(r"[\u3400-\u9fff]{2,4}")
NOTE = re.compile(r"[(（\[【<].*?[)）\]】>]")

# 查過的做法與容易出錯的地方（code-switching、diglot weave）：名詞最好換；慣用語拆開換會變成另一個意思；
# 換進去的字要能從前後文猜出來；模型容易把整句翻掉，所以只准它列出要換的詞，句子由程式組。
SYSTEM = """You prepare reading practice. The reader reads {BASE} easily and is learning {WORDS}. In each numbered {BASE} sentence, find words that can be replaced by a {WORDS} word of level {LEVEL} with exactly the same meaning there, so that the sentence still reads naturally with the {WORDS} word standing in its place.
Rules:
- Choose nouns first, then adjectives, verbs and adverbs, where the rest of the sentence helps the reader guess the meaning.
- Never choose names of people or places, numbers, grammatical words, or any part of an idiom, proverb or set expression.
- Never choose a word when the {WORDS} word is only roughly similar, or would need a different sentence around it.
- The {WORDS} word must be about level {LEVEL}: not easier, not harder. Write one single word in its dictionary form.
- Suggestions after a sentence are {WORDS} words of the right level. Use one only if it means exactly the same as a word in that sentence; ignore the others.
- Choose up to one word in every five. It is fine to choose none.
- Do not translate or rewrite the sentences."""
LOCKED = """
Output format: for every sentence, one line that starts with the same number in brackets, then the choices as {BASE} word = {WORDS} word, separated by semicolons. Copy the {BASE} word exactly as it is written in the sentence. If there is nothing to choose, write - after the number. Output every number, in order, and nothing else."""


def system(kind, pair):
    base, lang, level = mixed(kind)
    say = {"{BASE}": pair.native.name, "{WORDS}": pair.books[lang].name, "{LEVEL}": level}
    return re.sub(r"\{(?:BASE|WORDS|LEVEL)\}", lambda m: say[m[0]], SYSTEM + LOCKED)


def messages(system_text, sentences, hints, used):
    lines = [f"[{i}] {s}" + (f"  (suggestions: {', '.join(h)})" if h else "") for i, (s, h) in enumerate(zip(sentences, hints), 1)]
    body = "Find words to replace in these sentences:\n" + "\n".join(lines)
    if used:
        body = "Already used in this book, use the same word again for the same meaning: " + "; ".join(f"{a} = {b}" for a, b in used) + "\n\n" + body
    return [{"role": "system", "content": system_text}, {"role": "user", "content": body}]


def parse(text):
    """存起來的一句 → [(原本的詞, 換成的字)]。"""
    return [tuple(x.split("=", 1)) for x in (text or "").split("|") if "=" in x]


class Mix:
    def __init__(self, dictionary, store):
        self.dict, self.store = dictionary, store
        self._lock, self._used, self._sets, self._back = threading.Lock(), {}, {}, {}

    # ---- 哪些字是這一級的 ----
    def words_of(self, book, level):
        """有現成分級表的（英文）：這一級的字。"""
        if book.dictionary != "en":
            return None
        if level not in self._sets:
            self._sets[level] = {w.lower() for w in levels.read("en").get(level, ()) if WORD.fullmatch(w)}
        return self._sets[level]

    def fits(self, word, book, level):
        """這個字在不在那一級。沒有分級表的語言看常用排名：比前一級難、不比這一級難。"""
        table = self.words_of(book, level)
        if table is not None:
            return word.lower() in table
        rank, at = book.freq and book.freq(word), book.levels.index(level)
        top = book.ranks.get(level)
        return bool(rank and top) and (book.ranks.get(book.levels[at - 1], 0) if at else 0) < rank <= top

    def base_form(self, form, book, level):
        """原文裡的字（變化形）→ 這一級的字。"""
        w = form.lower()
        if self.fits(w, book, level):
            return w
        if book.dictionary == "en":
            return next((a for a, _ in self.dict._lemmas(w) if self.fits(a, book, level)), None)
        return None

    def _reverse(self, level):
        """中文詞 → 這一級意思一樣的英文字（從詞典的解釋倒過來查）。"""
        if level not in self._back:
            out = {}
            for w in sorted(self.words_of_en(level)):
                for e in self.dict._entries(w)[:1]:
                    hans = [h.rstrip("的地") for line in e["zh"][:3] for h in re.split(r"[,，;；、\s.]+", NOTE.sub("", line))]
                    for at, han in enumerate(hans):
                        if HAN.fullmatch(han):
                            out.setdefault(han, []).append((at, w))      # 排在前面的意思比較像
            self._back[level] = {han: [w for _, w in sorted(got)] for han, got in out.items()}
        return self._back[level]

    def words_of_en(self, level):
        return {w for w in self._sets.get(level) or {x.lower() for x in levels.read("en").get(level, ()) if WORD.fullmatch(x)}}

    # ---- 一批 ----
    def hints(self, kind, pair, originals, sentences):
        """每一句建議哪些字：翻譯的書看原文那一句用了哪些；母語的書從詞典倒過來查。沒有的讓模型自己想。"""
        base, lang, level = mixed(kind)
        book, out = pair.books[lang], []
        for source, sent in zip(originals, sentences):
            found = []
            if base and lang == pair.book.code:
                pieces = book.freq.words(source) if book.letters == "char" and book.freq else WORD.findall(source)
                found = [self.base_form(w, book, level) for w in pieces if not (w[:1].isupper() and not source.startswith(w))]
            elif book.dictionary == "en" and pair.native.code == "zh-Hant" and self.dict:
                back = self._reverse(level)
                found = [w for a, b in self.pieces(sent, pair) for w in back.get(sent[a:b], ())[:2]]
            out.append([w for w in dict.fromkeys(found) if w][:HINTS])
        return out

    @staticmethod
    def pieces(sent, pair):
        """句子裡每個詞的位置。"""
        mine = pair.books.get(pair.native.code)
        if mine is None or mine.letters != "char":
            return [m.span() for m in WORD.finditer(sent)]
        if mine.freq is None:
            return [(i, i + 1) for i in range(len(sent))]
        out, at = [], 0
        for w in mine.freq.words(sent):
            at = sent.index(w, at) if w in sent[at:] else at
            out.append((at, at + len(w)))
            at += len(w)
        return out

    def check(self, answer, source, sent, kind, pair, hints, said, used):
        """模型寫的一行 → 可以存的。不在句子裡、切到一半、是人名、不是這一級的都不收。"""
        _, lang, level = mixed(kind)
        book, pieces = pair.books[lang], self.pieces(sent, pair)
        begins, ends = {a for a, _ in pieces}, {b for _, b in pieces}
        char = pair.books.get(pair.native.code) is not None and pair.books[pair.native.code].letters == "char"
        out, taken = [], set()
        for part in re.split(r"[;；|\n]", answer):
            m = PAIR.fullmatch(part)
            if not m:
                continue
            base, word = m[1].strip("「」\"“”"), m[2].strip("「」\"“”.").lower()
            if not (2 <= len(base) <= BASE_MAX if char else 1 <= len(base.split()) <= BASE_WORDS) or re.search(r"[\d=|\ue000-\uf8ff]|[^\w\s'’-]", base) or base in taken:
                continue
            at = next((x.start() for x in re.finditer(re.escape(base), sent) if x.start() in begins and x.end() in ends), -1)
            if at < 0 or any(base in n or n in base for n in said):
                continue
            same = used.get(base)     # 同一個詞整本用同一個字；原文那一句明明用了別的字就照原文
            if same and word not in hints:
                word = same
            if base.lower() == word or not WORD.fullmatch(word) or not self.fits(word, book, level):
                continue
            taken.add(base)
            out.append(f"{base}={word}")
        return "|".join(out)

    # ---- 同一本用過的 ----
    def used(self, book_id, kind, keys):
        """這本書用過的：{詞: 字}。keys()＝這本書的段落，第一次才問。"""
        k = book_id, kind
        with self._lock:
            if k not in self._used:
                table = self._used[k] = {}
                if book_id is not None:
                    for r in self.store.get(keys(), kind, own=0).values():
                        for one in r["out"]:
                            for a, b in parse(one):
                                table.setdefault(a, b)
            return self._used[k]

    @staticmethod
    def seen(table, sentences):
        """這一批用得到的。"""
        text = "\n".join(sentences)
        return [(a, b) for a, b in table.items() if a in text][:USED]
