"""讀 EPUB 的書名、語言、封面，並判斷能不能改寫。只讀，不修改。"""
import html
import posixpath
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

from .text import tr


SAMPLE_CHARS = 60_000       # 判斷語言只抽這麼多字
SAMPLE_PIECES = 6           # 從頭到尾平均抽這麼多塊：只看開頭的話，前面放一篇別種語言的導讀就會認錯
PICTURE_WORDS_PER_PAGE = 40  # 平均每個內文檔少於這麼多字、又幾乎檔檔有圖，當成圖片書
FONT_OBFUSCATION = ("http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC")


class BadEpub(Exception):
    pass


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _find(root, name):
    return [e for e in root.iter() if _local(e.tag) == name]


def _strip(markup):
    markup = re.sub(r"(?is)<(head|script|style)\b.*?</\1\s*>", " ", markup)
    return html.unescape(re.sub(r"(?s)<[^>]*>", " ", markup))


def _spread(text):
    if len(text) <= SAMPLE_CHARS:
        return text
    size, step = SAMPLE_CHARS // SAMPLE_PIECES, len(text) / SAMPLE_PIECES
    return " ".join(text[int(i * step):int(i * step) + size] for i in range(SAMPLE_PIECES))


class Epub:
    def __init__(self, path):
        try:
            self.zip = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise BadEpub(tr("檔案壞了，或不是 EPUB。")) from e
        try:
            self._names = {n.lower(): n for n in self.zip.namelist()}
            box = ET.fromstring(self._read("META-INF/container.xml"))
            self.opf_path = _find(box, "rootfile")[0].get("full-path")
            self.opf = ET.fromstring(self._read(self.opf_path))
        except (BadEpub, KeyError, IndexError, TypeError, ET.ParseError) as e:
            self.zip.close()
            raise BadEpub(tr("檔案壞了，或不是 EPUB。")) from e
        self.base = posixpath.dirname(self.opf_path)
        self.manifest = {e.get("id"): e for e in _find(self.opf, "item")}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.zip.close()

    def _read(self, name):
        real = self._names.get(name.lower())  # 有些書的大小寫跟目錄寫的不一樣
        if real is None:
            raise BadEpub(tr("書裡少了 {0}", name))
        try:
            return self.zip.read(real)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, zipfile.zlib.error) as e:
            raise BadEpub(tr("書裡的 {0} 讀不出來", name)) from e

    def _href(self, item):
        return posixpath.normpath(posixpath.join(self.base, urllib.parse.unquote(item.get("href", "").split("#")[0])))

    def _meta(self, name):
        for e in _find(self.opf, name):
            text = " ".join("".join(e.itertext()).split())
            if text:
                return text
        return ""

    @property
    def title(self):
        return self._meta("title")

    @property
    def author(self):
        names = [" ".join("".join(e.itertext()).split()) for e in _find(self.opf, "creator")]
        return "、".join(n for n in names if n)

    def spine(self):
        out = []
        for ref in _find(self.opf, "itemref"):
            item = self.manifest.get(ref.get("idref"))
            if item is not None:
                out.append(self._href(item))
        return out

    def has_drm(self):
        if "meta-inf/encryption.xml" not in self._names:
            return False
        try:
            root = ET.fromstring(self._read("META-INF/encryption.xml"))
        except (BadEpub, ET.ParseError):
            return False
        # 只混淆字型的不算加密，一般商業書很常見
        return any(e.get("Algorithm") not in FONT_OBFUSCATION for d in _find(root, "EncryptedData")
                   for e in d if _local(e.tag) == "EncryptionMethod")

    def info(self, guess):
        """guess(內文, 標的語言)＝內文看起來是哪種語言，跟標的一樣、看不出來是空字串（packs.py 的 guess）。"""
        lang = self._meta("language").lower().replace("_", "-")
        if self.has_drm():
            return {"kind": "drm", "lang": lang, "guess": "", "words": 0}
        words = docs = with_image = 0
        texts = []
        for name in self.spine():
            try:
                raw = self._read(name).decode("utf-8", "replace")
            except BadEpub:
                continue
            text = _strip(raw)
            docs += 1
            with_image += bool(re.search(r"(?i)<(img|image|svg)\b", raw))
            words += len(re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)*", text))
            texts.append(text)
        if not docs:
            raise BadEpub(tr("書裡沒有內文。"))
        picture = words / docs < PICTURE_WORDS_PER_PAGE and with_image / docs > 0.5
        text = _spread(" ".join(" ".join(texts).split()))
        return {"kind": "picture" if picture else "text", "lang": lang, "guess": guess(text, lang), "words": words}

    def cover(self):
        """回傳封面圖的 bytes，沒有就 None。"""
        ids = [e.get("content") for e in _find(self.opf, "meta") if (e.get("name") or "").lower() == "cover"]
        picks = [i for i in self.manifest.values() if "cover-image" in (i.get("properties") or "").split()]
        picks += [self.manifest[i] for i in ids if i in self.manifest]
        picks += [i for i in self.manifest.values() if (i.get("media-type") or "").startswith("image/")
                  and "cover" in ((i.get("id") or "") + (i.get("href") or "")).lower()]
        for item in picks:
            if (item.get("media-type") or "").startswith("image/"):
                try:
                    return self._read(self._href(item))
                except BadEpub:
                    pass
        # 都沒標：第一個內文檔裡的第一張圖
        for name in self.spine()[:1]:
            try:
                m = re.search(r"""(?i)<(?:img|image)\b[^>]*?(?:src|href)\s*=\s*["']([^"']+)""", self._read(name).decode("utf-8", "replace"))
                if m:
                    return self._read(posixpath.normpath(posixpath.join(posixpath.dirname(name), urllib.parse.unquote(html.unescape(m[1])))))
            except BadEpub:
                pass
        return None


