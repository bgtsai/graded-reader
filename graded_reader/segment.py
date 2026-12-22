"""把一個段落切成句子。位置用 JavaScript 的算法（UTF-16），頁面才能直接拿來切文字。"""
import hashlib
import re

# 後面接大寫也不算句尾
ABBR = set("mr mrs ms messrs mdme mme mlle dr prof rev hon st sr jr esq capt col gen lieut lt maj sgt cpl adm gov pres rt mt ft no nos vol vols ch pp p fig"
           " vs viz etc eg ie cf al jan feb mar apr jun jul aug sept sep oct nov dec mons".split())
# 這些後面接大寫時多半真的是句尾，只有接數字或小寫才不算
SOFT = {"no", "nos", "etc", "p", "pp", "ch", "vol", "vols", "al", "mar", "fig"}
CLOSE = "\"'”’)\\]»"
OPEN = "\"'“‘(\\[«—"
END = re.compile(rf"(?:\.(?:\s?\.){{2,}}|[.!?…]+)[{CLOSE}]*(?=\s+)")
SAID = re.compile(r"(?:(?:[A-Z][\w'’.-]*\s+){1,3}|I\s+)(?:\w+ly\s+)?(?:said|says|asked|cried|replied|answered|exclaimed|returned|continued|whispered|shouted|added|"
                  r"murmured|muttered|repeated|remarked|observed|called|screamed|sighed|laughed|inquired|enquired|demanded|began|went on)\b")


def split(text):
    """回傳 [(起, 迄)]，Python 的位置，前後空白不算在句子裡。"""
    out = []
    start = 0
    for m in END.finditer(text):
        if _is_end(text, start, m):
            _push(out, text, start, m.end())
            start = m.end()
    _push(out, text, start, len(text))
    return out


def _is_end(text, start, m):
    rest = text[m.end():].lstrip()
    head = rest.lstrip("\"'“‘([«—_")
    if not head or not (head[0].isupper() or head[0].isdigit()):
        return False  # “Is it?” said he.
    mark = m[0]
    if mark[0] == "." and not mark.startswith((". .", "..")):
        word = re.search(r"([^\W\d_]+(?:\.[^\W\d_])*)$", text[start:m.start()])
        if word:
            w = word[1].lower().replace(".", "")
            closed = mark.rstrip("\"'”’)]»") != mark
            if w in ABBR and not closed:
                if w not in SOFT or head[0].isdigit():
                    return False
            # 人名縮寫 J. K.；單獨的 I 是「我」，不是縮寫
            if len(word[1].split(".")[-1]) == 1 and word[1] != "I" and word[1].isupper():
                return False
    # “Stop!” Mr. Bennet cried. 是同一句
    if re.search(r"[!?…][”\"’']+$", mark) and SAID.match(rest):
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


def key_of(text):
    """段落的身分＝內文本身。換行與空白的差別不算，換檔名、改書名都不影響。"""
    return hashlib.sha256(normal(text).encode()).hexdigest()[:32]


def words(text):
    return len(re.findall(r"[A-Za-z]+(?:['’][A-Za-z]+)*", text))


MIN_WORDS = 3


def analyse(text):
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
    n = words(text)
    return {"key": key_of(text), "words": n, "rewrite": n >= MIN_WORDS, "sentences": [[u16(a), u16(b)] for a, b in split(text)]}


def sentences(text):
    return [normal(text[a:b]) for a, b in split(text)]
