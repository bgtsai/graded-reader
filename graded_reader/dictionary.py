"""查字：書裡點到的字 → 詞典條目。詞典檔由 build/make_dict.py 產生，唯讀。"""
import re
import sqlite3
import threading
import unicodedata

from .calibre import ro_uri
from .text import mark, tr

FORMAT = 3

KIND = {"p": mark("過去式"), "d": mark("過去分詞"), "i": mark("現在分詞"), "3": mark("第三人稱單數"), "r": mark("比較級"), "t": mark("最高級"), "s": mark("複數")}
SHORT = {"can't": "can", "cannot": "can", "won't": "will", "shan't": "shall", "ain't": "be", "'tis": "it", "'twas": "it", "'twill": "it",
         "'em": "them", "o'er": "over", "e'er": "ever", "ne'er": "never", "ma'am": "madam", "let's": "let", "'cause": "because", "o'clock": "o'clock"}
PARTS_MAX = 4
SIMPLIFIED_TEXT = 3       # 有這麼多個簡體專用字，就當成整句都是簡體
NAME = re.compile("男子名|女子名|人名|姓氏|地名")


def clean(text):
    """統一引號、去掉軟連字號與底線（Gutenberg 用底線表示斜體）、去掉前後標點。"""
    t = unicodedata.normalize("NFKC", text).replace("\u00ad", "").replace("_", "")
    t = re.sub("[\u2018\u2019\u201b\u02bc`\u00b4]", "'", t)
    t = re.sub("[\u2010\u2011\u2012\u2013]", "-", t)
    t = " ".join(t.split())
    return re.sub(r"^[^\w']+|[^\w']+$", "", t)


def _bases(w):
    """詞典沒收的變化形：照規則猜原形，猜到的要在詞典裡才算。"""
    out = []

    def add(stem, *tails):
        if len(stem) >= 2:
            out.extend(stem + t for t in tails)
            if len(stem) >= 3 and stem[-1] == stem[-2]:
                out.append(stem[:-1])
    if w.endswith("in'"):
        out.append(w[:-1] + "g")
    if w.endswith("'d"):
        out.append(w[:-2] + "ed")
    for end, tails in (("ies", ("y",)), ("ied", ("y",)), ("ier", ("y",)), ("iest", ("y",)), ("ily", ("y",)), ("es", ("", "e")), ("s", ("",)),
                       ("ed", ("", "e")), ("ing", ("", "e")), ("eth", ("", "e")), ("est", ("", "e")), ("er", ("", "e")), ("ly", ("", "le"))):
        if w.endswith(end):
            add(w[:-len(end)], *tails)
    return out