SCRIPT = {"latin": "A-Za-z\u00aa\u00ba\u00c0-\u024f\u1e00-\u1eff", "han": "\u3400-\u9fff", "kana": "\u3040-\u30ff", "hangul": "\uac00-\ud7a3\u1100-\u11ff", "cyrillic": "\u0400-\u052f", "greek": "\u0370-\u03ff\u1f00-\u1fff",
          "thai": "\u0e00-\u0e7f", "arabic": "\u0600-\u06ff", "hebrew": "\u0590-\u05ff", "devanagari": "\u0900-\u097f", "ascii": "\x00-\x7f"}
SHARE = {"kana": 0.2}     # 日文裡漢字也多，假名有兩成就算
LEAST_LETTERS = 200        # 內文比這少就不判斷
ONLY = {"kana": "ja", "hangul": "ko", "thai": "th", "greek": "el", "hebrew": "he", "han": "zh"}   # 看文字就知道是哪種語言的


def written(text):
    """只看文字認得出來的語言，沒有那種語言的包也認得（中文書標成英文）。認不出來是空字串。"""
    letters = "".join(c for c in text if c.isalpha())
    if len(letters) < LEAST_LETTERS:
        return ""
    part = lambda look: len(re.findall(f"[{SCRIPT[look]}]", letters)) / len(letters)
    return next((lang for look, lang in ONLY.items() if part(look) >= SHARE.get(look, 0.9)), "")


def looks_like(text, book, sure=1):
    """是這種文字，而且常用字佔的比例夠高（英文的這一關擋掉法文、德文）。sure＝要高過語言包寫的幾倍。"""
    letters = "".join(c for c in text if c.isalpha())
    if len(letters) < LEAST_LETTERS:
        return False
    if len(re.findall(f"[{SCRIPT[book.look]}]", letters)) / len(letters) < SHARE.get(book.look, 0.9):
        return False
    if not book.common:
        return True
    words = re.findall(r"[a-z']+" if book.look == "ascii" else r"[^\W\d_]+", text.lower())
    return sum(w in book.common for w in words) / max(1, len(words)) > book.share * sure
