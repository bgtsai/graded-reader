#!/usr/bin/env python3
"""建置詞典：python3 build/make_dict.py <ECDICT 資料夾> <cmudict 資料夾> [輸出檔]
需要 pip install opencc（只有建置時要，程式執行時不用）。

表：
  entry(key 小寫, word 原本大小寫＝key 時留空, ipa, zh, rank 自己的詞頻排名, family 整個字族最前的排名)
  form(form 小寫, lemma 小寫, kind)   變化形 → 原形
排名＝ECDICT 的 frq（當代語料）與 bnc 取較前的；0＝沒有排名。"""
import collections
import csv
import pathlib
import re
import sqlite3
import sys

import opencc

FORMAT = 3  # 改表結構時加 1，程式會檢查

# ECDICT 沒有收這些變化形
EXTRA_FORMS = {"be": "am is are was were been being", "have": "has had having hath hast", "do": "does did done doing doth dost",
               "will": "wilt", "shall": "shalt", "speak": "spake", "get": "gotten", "strike": "stricken", "light": "lighted", "far": "farthest"}
EXTRA_KIND = {"am": "x", "is": "3", "are": "x", "was": "p", "were": "p", "been": "d", "being": "i", "has": "3", "had": "pd",
              "having": "i", "hath": "3", "hast": "x", "doth": "3", "dost": "x", "does": "3", "did": "p", "done": "d", "doing": "i", "wilt": "x", "shalt": "x",
              "spake": "p", "gotten": "d", "stricken": "d", "lighted": "pd", "farthest": "t"}
# 不用 ECDICT 附的 lemma.en.txt：檔頭寫限研究與教育用途，跟 MIT 不同；少掉的變化形由 dictionary.py 照規則猜

ARPA = {"AA": "ɑː", "AE": "æ", "AH": "ʌ", "AO": "ɔː", "AW": "au", "AY": "ai", "B": "b", "CH": "tʃ", "D": "d", "DH": "ð", "EH": "e",
        "ER": "əːr", "EY": "ei", "F": "f", "G": "ɡ", "HH": "h", "IH": "i", "IY": "iː", "JH": "dʒ", "K": "k", "L": "l", "M": "m", "N": "n",
        "NG": "ŋ", "OW": "əu", "OY": "ɔi", "P": "p", "R": "r", "S": "s", "SH": "ʃ", "T": "t", "TH": "θ", "UH": "u", "UW": "uː", "V": "v",
        "W": "w", "Y": "j", "Z": "z", "ZH": "ʒ"}
WEAK = {"AH": "ə", "ER": "ər", "IY": "i"}
ONSETS = set("P R,P L,B R,B L,T R,D R,K R,K L,G R,G L,F R,F L,TH R,SH R,S P,S T,S K,S M,S N,S L,S W,T W,D W,K W,HH Y,K Y,B Y,P Y,F Y,M Y,V Y,"
             "S P R,S P L,S T R,S K R,S K W,S K Y".split(","))
BAD_IPA = re.compile(r"[^a-zæɑɒɔəɜɡɪŋʃʊʌʒðθːˈˌ.,;()\- éãõ~]")


def arpa_to_ipa(phones):
    """重音記號要放在音節開頭：母音前面的子音裡，能合成一個起音的都算進這個音節。"""
    out, pending = [], []
    for p in phones:
        name, stress = (p[:-1], p[-1]) if p[-1].isdigit() else (p, None)
        if stress is None:
            pending.append(name)
            continue
        cut = 0
        if out:  # 第一個音節把前面的子音全部帶走
            cut = len(pending)
            for i in range(len(pending)):
                tail = pending[i:]
                if (len(tail) == 1 and tail[0] != "NG") or " ".join(tail) in ONSETS:
                    cut = i
                    break
        out += [ARPA[c] for c in pending[:cut]]
        if stress in "12":
            out.append("ˈ" if stress == "1" else "ˌ")
        out += [ARPA[c] for c in pending[cut:]]
        out.append(WEAK.get(name, ARPA[name]) if stress == "0" else ARPA[name])
        pending = []
    out += [ARPA[c] for c in pending]
    text = "".join(out)
    if sum(p[-1].isdigit() for p in phones) == 1:
        text = text.replace("ˈ", "")  # 單音節不標重音，跟 ECDICT 一致
    return text


