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
NOTE_MARK = re.compile(r"\s*[\[(]?(?:\d{1,4}|[*†‡§¶]{1,3}|[a-z])[\])]?\s*", re.I | re.A)
LETTER = re.compile(r"\s*[a-z]\s*", re.I | re.A)


class Node:
    __slots__ = ("name", "href", "up", "kids")

    def __init__(self, name, up, href=False):
        self.name, self.up, self.href, self.kids = name, up, href, []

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


def _xml(raw):
    root = Node("", None)
    now = [root]
    p = xml.parsers.expat.ParserCreate()
    p.buffer_text = True
    p.UseForeignDTD(True)  # &nbsp; 這類名稱不算錯，交給下面換
    p.SetParamEntityParsing(xml.parsers.expat.XML_PARAM_ENTITY_PARSING_NEVER)

    def start(name, attrs):
        n = Node(name.rsplit(":", 1)[-1], now[-1], "href" in attrs)
        now[-1].kids.append(n)
        now.append(n)

    def skipped(name, is_parameter):
        if not is_parameter:
            now[-1].kids.append(html.entities.html5.get(name + ";", ""))
    p.StartElementHandler = start
    p.EndElementHandler = lambda name: now.pop()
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

    def handle_starttag(self, tag, attrs):
        if tag in CLOSES_P:
            self._close("p", BLOCK - {"p"})
        if tag in ("li", "td", "dd", "dt"):
            self._close(tag, {"ul", "ol", "table", "dl"})
        n = Node(tag, self.now, any(k == "href" for k, _ in attrs))
        self.now.kids.append(n)
        if tag not in VOID:
            self.now = n

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        self._close(tag, set())

    def handle_data(self, data):
        self.now.kids.append(data)

    def _close(self, tag, walls):
        n = self.now
        while n.up and n.name != tag:
            if n.name in walls:
                return
            n = n.up
        if n.up:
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
            out.append(text_of(k, note or _is_note(k)))
    return "".join(out)


def paragraphs(raw):
    """一個內文檔的段落文字，照順序。"""
    out = []
    for e in tree(raw).walk():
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
            out.append(text)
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
