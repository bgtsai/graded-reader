"""目錄、章名前面的號碼（VI.、12.）：不送給模型，做好之後由程式放回去。
短短幾行各自帶著號碼時，模型常常把一行拆成兩句回答（V. 是一句、Charlotte 又是一句），後面每一行就都錯一格。
斷句不動（動了以前做好的就對不上）：「VI. Summer Days」是兩句，「V. Charlotte」是一句——V. 當成人名縮寫了。"""
import json
import re

ROMAN = r"(?=[IVXLCDM])M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})"
LABEL = re.compile(rf"\s*((?:{ROMAN}|\d{{1,3}})[.:)])(?:\s+|$)")
MOST_CHARS, MOST_SENTENCES = 80, 3  # 比這長的是內文，不是章名


def label(sents):
    """這一段是「號碼＋名稱」就回傳號碼（含後面的標點），不是就是空的。sents＝這一段的每一句。"""
    m = LABEL.match(sents[0]) if sents and len(sents) <= MOST_SENTENCES else None
    if not m:
        return ""
    rest = " ".join([sents[0][m.end():], *sents[1:]]).strip()
    return m[1] if re.search(r"[^\W\d_]", rest) and len(rest) <= MOST_CHARS and rest[-1] not in ".。”」" else ""


def alone(sents, mark):
    """號碼自己就是一句：那一句不用問模型。"""
    return sents[0].strip() == mark


def put(mark, text):
    """號碼放回名稱前面。後面一定空一格：中文的句子之間沒有空格，會黏在一起。"""
    return f"{mark} {text}" if text and not text.startswith(mark) else text


def _read(text):
    """讀不懂的當成沒有：升級時一列壞掉的紀錄不能讓整個資料庫打不開。"""
    try:
        got = json.loads(text)
    except ValueError:
        return []
    return got if isinstance(got, list) else []


def repair(con):
    """資料庫升級的一步：以前連號碼一起送的，拿掉等著重做。原句在每一批的紀錄裡；找不到原句的、號碼本來就對的不動。"""
    said = {}
    for (source,) in con.execute("SELECT source FROM batch"):
        for unit in _read(source):
            if isinstance(unit, list) and len(unit) == 3:
                said.setdefault(unit[0], {})[unit[1]] = unit[2]
    for rowid, key, out in con.execute("SELECT rowid,key,out FROM rewrite").fetchall():
        sents, out = said.get(key), _read(out)
        if not sents or not out or set(sents) != set(range(len(out))):
            continue
        mark = label([sents[j] for j in range(len(out))])
        if mark and not (out[0] or "").startswith(mark):
            con.execute("DELETE FROM rewrite WHERE rowid=?", (rowid,))
