"""別的語言的詞頻：語言包的 common.txt，一行一個詞，最常用的在最前面。用來估原文多難、看一個字在不在某一級。
英文不走這裡，用詞典的排名（同一個字的變化形算在一起）。沒有空格的語言（日文、中文）照這份表自己斷詞，不用另外的套件。"""
import functools
import math
import re
import unicodedata

FILE = "common.txt"
FILE_MAX = 4 * 1024 * 1024
MOST = 100_000
LEAST = 5_000            # 比這少的估不出難度
WORD_MAX = 40
LONGEST = 8              # 斷詞時一個詞最多幾個字
STRANGE = 16             # 表裡沒有的一個字，代價比最少見的詞再高一點（自然對數）
HARD = 60_000            # 沒有排名的詞當成這麼少見
WORDS = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
RUN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3005\u3040-\u309f\u30a0-\u30ff]+")
KATAKANA = re.compile(r"[\u30a1-\u30fa\u30fc]{2,}")


def read(raw):
    """common.txt 的 bytes → 詞的清單。寫壞的丟 ValueError（字串是哪裡不對，給 packs.py 換成看得懂的話）。"""
    out = list(dict.fromkeys(w for w in (unicodedata.normalize("NFC", line).strip().lower() for line in raw.decode("utf-8-sig").splitlines()) if w))
    if not LEAST <= len(out) <= MOST:
        raise ValueError("count")
    if any(len(w) > WORD_MAX for w in out):
        raise ValueError("long")
    return out


class Ranks:
    def __init__(self, words, book):
        self.at = {w: i for i, w in enumerate(words, 1)}
        self.char = book.letters == "char"
        self.elide = {e.lower() for e in book.elide}
        # 詞頻大致跟排名成反比，所以代價用排名的對數。加 10：最前面幾個不會便宜到把長的詞拆散
        self.cost = {w: math.log(i + 10) + 2 for w, i in self.at.items() if len(w) <= LONGEST} if self.char else {}
        self.cut = functools.lru_cache(20_000)(self._cut)

    def __call__(self, word):
        """常用排名，表裡沒有是 None。"""
        w = word.lower().replace("’", "'")
        got = self.at.get(w)
        if got or self.char:
            return got
        head, _, rest = w.partition("'")
        if rest and head in self.elide:
            return self.at.get(rest)
        return None

    def words(self, text):
        """一段文字裡的詞，照順序。"""
        text = unicodedata.normalize("NFC", text)
        return [w for m in RUN.finditer(text) for w in self.cut(m[0])] if self.char else WORDS.findall(text)

    def _cut(self, run):
        """一串沒有空格的字 → 詞：總代價最小的切法。連續的片假名、表裡沒有的，整串當一個詞（多半是外來語、人名）。"""
        whole = {m.start(): m.end() for m in KATAKANA.finditer(run)}
        n = len(run)
        best, back = [0.0] + [math.inf] * n, [0] * (n + 1)
        for i in range(n):
            if best[i] == math.inf:
                continue
            for j in range(i + 1, min(n, i + LONGEST) + 1):
                c = self.cost.get(run[i:j])
                if c is None and j == i + 1:
                    c = STRANGE
                if c is not None and best[i] + c < best[j]:
                    best[j], back[j] = best[i] + c, i
            if (j := whole.get(i)) and best[i] + STRANGE < best[j]:
                best[j], back[j] = best[i] + STRANGE, i
        out = []
        while n:
            out.append(run[back[n]:n])
            n = back[n]
        return tuple(reversed(out))
