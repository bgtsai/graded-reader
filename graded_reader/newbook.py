"""另存成 EPUB：把做好的改寫、中文放回原本的書。只換段落裡面的字，其他（圖片、目錄、樣式、沒做好的段落）一個位元組都不動。
原本的書一律只讀，另外寫一個新的檔。

模型只收到純文字，不知道哪裡是斜體，所以由這裡對回去：整段、整句的照樣套用；一句裡的幾個字，只有在新的句子裡找得到
同樣的字、而且數得出是第幾個時才套用。對不到就不加，不猜。"""
import html
import re
import zipfile

from . import paras, segment
from .epub import BadEpub, Epub
from .packs import aim, translated
from .text import tr

BOTH = "BOTH"  # 原文後面接中文
TIGHT = ("han", "kana", "thai")  # 句子之間不放空格的文字
STYLED = set("i em b strong cite small big u s q dfn var code kbd tt abbr font sub sup".split())
MEDIA = set("img image svg math object video audio".split())
MOST = 0.8  # 同一個標籤包住這麼多，就當成整段的底
NO_DROP = "<style>.gr-zh::first-letter{float:none!important;margin:0!important;padding:0!important;font-size:1em!important;line-height:inherit!important}</style>"
BAD_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
EDGE = "\"'“”‘’«».,;:!?…—–-()[] \n\t\u00a0"


def _text(s):
    return html.escape(BAD_CHARS.sub("", s), quote=False)


