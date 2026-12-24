"""從 EPUB 切出段落，結果要跟頁面的 paras.js 一樣：段落的身分是內文的雜湊，差一個字就白做。
改這裡或 paras.js，兩邊要一起改；tests/test_prep.py 會拿同一批書比對。"""
import html
import html.parser
import re
import xml.parsers.expat

from .epub import BadEpub, Epub

PARA = set("p li dd dt blockquote div section article body td".split())
BLOCK = set("p li dd dt blockquote div section article h1 h2 h3 h4 h5 h6 table ul ol dl pre figure hr aside header footer nav".split())
NEVER = set("table pre code figure figcaption nav h1 h2 h3 h4 h5 h6 caption header footer math svg".split())
VOID = set("area base br col embed hr img input link meta source track wbr".split())
CLOSES_P = BLOCK | {"form", "address", "main", "fieldset"}
POEM_BREAKS = 2
READING = ("rt", "rp")   # 漢字上面的注音，不算進段落的文字
NOTE_MARK = re.compile(r"\s*[\[(]?(?:\d{1,4}|[*†‡§¶]{1,3}|[a-z])[\])]?\s*", re.I | re.A)
LETTER = re.compile(r"\s*[a-z]\s*", re.I | re.A)


class Node:
    """at～stop 是整個元素在原始檔裡的位置，inner～end 是標籤中間的內容（另存成 EPUB 時只換那一塊，其他原封不動）。"""
    __slots__ = ("name", "href", "up", "kids", "attrs", "at", "inner", "end", "stop")

    def __init__(self, name, up, attrs=()):
        self.name, self.up, self.attrs, self.kids = name, up, dict(attrs), []
        self.href = "href" in self.attrs
        self.at = self.inner = self.end = self.stop = 0

    def walk(self):
        """裡面的元素，照順序，不含自己。"""
        for k in self.kids:
            if isinstance(k, Node):
                yield k
                yield from k.walk()

    def inside(self, names):
        n = self
        while n:
            if n.name in names:
                return True
            n = n.up
        return False

    def content(self):
        return "".join(k if isinstance(k, str) else k.content() for k in self.kids)


TAG = re.compile(rb"""<(?:"[^"]*"|'[^']*'|[^>"'])*>""")


def _xml(raw):
    root = Node("", None)
    now = [root]
    p = xml.parsers.expat.ParserCreate()
    p.buffer_text = True
    p.UseForeignDTD(True)  # &nbsp; 這類名稱不算錯，交給下面換
    p.SetParamEntityParsing(xml.parsers.expat.XML_PARAM_ENTITY_PARSING_NEVER)

    def start(name, attrs):
        n = Node(name.rsplit(":", 1)[-1], now[-1], attrs)
        n.at = p.CurrentByteIndex
        tag = TAG.match(raw, n.at)
        n.inner = n.end = n.stop = tag.end() if tag else n.at
        now[-1].kids.append(n)
        now.append(n)

    def end(name):
        n = now.pop()
        if raw[n.inner - 2:n.inner] != b"/>":
            n.end = p.CurrentByteIndex
            n.stop = raw.find(b">", n.end) + 1

    def skipped(name, is_parameter):
        if not is_parameter:
            now[-1].kids.append(html.entities.html5.get(name + ";", ""))
    p.StartElementHandler = start
    p.EndElementHandler = end
    p.CharacterDataHandler = lambda data: now[-1].kids.append(data)
    p.SkippedEntityHandler = skipped
    p.Parse(raw, True)
    return root


class _Loose(html.parser.HTMLParser):
    """XML 讀不過的書，瀏覽器會當成 HTML 重讀。常見的寫法都對得上，太亂的頂多白做幾段。"""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("", None)
        self.now = self.root
        self.lines = [0]

    def feed(self, text):
        self.size = len(text)
        self.lines += [m.end() for m in re.finditer("\n", text)]
        super().feed(text)

    def close(self):
        super().close()
        while self.now.up:
            self.now.end = self.now.stop = self.size
            self.now = self.now.up

    def _at(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        if tag in CLOSES_P:
            self._close("p", BLOCK - {"p"})
        if tag in ("li", "td", "dd", "dt"):
            self._close(tag, {"ul", "ol", "table", "dl"})
        n = Node(tag, self.now, ((k, v or "") for k, v in attrs))
        n.at = self._at()
        n.inner = n.end = n.stop = n.at + len(self.get_starttag_text())
        self.now.kids.append(n)
        if tag not in VOID:
            self.now = n

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        self._close(tag, set(), len(tag) + 3)

    def handle_data(self, data):
        self.now.kids.append(data)

    def _close(self, tag, walls, own=0):
        """own＝結束標籤自己多長，0＝沒寫結束標籤，被別的標籤關掉。"""
        n = self.now
        while n.up and n.name != tag:
            if n.name in walls:
                return
            n = n.up
        if n.up:
            at, k = self._at(), self.now
            while k is not n.up:
                k.end, k.stop = at, at + (own if k is n else 0)
                k = k.up
            self.now = n.up


def tree(raw):
    try:
        return _xml(raw)
    except (xml.parsers.expat.ExpatError, ValueError, LookupError):
        p = _Loose()
        p.feed(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw)
        p.close()
        return p.root


def _is_note(e):
    if e.name not in ("a", "sup", "sub"):
        return False
    text = e.content()
    if not NOTE_MARK.fullmatch(text):
        return False
    if e.name == "a":
        return e.inside({"sup", "sub"}) or not LETTER.fullmatch(text)
    return any(x.name == "a" and x.href for x in e.walk())


def text_of(e, note=False):
    out = []
    for k in e.kids:
        if isinstance(k, str):
            if not note:
                out.append(k)
        elif k.name == "br":
            out.append("\n")
        elif k.name not in ("script", "style"):
            out.append(text_of(k, note or k.name in READING or _is_note(k)))
    return "".join(out)


def paragraphs(raw):
    """一個內文檔的段落文字，照順序。"""
    return [text for _, text in elements(tree(raw))]


def elements(root):
    """[(元素, 文字)]"""
    out = []
    for e in root.walk():
        if e.name not in PARA or e.inside(NEVER):
            continue
        breaks, solid = 0, True
        for x in e.walk():
            if x.name in BLOCK:
                solid = False
                break
            breaks += x.name == "br"
        if not solid or breaks >= POEM_BREAKS:
            continue
        text = text_of(e)
        if text.strip():
            out.append((e, text))
    return out


def of_book(path):
    """[[段落…]…]，一個內文檔一組。讀不出來的那一檔當成空的。"""
    out = []
    with Epub(path) as book:
        for name in book.spine():
            try:
                out.append(paragraphs(book._read(name)))
            except (BadEpub, RecursionError):
                out.append([])
    return out