BEAT = re.compile(r"[aeɔo]i|[aəo]u|[iueɛ]ə|[aeiouæɑɒɔəɜɪʌɛʊ]ː?|(?<=[^aeiouæɑɒɔəɜɪʌɛʊːˈˌ])[lnm]$")  # 一個音節


def two_ways(s, beats):
    """逗號（句點）後面沒空白，可能是次重音，也可能是分開兩種唸法（live：liv.laiv）。beats＝cmudict 說這個字有幾個音節：
    合起來太多、拆開剛好，而且每一段都標了重音或都沒標，才是兩種唸法。"""
    if re.search(r"^[,.]|[,.]\s*[,.]|;", s):  # 開頭的、連著兩個的，裡面有一個真的是次重音
        return False
    parts = [x.strip() for x in re.split(r"[,.]", s) if x.strip()]
    count = [len(BEAT.findall(x)) for x in parts]
    return len(parts) > 1 and bool(beats) and sum(count) > max(beats) and set(count) <= set(beats) and len({"ˈ" in x for x in parts}) == 1


def fix_ipa(s, beats=()):
    """ECDICT 的音標混用西里爾字母 ә、撇號當重音、逗號當次重音。清不乾淨的丟掉，改用 cmudict。"""
    s = s.strip().replace("ә", "ə").replace("^", "g").replace("ɒ:", "ɔ:").replace(":", "ː").replace("g", "ɡ")
    s = re.sub(r"['`’ʹ′]", "ˈ", s)
    s = re.sub(r"[,.]\s+(?=[^\s,.])", ", ", s)  # 後面有空白的一定是分開兩種唸法
    s = re.sub(r"[,.]\s*(?=\S)", ", ", s) if two_ways(s, beats) else re.sub(r"[,.](?=\S)", "ˌ", s)
    if BAD_IPA.search(s) or re.search(r"j(?![aeiouæɑɒɔəɜɪʌˈˌ])", s):  # j 後面沒有母音＝原始資料缺字
        return ""
    return s


SIMPLIFIED_TOO = set("听坏么虫愿扑丰")  # 繁體雖然也有，但現在的文章幾乎不會用


def simplified():
    """(簡體, 繁體, 是不是只有簡體才用)。Big5 常用字區裡有的字（后、里、干、台）繁體也在用。"""
    conv = opencc.OpenCC("s2tw")
    out = []
    for c in map(chr, range(0x4E00, 0xA000)):
        t, code = conv.convert(c), c.encode("big5", "ignore")
        if t != c:
            out.append((c, t, not code or code >= b"\xc9\x40" or c in SIMPLIFIED_TOO))
    return out


def rank_of(row):
    ranks = [int(row[k]) for k in ("frq", "bnc") if row[k] not in ("", "0")]
    return min(ranks) if ranks else 0


