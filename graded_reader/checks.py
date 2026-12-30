"""改寫結果的檢查。只記錄，不自動重送（漏句除外，那個在 rewrite.py 處理）。"""
import re

from .packs import translated


WORD = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")
HAN = re.compile(r"[\u3400-\u9fff]")
LIST_MAX = 20


def names(sentences, titles=()):
    """句子中間大寫的字＝人名地名。"""
    out = set()
    for s in sentences:
        for m in WORD.finditer(s):
            before = s[:m.start()].rstrip()
            if not m[0][0].isupper() or m[0] in titles or re.match("I(?:['’]|$)", m[0]):
                continue
            titled = re.search(r"([A-Za-z]+)\.?$", before)  # Mr. Bennet 的句點不是句尾
            if titled and titled[1] in titles or before and before[-1] not in ".!?…:“\"‘'(—-":
                out.add(re.sub(r"['’]s$", "", m[0]))
    return out


def inspect(level, source, output, dictionary, pair):
    """source／output：同樣長度的句子清單，output 缺的是 None。"""
    text = " ".join(o for o in output if o)
    before = " ".join(source)
    people = names(source, pair.book.titles)
    if translated(level):  # 數字多半寫成國字，不檢查
        return {
            "sentences": len(source),
            "missing": [i for i, o in enumerate(output, 1) if not o],
            "not_chinese": [i for i, o in enumerate(output, 1) if o and not HAN.search(o)],
            "length_ratio": round(len(HAN.findall(text)) / max(1, len(WORD.findall(before))), 2),
            "lost_names": sorted(n for n in people if n not in text)[:LIST_MAX],
        }
    tokens = WORD.findall(text)
    pieces = [p for p in re.split(r"(?<=[.!?…])[\"'”’)]*\s+", text) if WORD.search(p)]
    r = {
        "sentences": len(source),
        "missing": [i for i, o in enumerate(output, 1) if not o],
        "unchanged": sum(bool(o) and o.strip() == s.strip() for s, o in zip(source, output)),
        "quotes_ok": _quotes(text) == _quotes(before),
        "avg_words": round(len(tokens) / max(1, len(pieces)), 1),
        "longest": max((len(WORD.findall(p)) for p in pieces), default=0),
        "length_ratio": round(len(tokens) / max(1, len(WORD.findall(before))), 2),
        "lost_names": sorted(n for n in people if n not in text)[:LIST_MAX],
        "lost_numbers": sorted(n for n in set(re.findall(r"\d+", before)) if n not in text)[:LIST_MAX],
    }
    limit = pair.book.ranks.get(level)
    rank = pair.book.freq or (dictionary.rank if dictionary and pair.book.dictionary else None)
    if limit and rank and pair.book.letters != "char":
        parts = {p for n in people for p in re.split("[-'’]", n)}
        hard, counted, seen = {}, 0, {}
        for w in tokens:
            if w in people or w in parts or re.sub(r"['’]s$", "", w) in people:
                continue
            counted += 1
            k = w.lower()
            if k not in seen:
                seen[k] = rank(k)
            if seen[k] is None or seen[k] > limit:
                hard[k] = hard.get(k, 0) + 1
        r["over_level"] = round(sum(hard.values()) / max(1, counted), 3)
        r["over_words"] = sorted(hard, key=lambda k: -hard[k])[:LIST_MAX]
    return r


def _quotes(s):
    """多開或少關幾個引號。跟原文比，不要求一定成對：一批可能從對話中間切開。模型會把彎引號換成直的，直的只能看單雙數。"""
    return (s.count("“") + s.count("”") + s.count('"')) % 2
