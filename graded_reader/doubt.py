"""做好的一句可不可疑：漏了數字、關鍵名詞、短得不正常、對錯行、混進別的文字。程式只負責抓，rewrite.py 把那一句連同原因再送一次，還是一樣就保留。
原因與重送前後都記在 batch 的 attempts 裡，export.py 統計。寧可少抓：抓錯一句就多等一次。"""
import re
import unicodedata

from . import segment
from .epub import SCRIPT
from .packs import translated

LEAST_WORDS = 8          # 比這短的句子不看長度、不看名詞
SHORT = 0.35             # 做好的字數不到原文的這麼多＝漏了一大段（沒有空格的語言兩個字算一個，見 segment.words）
NOUNS = 2                # 至少這麼多個名詞找不到
NOUN_SHARE = 0.6         # 而且占這一句名詞的這麼多
COMMON_RANK = 400        # 太常用的字（thing、way）本來就常常不翻出來
SPELLED = 12             # 這以內的數字寫成字很正常
WORD = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")
LATIN = re.compile(r"[A-Za-z\u00c0-\u024f]{2,}")
HAN = re.compile(r"[\u3400-\u9fff]")
MARKS = "\u30fb\u30fc"   # 「・」「ー」在假名那一段，中文的譯名也會用
LOOSE = set("的人物事者之一不子性地得有大小東西其些種等在用上下中所使成為或於")   # 詞典解釋裡太常見的字，對到了不算數
DIGITS = "〇一二三四五六七八九"
OTHER = {k: re.compile(f"[{v}]") for k, v in SCRIPT.items() if k != "ascii"}
MIX = {"kana": ("kana", "han"), "hangul": ("hangul", "han")}


def _spelled(n):
    """數字的漢字寫法：1775 → 一七七五、一千七百七十五。"""
    out = ["".join(DIGITS[int(c)] for c in n), "".join(DIGITS[int(c)] for c in n).replace("〇", "零")]
    v = int(n)
    if 0 < v < 10_000:
        s, gap = "", False
        for unit, name in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
            d, v = divmod(v, unit)
            if d:
                s += ("零" if gap and s else "") + DIGITS[d] + name
                gap = False
            else:
                gap = bool(s)
        out += [s, s.removeprefix("一"), s.replace("一十", "十") if s.startswith("一十") else s, s.replace("二", "兩")]
    return out


THOUSAND = re.compile(r"(?<=\d)[ ,.](?=\d{3}(?!\d))")   # 千位的分隔：英文 1,000、法文 1 000（不斷行空白）、德文 1.000


def numbers(source, out, han):
    """原文的數字，做好的裡面沒有。"""
    flat = lambda t: THOUSAND.sub("", unicodedata.normalize("NFKC", t))
    out, lost = flat(out).replace(",", ""), []
    for n in re.findall(r"\d+", re.sub(r"\d+s\b", "", flat(source))):
        if n in out or len(n) > 4 and n.rstrip("0") in out or int(n) <= SPELLED and not han:
            continue
        if han and any(s in out for s in _spelled(n)) or han and len(n) > 4:      # 一萬、兩百萬：寫法太多，不看
            continue
        lost.append(n)
    return lost


def strange(source, out, script, own=()):
    """混進別的文字：不是這種語言用的，原文裡也沒有。own＝翻譯時書自己的文字：原文裡一定有，留在譯文裡就是沒翻。"""
    fine = MIX.get(script, (script,))
    out = "".join(c for c in out if c not in MARKS)
    for name, look in OTHER.items():
        if name not in fine and name != "latin" and (m := look.findall(out)) and (name in own or not look.search(source)):
            return ["".join(m)[:12]]
    if script in ("han", "kana", "hangul", "thai"):
        have = source.lower()
        return [w for w in LATIN.findall(out) if w.lower() not in have][:3]
    return []


def nouns(source, dictionary):
    """[(字, 中文意思用到的字)]：原文裡具體的名詞。句子中間大寫的是名字，不算。"""
    out, seen = [], set()
    for i, w in enumerate(WORD.findall(source)):
        k = w.lower()
        if k in seen or len(k) < 3 or i and w[0].isupper() or "'" in k or "’" in k:
            continue
        seen.add(k)
        entries = dictionary.direct(k)
        lines = [line for e in entries for line in e["zh"]]
        mean = [line for line in lines if line.startswith("n. ")]
        if not mean or lines[0][:3] not in ("n. ",) and any(e["word"].lower() == k for e in entries[:1]):   # 第一個意思不是名詞的（plain、like）多半不是當名詞用
            continue
        rank = min((e["rank"] for e in entries if e["rank"]), default=0)
        if not rank or rank < COMMON_RANK:
            continue
        hans = {c for line in lines for c in HAN.findall(line)} - LOOSE     # 動詞、形容詞的意思對到也算：同一個字換了詞性
        if hans:
            out.append((k, hans))
    return out


def missing(source, out, dictionary):
    """英文翻中文：哪幾個名詞的意思都找不到。"""
    all_ = nouns(source, dictionary)
    have = set(out)
    lost = [w for w, hans in all_ if not hans & have]
    return lost if len(lost) >= NOUNS and len(lost) >= NOUN_SHARE * len(all_) else []


def length(text, script):
    """跟 segment.words 同一把尺：沒有空格的文字兩個字算一個。"""
    return len(segment.WORD["char"].findall(text)) / segment.PER_WORD if script in ("han", "kana", "thai") else len(segment.WORD["any"].findall(text))


class Doubt:
    def __init__(self, dictionary):
        self.dict = dictionary

    def look(self, level, source, out, pair, before=("", "")):
        """回傳 [(原因, [是什麼])]，空的＝不可疑。before＝這一批的上一句（原文, 做好的）。"""
        turn = translated(level)                                       # 翻譯，不是改寫
        script = pair.native.script if turn else {"ascii": "latin"}.get(pair.book.look, pair.book.look)
        han, words, found = script in ("han", "kana"), segment.words(source, pair.book), []
        if lost := numbers(source, out, han):
            found.append(("number", lost))
        if odd := strange(source, out, script, MIX.get(pair.book.look, (pair.book.look,)) if turn else ()):
            found.append(("script", odd))
        if words >= LEAST_WORDS:
            if length(out, script) < SHORT * words:
                found.append(("short", []))
            elif turn and script == "han" and pair.book.dictionary == "en" and self.dict and (lost := missing(source, out, self.dict)):
                found.append(("words", lost))
            if out == before[1] and source != before[0]:
                found.append(("same", []))
        return found


def ask(found):
    """重送時附在使用者訊息裡的一句（提示詞的版本才不會變）。不寫成 [1]：會被當成又一句原文。"""
    out = []
    for n, reasons in sorted(found.items()):
        for why, what in reasons:
            out.append({"number": f"Sentence {n} must keep the number {', '.join(what)}.", "script": f"Sentence {n} must not contain {', '.join(what)}; write every word in the language you were told to write.",
                        "short": f"Sentence {n} must keep everything in the sentence; do not shorten it.", "words": f"Sentence {n} must mention: {', '.join(what)}.",
                        "same": f"Sentence {n} is not the same as the sentence before it."}[why])
    return "\n\nCheck before you answer:\n" + "\n".join(out) if out else ""