def main(argv):
    if len(argv) not in (2, 3):
        sys.exit(__doc__)
    ecdict, cmu = pathlib.Path(argv[0]), pathlib.Path(argv[1])
    out = pathlib.Path(argv[2]) if len(argv) == 3 else pathlib.Path(__file__).parent / "out" / "dict.db"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)

    sounds, beats = {}, {}
    for line in (cmu / "cmudict.dict").read_text(encoding="utf-8").splitlines():
        word, *phones = line.split("#")[0].split()
        beats.setdefault(word.split("(")[0], set()).add(sum(p[-1].isdigit() for p in phones))
        if "(" not in word:
            sounds[word] = arpa_to_ipa(phones)

    entries, forms, own = [], {}, {}
    exchange = {}
    filled = dropped = 0
    with open(ecdict / "ecdict.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            word = r["word"].strip()
            lines = [x.strip() for x in r["translation"].replace("\\r", "").split("\\n")]
            lines = [x for x in lines if x]
            if not word or not lines:
                dropped += 1
                continue
            # 網路釋義雜訊多，排最後
            lines.sort(key=lambda x: x.startswith("[网络]"))
            key = word.lower()
            ipa = fix_ipa(r["phonetic"], beats.get(key, ()))
            if not ipa and key in sounds:
                ipa, filled = sounds[key], filled + 1
            rank = rank_of(r)
            if rank and (key not in own or rank < own[key]):
                own[key] = rank
            entries.append([key, "" if word == key else word, ipa, "\n".join(lines), rank])
            if r["exchange"]:
                exchange.setdefault(key, dict(p.split(":", 1) for p in r["exchange"].split("/") if ":" in p))

    keys = {e[0] for e in entries}
    for word, ex in exchange.items():
        lemma = ex.get("0", "").strip().lower()
        if lemma and lemma != word and lemma in keys:
            forms[(word, lemma)] = ex.get("1", "").replace("dp", "pd") or "x"
    for word, ex in exchange.items():
        if "0" in ex:
            continue  # 這一條的變化形可能是它原形的（ground 底下寫的是 grinding）
        for kind in "pdi3rts":
            form = ex.get(kind, "").strip().lower()
            if form and form != word and (form, word) not in forms:
                forms[(form, word)] = kind
    for lemma, text in EXTRA_FORMS.items():
        for form in text.split():
            forms[(form, lemma)] = EXTRA_KIND[form]
    lemmas = collections.defaultdict(list)
    for form, lemma in forms:
        lemmas[form].append(lemma)

    def family(key):
        ranks = [own[k] for k in [key, *lemmas.get(key, [])] if k in own]
        return min(ranks) if ranks else 0

    # 逐條轉太慢，併成一大塊轉；分隔字元 OpenCC 不會動
    conv = opencc.OpenCC("s2twp")
    zh = conv.convert("\x1e".join(e[3] for e in entries)).split("\x1e")
    assert len(zh) == len(entries)

    con = sqlite3.connect(out)
    con.executescript("""
      CREATE TABLE entry(key TEXT NOT NULL, word TEXT NOT NULL, ipa TEXT NOT NULL, zh TEXT NOT NULL, rank INTEGER NOT NULL, family INTEGER NOT NULL,
        PRIMARY KEY(key, word)) WITHOUT ROWID;
      CREATE TABLE form(form TEXT NOT NULL, lemma TEXT NOT NULL, kind TEXT NOT NULL, PRIMARY KEY(form, lemma)) WITHOUT ROWID;
      CREATE TABLE s2t(s TEXT PRIMARY KEY, t TEXT NOT NULL, sure INTEGER NOT NULL) WITHOUT ROWID;""")
    con.executemany("INSERT INTO s2t VALUES(?,?,?)", simplified())
    con.executemany("INSERT OR IGNORE INTO entry VALUES(?,?,?,?,?,?)",
                    ((e[0], e[1], e[2], z, e[4], family(e[0])) for e, z in zip(entries, zh)))
    con.executemany("INSERT INTO form VALUES(?,?,?)", ((f, l, k) for (f, l), k in forms.items()))
    con.execute(f"PRAGMA user_version={FORMAT}")
    con.commit()
    con.execute("VACUUM")
    n = con.execute("SELECT count(*) FROM entry").fetchone()[0]
    con.close()
    print(f"詞條 {n}（沒有中文而略過 {dropped}）、變化形 {len(forms)}、cmudict 補音標 {filled}、{out.stat().st_size / 1e6:.1f} MB → {out}")


if __name__ == "__main__":
    main(sys.argv[1:])
