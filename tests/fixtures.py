"""測試用的書與假書庫。文字都是公版（Project Gutenberg）。"""
import time
import os
import io
import json
import pathlib
import sqlite3
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]


def part(code, kind):
    """自帶的語言包的一部分，攤平成 packs.Book、packs.Native 吃的樣子。"""
    d = json.loads((ROOT / "packs" / code / "pack.json").read_text(encoding="utf-8"))
    return {**{k: d[k] for k in ("code", "name", "self", "tested", "by") if k in d}, **d[kind]}


def whole(book=None, native=None, **more):
    """攤平的一或兩部分 → pack.json 的內容。"""
    from graded_reader import packs
    return {**packs.upgrade(*({**d, "kind": k} for k, d in (("book", book), ("native", native)) if d)), **more}


try:  # 作業系統是別的語言時，測試照樣從繁體中文開始
    from graded_reader import packs as _packs
    _packs.system_language = lambda: ""
except ImportError:
    pass
try:  # 假的模型寫的不像真的翻譯，每一句都會被當成漏了、多送一次；要測這件事的（test_doubt.py）自己打開
    from graded_reader import doubt as _doubt
    LOOK, _doubt.Doubt.look = _doubt.Doubt.look, lambda *a, **k: []
except ImportError:
    pass
_texts = json.loads((ROOT / "model-test/test_texts.json").read_text(encoding="utf-8"))["passages"]
ENGLISH = [" ".join(s["t"] for s in p["sentences"]) for p in _texts]
FRENCH = "Il était une fois une petite fille de village, la plus jolie qu'on eût su voir : sa mère en était folle, et sa mère-grand plus folle encore. " * 8


class Zip(zipfile.ZipFile):
    """裡面每個檔案的時間固定。照現在的時間寫的話，同一本做兩次、剛好跨過 2 秒，就變成兩本不同的書（書架認的是檔案內容）。"""
    def writestr(self, name, data, compress_type=None, compresslevel=None):
        info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
        info.compress_type, info.external_attr = self.compression, 0o600 << 16
        super().writestr(info, data, compress_type, compresslevel)


def png(size=(60, 90), color=(180, 40, 40)):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "PNG")
    return b.getvalue()