def _plain(tag):
    """開頭標籤去掉 id：同一個 id 不能出現兩次。"""
    return re.sub(r"""\s(?:xml:)?(?:id|name)\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", "", tag)


class Piece:
    """一段原文裡，除了字以外的東西各在第幾個字。"""
    def __init__(self, e, cut):
        self.cut, self.n, self.drawn = cut, 0, False  # drawn＝裡面有帶字的算式或圖
        self.runs, self.pins, self.ids = [], [], []  # [起, 迄, 標籤, 名稱]、(位置, 整個元素)、(位置, id)
        self._walk(e)

    def _walk(self, e):
        for k in e.kids:
            if isinstance(k, str):
                self.n += len(k)
            elif k.name == "br":
                self.n += 1
            elif k.name in ("script", "style", *paras.READING):
                continue
            elif paras._is_note(k):
                self.pins.append((self.n, self.cut(k.at, k.stop)))
                self.n += len(paras.text_of(k, True))
            elif k.name in MEDIA:
                self.pins.append((self.n, self.cut(k.at, k.stop)))
                self.drawn = self.drawn or bool(paras.text_of(k).strip())
            else:
                at = k.attrs.get("id") or (k.name == "a" and k.attrs.get("name"))
                if at:
                    self.ids.append((self.n, at))
                tag = _plain(self.cut(k.at, k.inner))
                run = [self.n, 0, tag, re.match(r"<([^\s/>]+)", tag)[1]]
                if k.name in STYLED or k.href or k.name not in ("ruby", "rb") and (k.attrs.get("class") or k.attrs.get("style")):
                    self.runs.append(run)
                self._walk(k)
                run[1] = self.n


def _found(text, part, loose):
    """part 在 text 裡的每一個位置，不分大小寫，要是完整的字。loose：中文裡夾的外文，旁邊沒有空格。"""
    if not part:
        return []
    word = re.escape(part).replace(r"\ ", r"\s+")
    edge = "[A-Za-z0-9]" if loose else r"\w"
    return [m.span() for m in re.finditer(rf"(?<!{edge}){word}(?!{edge})", text, re.I)]


def _marks(piece, text, a, b, new, first, chinese, spaced=True):
    """原文第 a～b 個字的這一句，標籤要套在新句子的哪裡。閱讀頁的 web/reader/marks.js 是同一套，改一邊就改另一邊。"""
    out = []
    src = text[a:b]
    for ra, rb, tag, name in piece.runs:
        x, y = max(a, ra), min(b, rb)
        part = text[x:y]
        if not part.strip():
            continue
        if part.strip(EDGE) == src.strip(EDGE):
            out.append((0, len(new), tag, name))
            continue
        if first and rb < len(text) and text[rb].isalpha() and part.strip(EDGE).isalpha() and not text[a:x].strip(EDGE):  # 首字放大只包住一個字母
            m = None if chinese else re.search(r"[^\W\d_]", new)
            if m:
                out.append((0 if part[0] in EDGE else m.start(), m.start() + len(part.strip(EDGE)), tag, name))
            continue
        part = " ".join(part.strip(EDGE).split())
        old, now = _found(src, part, not spaced), _found(new, part, chinese or not spaced)
        nth = next((i for i, (s, e) in enumerate(old) if s <= x - a + len(text[x:y]) and e > x - a), None)
        if nth is not None and len(old) == len(now):
            out.append((*now[nth], tag, name))
    return out


def _dress(new, marks):
    """把標籤套上去。交叉的（不能一層包一層）略過後面那個。"""
    order = sorted(range(len(marks)), key=lambda i: (marks[i][0], -marks[i][1], i))
    out, stack, at = [], [], 0

    def close(upto):
        nonlocal at
        while stack and stack[-1][0] <= upto:
            end, name = stack.pop()
            out.append(_text(new[at:end]) + f"</{name}>")
            at = end
    for i in order:
        a, b, tag, name = marks[i]
        close(a)
        if stack and b > stack[-1][0]:
            continue
        out.append(_text(new[at:a]) + tag)
        at = a
        stack.append((b, name))
    close(len(new))
    return "".join(out) + _text(new[at:])


def render(e, text, out, cut, kind, pair, extra=True):
    """一段的新內容；句子對不上回傳 None，那一段就留著原文。extra＝註腳、圖片、錨點也放進來。"""
    spans = segment.split(text, pair.book)
    if len(out) != len(spans) or not any(out):
        return None
    other, pair = kind == BOTH or translated(kind), pair.to(kind)       # other＝放的是譯文；pair 換成翻成的那種語言
    spaced = pair.book.letters != "char"
    tight = pair.native.script in TIGHT if other else not spaced
    piece = Piece(e, cut)
    if piece.drawn:  # 算式裡的字模型也抄了一份，換掉會重複，留著原文
        return None
    # 整段的底：同一種標籤加起來包住大部分的字
    size, base = len("".join(text.split())), []
    for tag, name in dict.fromkeys((r[2], r[3]) for r in piece.runs):
        if sum(len("".join(text[r[0]:r[1]].split())) for r in piece.runs if r[2] == tag) >= size * MOST:
            base.append((tag, name))
    piece.runs = [r for r in piece.runs if (r[2], r[3]) not in base]

    def home(pos):  # 註腳、圖片跟著哪一句
        n = next((i for i, (_, b) in enumerate(spans) if pos <= b), len(spans) - 1)
        return n - 1 if n and pos <= spans[n][0] else n
    lead, tail, spots = "", [""] * len(spans), [""] * len(spans)
    if extra:
        for pos, raw in piece.pins:
            if pos <= spans[0][0]:
                lead += raw
            else:
                tail[home(pos)] += raw
        for pos, name in piece.ids:
            spots[next((i for i, (_, b) in enumerate(spans) if pos < b), len(spans) - 1)] += f'<span id="{html.escape(name)}"></span>'
    parts, last = [lead], None
    for n, (a, b) in enumerate(spans):
        new = out[n] if out[n] else segment.normal(text[a:b])
        if n and not (tight and (out[n] and last or not spaced)):  # 中文、日文句子之間沒有空格
            parts.append(" ")
        last = out[n]
        parts.append(spots[n] + _dress(new, _marks(piece, text, a, b, new, n == 0, other and tight and bool(out[n]), spaced)) + tail[n])
    body = "".join(t for t, _ in base) + "".join(parts) + "".join(f"</{n}>" for _, n in reversed(base))
    return f'<span lang="{pair.native.code}" xml:lang="{pair.native.code}">{body}</span>' if other else body


def page(raw, kind, get, pair):
    """一個內文檔。get(段落的身分) → 每句一格，沒有就 None。回傳新的內容；沒有東西要換就原本那份。"""
    raw = _utf8(raw)
    try:
        root, kept = paras._xml(raw), raw
    except (paras.xml.parsers.expat.ExpatError, ValueError, LookupError):
        try:
            kept = raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw  # 編碼是壞的，動了會更糟
        root = paras.tree(raw)
    cut = (lambda a, b: kept[a:b].decode("utf-8")) if isinstance(kept, bytes) else (lambda a, b: kept[a:b])
    swaps = []
    for e, text in paras.elements(root):
        out = get(segment.key_of(text, pair.book))
        new = out and render(e, text, out, cut, kind, pair, extra=kind != BOTH)
        if not new:
            continue
        if kind != BOTH:
            swaps.append((e.inner, e.end, new))
        elif cut(e.at, e.at + 2).lower() == "<p":
            tag = _plain(cut(e.at, e.inner))
            had = re.search(r"""\sclass\s*=\s*["']""", tag)
            tag = tag[:had.end()] + "gr-zh " + tag[had.end():] if had else tag[:-1] + ' class="gr-zh">'
            swaps.append((e.stop, e.stop, f"\n{tag}{new}</p>"))
        else:  # 清單、表格的一格不能多出一項，接在同一格裡
            swaps.append((e.end, e.end, f"<br/>{new}"))
    if not swaps:
        return raw
    if kind == BOTH:
        m = re.search(r"</(?:\w+:)?head\s*>" if isinstance(kept, str) else rb"</(?:\w+:)?head\s*>", kept, re.I)
        if m:
            swaps.append((m.start(), m.start(), NO_DROP))
    for a, b, new in sorted(swaps, key=lambda s: -s[0]):
        kept = kept[:a] + (new.encode("utf-8") if isinstance(kept, bytes) else new) + kept[b:]
    if isinstance(kept, str):
        return kept.encode("utf-8")
    try:
        paras._xml(kept)  # 閱讀器遇到寫壞的 XML 會整章打不開，寧可這一章留著原文
    except (paras.xml.parsers.expat.ExpatError, ValueError, LookupError) as err:
        print(f"另存成 EPUB：有一章換完讀不過，留著原文：{err}", flush=True)
        return raw
    return kept


def _utf8(raw):
    """別的編碼的檔換成 UTF-8，中文才寫得進去。"""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        name = "utf-16"
    else:
        m = re.match(rb"""\s*<\?xml[^>]*?encoding\s*=\s*["']([\w.-]+)["']""", raw)
        name = m[1].decode() if m else "utf-8"
    if name.lower() in ("utf-8", "utf8", "us-ascii", "ascii"):
        return raw
    try:
        text = raw.decode(name)
    except (LookupError, UnicodeDecodeError):
        return raw
    text = re.sub(r"""(<\?xml[^>]*?encoding\s*=\s*["'])[\w.-]+""", r"\g<1>utf-8", text, count=1)
    return re.sub(r"(?i)(charset\s*=\s*[\"']?)" + re.escape(name), r"\g<1>utf-8", text).encode("utf-8")


def label(kind, pair):
    if kind != BOTH and not translated(kind):
        return kind
    if pair.id == "en/zh-Hant" and kind == BOTH:
        return tr("英中對照")
    if kind == BOTH:
        return f"{pair.book.own}＋{pair.native.own}"
    return " ".join(x for x in (pair.to(kind).native.short, aim(kind)[1]) if x)


def write(src, dst, kind, get, pair):
    """get([段落的身分…]) → {身分: 每句一格}"""
    with Epub(src) as book, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as out:
        pages = {book._names[n.lower()] for n in book.spine() if n.lower() in book._names}
        opf = book._names[book.opf_path.lower()]
        for item in book.zip.infolist():
            if item.is_dir():
                continue
            raw = book._read(item.filename)
            if item.filename in pages:
                keys = [segment.key_of(t, pair.book) for t in _safe(raw)]
                have = get(keys)
                raw = page(raw, kind, have.get, pair) if have else raw
            elif item.filename == opf:
                raw = _rename(_utf8(raw), tr("（{0}）", label(kind, pair)), pair.to(kind).native.code if translated(kind) else "")
            how = zipfile.ZIP_STORED if item.compress_type == zipfile.ZIP_STORED else zipfile.ZIP_DEFLATED  # mimetype 不能壓縮
            info = zipfile.ZipInfo(item.filename, item.date_time)
            info.external_attr = item.external_attr
            out.writestr(info, raw, how)


def _safe(raw):
    try:
        return paras.paragraphs(raw)
    except (BadEpub, RecursionError):
        return []


def _rename(raw, tail, lang):
    text = raw.decode("utf-8", "surrogateescape")
    text = re.sub(r"(<(?:\w+:)?title\b[^>]*>)([^<]*?)(\s*</)", lambda m: m[1] + m[2] + tail + m[3], text, count=1)
    if lang:
        text = re.sub(r"(<(?:\w+:)?language\b[^>]*>)[^<]*(</)", rf"\g<1>{lang}\g<2>", text, count=1)
    return text.encode("utf-8", "surrogateescape")
