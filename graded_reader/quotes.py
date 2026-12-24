"""改寫多加的引號。一段話在原文裡只有頭尾有引號，切成一句一句給模型之後，它常把中間每一句都各自包起來。

看原句是從說話中間開始、還是停在說話中間：原句沒有的那一個引號，改寫也不留。只拿掉，不補、不換樣式。"""
import json
import re

PAIRS = {"“": ("d", 1), "”": ("d", -1), "‘": ("s", 1), "’": ("s", -1)}
BEFORE = set(" \t\n([{—–-“‘\"'")          # 直的引號：前面是這些、後面接著字，就是開頭的那個
CUT = re.compile(r"’(?=(?:tis|twas|em|cause|til|bout|n|\d)\b)|'(?=(?:tis|twas|em|cause|til|bout|n|\d\ds?)\b)", re.I)  # ’tis 這種是省略，不是引號
JOIN = re.compile(r"[”\"]\s+[“\"]")


def marks(s):
    """[(位置, 樣式, 1 開頭／-1 收尾)]，撇號不算。"""
    out, skip, opened = [], {m.start() for m in CUT.finditer(s)}, 0
    for i, c in enumerate(s):
        if c not in "“”‘’\"'" or i in skip:
            continue
        before, after = s[i - 1:i], s[i + 1:i + 2]
        if c in PAIRS:
            style, way = PAIRS[c]
        else:
            style, way = "d" if c == '"' else "s", 1 if (not before or before in BEFORE) and after and not after.isspace() and after not in ".,!?;:" else -1
        if style == "s" and way < 0:
            if after.isalnum() or not before or before.isspace():
                continue                   # don’t、’Tis
            if before.isalnum() and not opened:
                continue                   # the boys’ room：前面沒有開頭的引號，當成撇號
        opened += way if style == "s" else 0
        out.append((i, style, way))
    return out


def pairs(found):
    """(配好的 {開頭: 收尾}, 只有收尾的, 只有開頭的)"""
    done, alone, waiting = {}, [], []
    for i, style, way in found:
        if way > 0:
            waiting.append((i, style))
            continue
        k = next((k for k in range(len(waiting) - 1, -1, -1) if waiting[k][1] == style), None)
        if k is None:
            alone.append(i)
        else:
            done[waiting[k][0]] = i
            del waiting[k:]
    return done, alone, [i for i, _ in waiting]


def tidy(source, out):
    """source＝原句，out＝它的改寫（漏句是 None）。"""
    if not out or not (out[0] in "“‘\"'" or out[-1] in "”’\"'"):
        return out
    had = marks(source)
    _, inside, on = pairs(had)             # inside：原句從說話中間開始；on：停在說話中間
    starts, ends = any(i == 0 and w > 0 for i, _, w in had), any(i == len(source) - 1 and w < 0 for i, _, w in had)
    if not JOIN.search(source):
        out = JOIN.sub(" ", out)           # 一句拆成兩句，各包一次："A." "B."
    made = marks(out)
    done, _, _ = pairs(made)
    first, last = bool(made and made[0][0] == 0 and made[0][2] > 0), bool(made and made[-1][0] == len(out) - 1 and made[-1][2] < 0)
    whole = first and last and done.get(0) == len(out) - 1
    a = first and not starts and (bool(inside) or whole and not ends or not had and len(made) == 1)
    b = last and not ends and (bool(on) or whole and not starts or not had and len(made) == 1)
    cut = out[a:len(out) - b].strip()
    return cut or out


ZH_OPEN, ZH_CLOSE = "「『“", "」』”"


def tidy_zh(source, out):
    """中文翻譯：同一個毛病，只是引號是「」。"""
    if not out or not (out[0] in ZH_OPEN or out[-1] in ZH_CLOSE):
        return out
    had = marks(source)
    _, inside, on = pairs(had)
    starts, ends = any(i == 0 and w > 0 for i, _, w in had), any(i == len(source) - 1 and w < 0 for i, _, w in had)
    deep, close = 0, None                  # 第一個引號在哪裡收尾
    for i, c in enumerate(out):
        deep += (c in ZH_OPEN) - (c in ZH_CLOSE)
        if c in ZH_CLOSE and deep == 0:
            close = i
            break
    first, last = out[0] in ZH_OPEN, out[-1] in ZH_CLOSE
    whole = first and close == len(out) - 1
    a = first and not starts and (bool(inside) or whole and not ends)
    b = last and not ends and (bool(on) or whole and not starts)
    cut = out[a:len(out) - b].strip()
    return cut or out


def fix(level, source, out):
    return tidy_zh(source, out) if level == "ZH" else tidy(source, out)


def repair(con):
    """已經存檔的全部整理一遍。原句在每一批的紀錄裡；找不到原句的不動。模型原本寫了什麼仍留在紀錄的 attempts。"""
    said = {}
    for (source,) in con.execute("SELECT source FROM batch"):
        for key, j, text in json.loads(source):
            said[(key, j)] = text
    for rowid, key, level, was in con.execute("SELECT rowid,key,level,out FROM rewrite").fetchall():
        old = json.loads(was)
        new = [fix(level, said.get((key, j), ""), t) if (key, j) in said else t for j, t in enumerate(old)]
        if new != old:
            con.execute("UPDATE rewrite SET out=? WHERE rowid=?", (json.dumps(new, ensure_ascii=False, separators=(",", ":")), rowid))