def epub(path, title="Pride and Prejudice", author="Jane Austen", lang="en", chapters=None, cover=True, drm=None, picture=False, raw=None):
    """raw：每一章的內文自己寫（已經是 HTML），不加標題。"""
    chapters = raw or ENGLISH if chapters is None else chapters
    if picture:
        chapters = ["1", "2", "3"]
    items, refs = [], []
    with Zip(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        if drm:
            z.writestr("META-INF/encryption.xml", '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:enc="http://www.w3.org/2001/04/xmlenc#">'
                       f'<enc:EncryptedData><enc:EncryptionMethod Algorithm="{drm}"/></enc:EncryptedData></encryption>')
        for i, text in enumerate(chapters, 1):
            img = '<img src="../img/cover.png"/>' if picture else ""
            z.writestr(f"OEBPS/text/ch%201{i}.xhtml".replace("%20", " "), '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>not body text</title></head>'
                       '<body>' + (text if raw else f'<h1>Chapter {i}</h1>{img}<p>{text.replace("&", "&amp;")}</p>') + '</body></html>')
            items.append(f'<item id="c{i}" href="text/ch%201{i}.xhtml" media-type="application/xhtml+xml"/>')
            refs.append(f'<itemref idref="c{i}"/>')
        meta = ""
        if cover or picture:
            z.writestr("OEBPS/img/cover.png", png())
            items.append('<item id="cov" href="img/cover.png" media-type="image/png"/>')
            meta = '<meta name="cover" content="cov"/>'
        language = f"<dc:language>{lang}</dc:language>" if lang else ""
        z.writestr("OEBPS/content.opf", '<package xmlns="http://www.idpf.org/2007/opf" version="2.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator>{language}{meta}</metadata>'
                   f'<manifest>{"".join(items)}</manifest><spine>{"".join(refs)}</spine></package>')
    return path


def swap(new, old):
    """換掉控制檔。Windows 上別的行程剛好在讀那個檔就換不了，等一下再換。"""
    for left in range(40, -1, -1):
        try:
            return os.replace(new, old)
        except PermissionError:
            if not left:
                raise
            time.sleep(0.05)


def rich_epub(path, repeat=6, unique=False, short=False, cap=False):
    """排版花樣多的書：長段落、行內標記、清單、引文、註腳、圖片、詩、段落裡的錨點。
    unique：每一段的內文都不一樣（內文一樣的段落只會改寫一次，測不到「還沒改寫好」）。short：夾一段短到不改寫的對話。
    cap：章首沒有標題，第一個字放大、行高寫得很小（Klara and the Sun 的寫法）；cap="tag" 是另一種寫法，用標籤包住那個字。"""
    para = [f"<p>{t.replace('&', '&amp;')}</p>" for t in ENGLISH]
    note = ('<p class="ind">It was a <em>very</em> long walk, and the <b>old man</b> did not say much.<sup><a id="r1" href="#n1">1</a></sup> '
            'He stopped twice. <a id="mark"/>Then he looked at the river, <i>slowly</i>, and he smiled at the child. '
            'She did not know why he smiled <img src="../img/cover.png" style="height:1em"/> at her. But she smiled too.</p>')
    extra = ('<ul><li>The first thing he took was a small lamp. It was very old.</li><li>The second thing was a map of the town.</li></ul>'
             '<blockquote>“Do you see it?” asked the man. “I see it now,” said the girl.</blockquote>'
             '<div>This text is inside a plain box. It has two sentences.</div>'
             '<p>Roses are red,<br/>violets are blue,<br/>sugar is sweet,<br/>and so are you.</p>'
             '<table><tr><td>Nothing in this table should change at all.</td></tr></table>')
    body = "".join(note.replace('id="r1"', f'id="r{k}"').replace('id="mark"', f'id="mark{k}"') + "".join(p.replace("<p>", f"<p>Part {k} of chapter CH. ") if unique else p for p in para)
                   + (extra.replace("The first", f"In part {k} of chapter CH the first").replace("“Do you", f"“In part {k} of chapter CH do you").replace("This text", f"Part {k} of chapter CH: this text") if unique else extra) for k in range(repeat))
    if short:
        body = body.replace("smiled too.</p>", "smiled too.</p><p>“Yes, sir.”</p>")
    if unique:
        body = body.replace("It was a <em>very", "Chapter CH. It was a <em>very")
    page = ('<html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title><style>.ind{text-indent:2em}p{margin:0 0 .5em;text-align:justify}</style></head>'
            '<body><h1>Chapter %d</h1>' + body + '<p id="n1">1. A note about the walk.</p></body></html>')
    if cap == "tag":
        body_from = '<p class="ind">Chapter CH. It'
        page = page.replace("<h1>Chapter %d</h1>", "<!-- %d -->").replace(body_from, '<p class="ind"><span class="drop"><b>C</b></span>hapter CH. It', 1).replace("</style>", ".drop{float:left;font-size:4.5em;line-height:.35em;margin-right:.1em}</style>")
    elif cap:
        page = page.replace("<h1>Chapter %d</h1>", "<!-- %d -->").replace("</style>", ".ind:first-of-type{margin-top:9em}.ind:first-of-type::first-letter{float:left;font-family:serif;font-size:4.5em;line-height:.35em}</style>")
    with Zip(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        for i in (1, 2, 3):
            z.writestr(f"OEBPS/text/c{i}.xhtml", (page % i).replace("chapter CH", f"chapter {i}").replace("Chapter CH", f"Chapter {i}"))
        z.writestr("OEBPS/img/cover.png", png())
        nav = "".join(f'<li><a href="text/c{i}.xhtml">Chapter {i}</a></li>' for i in (1, 2, 3)) + '<li><a href="text/c2.xhtml#mark3">Middle</a></li>'
        z.writestr("OEBPS/nav.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>nav</title></head>'
                   f'<body><nav epub:type="toc"><ol>{nav}</ol></nav></body></html>')
        z.writestr("OEBPS/content.opf", '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="u"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   '<dc:identifier id="u">rich-1</dc:identifier><dc:title>Rich</dc:title><dc:creator>Test</dc:creator><dc:language>en</dc:language></metadata><manifest>'
                   + "".join(f'<item id="c{i}" href="text/c{i}.xhtml" media-type="application/xhtml+xml"/>' for i in (1, 2, 3))
                   + '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/><item id="cov" href="img/cover.png" media-type="image/png"/></manifest>'
                   '<spine><itemref idref="c1"/><itemref idref="c2"/><itemref idref="c3"/></spine></package>')
    return path


SCHEMA = """
CREATE TABLE books(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL DEFAULT 'Unknown' COLLATE NOCASE, sort TEXT COLLATE NOCASE,
  timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP, pubdate TIMESTAMP DEFAULT CURRENT_TIMESTAMP, series_index REAL NOT NULL DEFAULT 1.0,
  author_sort TEXT COLLATE NOCASE, isbn TEXT DEFAULT '', lccn TEXT DEFAULT '', path TEXT NOT NULL DEFAULT '', flags INTEGER NOT NULL DEFAULT 1,
  uuid TEXT, has_cover BOOL DEFAULT 0, last_modified TIMESTAMP NOT NULL DEFAULT '2000-01-01 00:00:00+00:00');
CREATE TABLE authors(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, sort TEXT, link TEXT NOT NULL DEFAULT '');
CREATE TABLE books_authors_link(id INTEGER PRIMARY KEY, book INTEGER NOT NULL, author INTEGER NOT NULL);
CREATE TABLE languages(id INTEGER PRIMARY KEY, lang_code TEXT NOT NULL COLLATE NOCASE);
CREATE TABLE books_languages_link(id INTEGER PRIMARY KEY, book INTEGER NOT NULL, lang_code INTEGER NOT NULL, item_order INTEGER NOT NULL DEFAULT 0);
CREATE TABLE series(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, sort TEXT);
CREATE TABLE books_series_link(id INTEGER PRIMARY KEY, book INTEGER NOT NULL, series INTEGER NOT NULL);
CREATE TABLE data(id INTEGER PRIMARY KEY, book INTEGER NOT NULL, format TEXT NOT NULL COLLATE NOCASE, uncompressed_size INTEGER NOT NULL, name TEXT NOT NULL);
"""


def library(folder, schema=SCHEMA):
    """三本書：有 EPUB 的英文書（兩位作者）、沒封面沒標語言的書、只有 PDF 的書。"""
    folder.mkdir(parents=True)
    con = sqlite3.connect(folder / "metadata.db")
    # 真的 Calibre 結構有觸發器會用到這兩個函式
    con.create_function("title_sort", 1, lambda s: s)
    con.create_function("uuid4", 0, lambda: "auto")
    con.executescript(schema)
    ex = con.execute
    for i, (t, p, u) in enumerate([("Pride and Prejudice", "Jane Austen/Pride and Prejudice (1)", "u-1"),
                                   ("Alice's Adventures", "Lewis Carroll/Alice's Adventures (2)", "u-2"), ("A PDF", "X/A PDF (3)", "u-3")], 1):
        ex("INSERT INTO books(id,title,author_sort,path) VALUES(?,?,?,?)", (i, t, p.split("/")[0], p))
        ex("UPDATE books SET uuid=?, has_cover=?, sort=? WHERE id=?", (u, i == 1, t, i))
        (folder / p).mkdir(parents=True)
    for i, n in enumerate(["Jane Austen", "Doe| John", "Lewis Carroll"], 1):
        ex("INSERT INTO authors(id,name,sort) VALUES(?,?,?)", (i, n, n))
    for b, a in [(1, 1), (1, 2), (2, 3)]:
        ex("INSERT INTO books_authors_link(book,author) VALUES(?,?)", (b, a))
    ex("INSERT INTO languages(id,lang_code) VALUES(1,'eng')")
    ex("INSERT INTO books_languages_link(book,lang_code) VALUES(1,1)")
    for b, f, n in [(1, "EPUB", "pp"), (1, "PDF", "pp"), (2, "EPUB", "alice"), (3, "PDF", "pdf")]:
        ex("INSERT INTO data(book,format,uncompressed_size,name) VALUES(?,?,1,?)", (b, f, n))
    con.commit()
    con.close()
    one = folder / "Jane Austen/Pride and Prejudice (1)"
    epub(one / "pp.epub")
    (one / "cover.jpg").write_bytes(png((900, 1400)))
    epub(folder / "Lewis Carroll/Alice's Adventures (2)/alice.epub", title="Alice", author="Lewis Carroll", lang="", cover=False)
    return folder


# 書架上一本書的刻度表：傳書號，回傳 { rows: [[狀態, 名字, 數字]…]（翻譯那一條只留有內容的一格，名字寫「中文」）, on: 選中的那一格寫的字（原文自己一格或在某一級底下都寫「原文」） }
CARD = """(id) => {
  const [own, theirs] = document.querySelectorAll(`[data-book="${id}"] .gr-rungs:not([hidden])`), cells = (e) => (e ? [...e.querySelectorAll('.gr-rung:not([hidden])')] : []);
  const name = (x) => x.children[1].textContent, n = (x) => x.children[2].textContent, zh = cells(theirs).find((x) => n(x)) ?? cells(theirs).find((x) => 'on' in x.dataset) ?? cells(theirs)[0], on = cells(own).find((x) => 'on' in x.dataset);
  return { rows: [...cells(own).map((x) => [x.dataset.state, name(x), n(x)]), ...(zh ? [[zh.dataset.state, '中文', n(zh)]] : [])], on: on && (n(on) === '原文' ? '原文' : name(on)) };
}"""


def rung(pg, book, name):
    """按書架上那一本的某一級；name＝級數，或「原文」。"""
    pg.locator(f'[data-book="{book}"] .gr-rungs').first.locator(".gr-rung:not([hidden])").filter(has_text=name).first.click()


VIEWS = {"levels", "versions", "sides", "alone", "mode", "single", "compare_left", "compare_right", "native"}


def follows(app):
    """書加入書架時就抄好自己的一份，之後改通用設定不會動到它。測試常常先加書、再改設定擺出要的畫面：
    改這幾個設定時把抄來的丟掉、重新抄一次。使用者自己改過的難度留著。測通用設定本身的不要用（app.settings.update = 原本的）。"""
    real, books = app.settings.update, app.books

    def update(changes):
        was = {b["id"]: books.packs.level(books.packs.books[b["pack"]["code"]]) for b in books.shelf() if b["pack"]} if changes.keys() & VIEWS else {}
        out = real(changes)
        for n, level in was.items():
            books.set_state(n, {"kept": None, "versions": None, "sides": None, "alone": None, **({"level": None} if books.state(n).get("level") == level else {})})
        books.seed_all()
        app.prep.changed()
        return out
    app.settings.update = update
    return real