class Dictionary:
    def __init__(self, path):
        self._con = sqlite3.connect(ro_uri(path) + "&immutable=1", uri=True, check_same_thread=False)
        self._lock = threading.Lock()
        v = self._con.execute("PRAGMA user_version").fetchone()[0]
        if v != FORMAT:
            self._con.close()
            raise ValueError(tr("詞典檔版本不對（{0}，要 {1}）", v, FORMAT))

        table = self._con.execute("SELECT s, t, sure FROM s2t").fetchall()
        self._sure, self._all = {ord(s): t for s, t, sure in table if sure}, {ord(s): t for s, t, _ in table}

    def traditional(self, text):
        """模型偶爾混進簡體字：只換「繁體不會用到」的字；后、里、干這種兩邊都有的，整句看起來都是簡體時才換。"""
        return text.translate(self._all if sum(ord(c) in self._sure for c in text) >= SIMPLIFIED_TEXT else self._sure)

    def close(self):
        self._con.close()

    def _q(self, sql, *args):
        with self._lock:
            return self._con.execute(sql, args).fetchall()

    def _entries(self, key, shown=""):
        rows = self._q("SELECT key, word, ipa, zh, rank, family FROM entry WHERE key=?", key.lower())
        out = [{"word": r[1] or r[0], "ipa": r[2], "zh": r[3].split("\n"), "rank": r[4], "family": r[5]} for r in rows]
        # 同一個字有大小寫兩條時（polish／Polish）：跟書裡寫法一樣的在前，再來是小寫
        out.sort(key=lambda e: (e["word"] != shown, not e["word"].islower()))
        return out

    def _lemmas(self, form):
        return self._q("SELECT lemma, kind FROM form WHERE form=?", form.lower())

    def _direct(self, w, shown):
        """這個拼法本身＋它的原形。常用的排前面：left 先給 leave，ground 先給 ground。"""
        found = [dict(e, form="") for e in self._entries(w, shown)]
        for lemma, kind in self._lemmas(w):
            for e in self._entries(lemma)[:1]:
                label = tr("、").join(tr(KIND[k]) for k in kind if k in KIND)
                found.append(dict(e, form=label or tr("變化形"), zh=_pos_first(e["zh"], kind)))
        if any(e["form"] for e in found):
            # 只寫著「X 的過去式」的條目沒有自己的意思，排到最後
            found.sort(key=lambda e: (_only_form(e), e["rank"] or 10**9))
        return found

    def lookup(self, text):
        shown = clean(text)
        w = shown.lower()
        result = {"text": shown, "entries": [], "parts": [], "proper": False}
        if not w:
            return result
        tries = _tries(w)
        for t in tries:
            result["entries"] = self._direct(t, shown)
            if result["entries"]:
                break
        if not result["entries"]:
            for b in dict.fromkeys(b for t in tries for b in _bases(t)):
                hit = self._direct(b, "")
                if hit:
                    result["entries"] = [dict(e, form=e["form"] or tr("變化形")) for e in hit]
                    break
        if not result["entries"] and re.search(r"[- ]", w):
            pieces = [p for p in re.split(r"[- ]+", w) if p][:PARTS_MAX]
            result["parts"] = [{"text": p, "entries": self.lookup(p)["entries"]} for p in pieces]
        # 人名地名（條目是大寫的、或寫明是人名）：畫面不自動加入單詞本
        result["proper"] = shown[:1].isupper() and all(
            e["word"][:1].isupper() or NAME.search(e["zh"][0]) for e in result["entries"])
        return result

    def direct(self, word):
        """這個字與它的原形的解釋（小寫）。"""
        return [e for t in _tries(word)[:1] for e in self._direct(t, word)]

    def rank(self, word):
        """分級用的排名（整個字族最前的那個）。None＝詞典沒有排名。"""
        w = clean(word).lower()
        for t in _tries(w):
            ranks = [r[0] for r in self._q("SELECT family FROM entry WHERE key=? AND family>0", t)]
            for lemma, _ in self._lemmas(t):
                ranks += [r[0] for r in self._q("SELECT family FROM entry WHERE key=? AND family>0", lemma)]
            if ranks:
                return min(ranks)
        parts = [p for p in w.split("-") if p]
        if len(parts) > 1:  # 複合字看最難的那一半
            ranks = [self.rank(p) for p in parts]
            return max(ranks) if all(ranks) else None
        return None

    def common(self, word):
        """這個字自己的排名，不管同一個字族的：finding 沒有 find 常用。沒有排名是 None。"""
        ranks = [r[0] for r in self._q("SELECT rank FROM entry WHERE key=? AND rank>0", clean(word).lower())]
        return min(ranks) if ranks else None


def _tries(w):
    """同一個字的幾種寫法，前面的優先。"""
    out = [w]
    if w in SHORT:
        out.append(SHORT[w])
    m = re.fullmatch(r"(.+?)n't", w) or re.fullmatch(r"(.+?)'(?:s|re|ve|ll|m|d)", w)
    if m:
        out.append(m[1])
    out.append(w.strip("'"))
    if "-" in w:
        out += [w.replace("-", ""), w.replace("-", " ")]
    return [t for t in dict.fromkeys(out) if t]


def _pos_first(lines, kind):
    """bore 是 bear 的過去式：給動詞的意思，不是「熊」。"""
    want = "v" if set(kind) <= set("pdi3") else "a" if set(kind) <= set("rt") else None
    return sorted(lines, key=lambda z: not z.startswith(want)) if want else lines


def _only_form(e):
    return not e["form"] and all(re.search(r"的(過去|現在|複數|第三人稱|比較級|最高級)", z) for z in e["zh"])
