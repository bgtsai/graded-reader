"""改寫多加的引號。一段話在原文裡只有頭尾有引號，切成一句一句給模型之後，它常把中間每一句都各自包起來。

看原句是從說話中間開始、還是停在說話中間：原句沒有的那一個引號，改寫也不留。只拿掉，不補、不換樣式。"""
import json
import re

BEFORE = set(" \t\n([{—–-")          # 直的引號：前面是這些或另一個開頭的引號、後面接著字，就是開頭的那個
APOSTROPHE = "’'"                      # 這兩個也是撇號


def marks(s, quotes):
    """[(位置, 樣式, 1 開頭／-1 收尾)]，撇號不算。"""
    out, skip, opened = [], {m.start() for m in quotes.cut.finditer(s)} if quotes.cut else set(), 0
    for i, c in enumerate(s):
        if c not in quotes.all or i in skip:
            continue
        before, after = s[i - 1:i], s[i + 1:i + 2]
        if c in quotes.pairs:
            style, way = quotes.pairs[c]
        else:
            style, way = quotes.straight[c], 1 if (not before or before in BEFORE or before in quotes.openers) and after and not after.isspace() and after not in ".,!?;:" else -1
        if c in APOSTROPHE and way < 0:
            if after.isalnum() or not before or before.isspace():
                continue                   # don’t、’Tis
            if before.isalnum() and not opened:
                continue                   # the boys’ room：前面沒有開頭的引號，當成撇號
        opened += way if style == 1 else 0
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


def tidy(source, out, quotes):
    """source＝原句，out＝它的改寫（漏句是 None）。"""
    if not out or not (out[0] in quotes.openers or out[-1] in quotes.closers):
        return out
    had = marks(source, quotes)
    _, inside, on = pairs(had)             # inside：原句從說話中間開始；on：停在說話中間
    starts, ends = any(i == 0 and w > 0 for i, _, w in had), any(i == len(source) - 1 and w < 0 for i, _, w in had)
    if not quotes.join.search(source):
        out = quotes.join.sub(" ", out)           # 一句拆成兩句，各包一次："A." "B."
    made = marks(out, quotes)
    done, _, _ = pairs(made)
    first, last = bool(made and made[0][0] == 0 and made[0][2] > 0), bool(made and made[-1][0] == len(out) - 1 and made[-1][2] < 0)
    whole = first and last and done.get(0) == len(out) - 1
    a = first and not starts and (bool(inside) or whole and not ends or not had and len(made) == 1)
    b = last and not ends and (bool(on) or whole and not starts or not had and len(made) == 1)
    cut = out[a:len(out) - b].strip()
    return cut or out


def tidy_other(source, out, quotes, theirs):
    """翻譯：同一個毛病，只是引號換成譯文的。quotes＝原文的，theirs＝譯文的。"""
    if not out or not (out[0] in theirs.openers or out[-1] in theirs.closers):
        return out
    had = marks(source, quotes)
    _, inside, on = pairs(had)
    starts, ends = any(i == 0 and w > 0 for i, _, w in had), any(i == len(source) - 1 and w < 0 for i, _, w in had)
    deep, close = 0, None                  # 第一個引號在哪裡收尾
    for i, c in enumerate(out):
        deep += (c in theirs.openers) - (c in theirs.closers)
        if c in theirs.closers and deep == 0:
            close = i
            break
    first, last = out[0] in theirs.openers, out[-1] in theirs.closers
    whole = first and close == len(out) - 1
    a = first and not starts and (bool(inside) or whole and not ends)
    b = last and not ends and (bool(on) or whole and not starts)
    cut = out[a:len(out) - b].strip()
    return cut or out


BRACED = re.compile(r"\{([^{}]*)\}")


def fix(level, source, out, book, native):
    from .packs import translated   # packs 會用到這支，不能在最上面 import
    if out and "{" in out and "{" not in source:   # 模型有時把名詞寫成 {校長}（法文翻中文時看過），原句沒有大括號就拿掉
        out = BRACED.sub(r"\1", out)
    return tidy_other(source, out, book.quotes, native.quotes) if translated(level) else tidy(source, out, book.quotes)


def repair(con):
    """已經存檔的全部整理一遍。原句在每一批的紀錄裡；找不到原句的不動。模型原本寫了什麼仍留在紀錄的 attempts。
    這是資料庫升級的一步，那時候只有英文書和繁體中文。"""
    from .packs import EN, ZH_HANT
    said = {}
    for (source,) in con.execute("SELECT source FROM batch"):
        for key, j, text in json.loads(source):
            said[(key, j)] = text
    for rowid, key, level, was in con.execute("SELECT rowid,key,level,out FROM rewrite").fetchall():
        old = json.loads(was)
        new = [fix(level, said.get((key, j), ""), t, EN, ZH_HANT) if (key, j) in said else t for j, t in enumerate(old)]
        if new != old:
            con.execute("UPDATE rewrite SET out=? WHERE rowid=?", (json.dumps(new, ensure_ascii=False, separators=(",", ":")), rowid))
