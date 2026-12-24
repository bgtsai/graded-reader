"""把一個段落切成句子。位置用 JavaScript 的算法（UTF-16），頁面才能直接拿來切文字。"""
import hashlib
import re


class Rules:
    """一種語言怎麼切句。清單來自語言包，正規表示式由這裡組，包裡的字一律當成普通的字。"""
    def __init__(self, d, quotes):
        one = lambda chars: "[" + "".join(map(re.escape, chars)) + "]"
        end, close = d["end"], d["close"]
        self.space, self.open, self.close = d.get("space", True), d["open"], d["close"]
        self.abbr = set(d.get("abbr", []))         # 後面接大寫也不算句尾
        self.soft = set(d.get("soft", []))         # 這些後面接大寫時多半真的是句尾，只有接數字或小寫才不算
        self.alone = set(d.get("alone", []))       # 單獨一個大寫字母，但不是人名縮寫
        self.glue = tuple(d.get("glue", []))      # 收尾的引號後面接這些，還是同一句：「行こう。」と言った。
        gap = r"\s?" if d.get("gap") else ""      # 法文的 « Oui ! » 引號裡面有空格
        self.gap = bool(gap)
        dots = r"\.(?:\s?\.){2,}|" if "." in end else ""
        self.end = re.compile(rf"(?:{dots}{one(end)}+)(?:{gap}{one(close)})*" + (r"(?=\s+)" if self.space else ""))
        said = d.get("said", {})
        self.said = self.shout = None
        if said.get("verbs") and quotes.closers and (said.get("names") or said.get("pronouns")):
            who = ([r"(?:[A-Z][\w'’.-]*\s+){1,3}"] if said.get("names") else []) + [re.escape(w) + r"\s+" for w in said.get("pronouns", [])]
            how = rf"(?:\w+{re.escape(said['adverb'])}\s+)?" if said.get("adverb") else ""
            self.said = re.compile(rf"(?:{'|'.join(who)}){how}(?:{'|'.join(map(re.escape, said['verbs']))})\b")
            self.shout = re.compile(one([c for c in end if c != "."] or end) + one(quotes.closers) + "+$")


class Quotes:
    """引號的樣式：成對的，與開頭收尾長一樣的（straight，照順序對到第幾對）。"""
    def __init__(self, d):
        self.pairs = {}
        for i, (a, b) in enumerate(d.get("pairs", [])):
            self.pairs[a], self.pairs[b] = (i, 1), (i, -1)
        self.straight = {c: i for i, c in enumerate(d.get("straight", []))}
        self.openers = {c for c, (_, way) in self.pairs.items() if way > 0} | set(self.straight)
        self.closers = sorted({c for c, (_, way) in self.pairs.items() if way < 0} | set(self.straight))
        self.all = set(self.pairs) | set(self.straight)
        first = lambda way: "".join(map(re.escape, sorted(c for c, (i, w) in self.pairs.items() if i == 0 and w == way) + [c for c, i in self.straight.items() if i == 0]))
        self.join = re.compile(rf"[{first(-1)}]\s+[{first(1)}]") if self.pairs or self.straight else None   # 一句拆成兩句，各包一次
        cut = "|".join(map(re.escape, d.get("elided", [])))   # ’tis 這種是省略，不是引號
        self.cut = re.compile(rf"’(?=(?:{cut}|\d)\b)|'(?=(?:{cut}|\d\ds?)\b)", re.I) if cut else None


def split(text, book):
    """回傳 [(起, 迄)]，Python 的位置，前後空白不算在句子裡。"""
    out, rules = [], book.cut
    start = 0
    for m in rules.end.finditer(text):
        if _is_end(text, start, m, rules) if rules.space else not (rules.glue and m[0][-1] in rules.close and text.startswith(rules.glue, m.end())):
            _push(out, text, start, m.end())
            start = m.end()
    _push(out, text, start, len(text))
    return out


def _is_end(text, start, m, rules):
    rest = text[m.end():].lstrip()
    head = rest.lstrip(rules.open + " \u00a0\u202f" if rules.gap else rules.open)
    if not head or not (head[0].isupper() or head[0].isdigit()):
        return False  # “Is it?” said he.
    mark = m[0]
    if mark[0] == "." and not mark.startswith((". .", "..")):
        word = re.search(r"([^\W\d_]+(?:\.[^\W\d_])*)$", text[start:m.start()])
        if word:
            w = word[1].lower().replace(".", "")
            closed = mark[-1] in rules.close
            if w in rules.abbr and not closed:
                if w not in rules.soft or head[0].isdigit():
                    return False
            # 人名縮寫 J. K.；單獨的 I 是「我」，不是縮寫
            if len(word[1].split(".")[-1]) == 1 and word[1] not in rules.alone and word[1].isupper():
                return False
    # “Stop!” Mr. Bennet cried. 是同一句
    if rules.said and rules.shout.search(mark) and rules.said.match(rest):
        return False
    return True


def _push(out, text, a, b):
    while a < b and text[a].isspace():
        a += 1
    while b > a and text[b - 1].isspace():
        b -= 1
    if a < b:
        if not re.search(r"[^\W\d]", text[a:b]) and out:
            out[-1] = (out[-1][0], b)  # 只有標點或註腳號碼：併進前一句
        else:
            out.append((a, b))


def normal(text):
    return " ".join(text.replace("\u00ad", "").split())


def salt(book):
    """兩種語言有一模一樣的字（英文、法文都有 Pain.），身分要分開。英文是最早的，照舊不加。"""
    return "" if book.code == "en" else f"{book.code}\n"


def key_of(text, book):
    """段落的身分＝內文本身。換行與空白的差別不算，換檔名、改書名都不影響。"""
    return hashlib.sha256((salt(book) + normal(text)).encode()).hexdigest()[:32]


WORD = {"ascii": re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*"), "any": re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*"), "char": re.compile(r"[^\W\d_]")}
PER_WORD = 2             # 沒有空格的語言：兩個字算一個字，一批多大、要幾秒的設定意思才不變


def words(text, book):
    n = len(WORD[book.letters].findall(text))
    return -(-n // PER_WORD) if book.letters == "char" else n


MIN_WORDS = 3


def analyse(text, book):
    """給頁面的結果。"""
    # 位置換算：代理對（表情符號、罕用字）在 JavaScript 算兩格
    shift, table = 0, []
    if not text.isascii():
        for c in text:
            table.append(shift)
            shift += ord(c) > 0xFFFF
        table.append(shift)

    def u16(i):
        return i + (table[i] if table else 0)
    n = words(text, book)
    return {"key": key_of(text, book), "words": n, "rewrite": n >= MIN_WORDS, "sentences": [[u16(a), u16(b)] for a, b in split(text, book)]}


def sentences(text, book):
    return [normal(text[a:b]) for a, b in split(text, book)]
