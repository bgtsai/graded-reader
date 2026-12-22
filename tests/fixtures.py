"""測試用的書與假書庫。文字都是公版（Project Gutenberg）。"""
import io
import json
import pathlib
import sqlite3
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
_texts = json.loads((ROOT / "model-test/test_texts.json").read_text(encoding="utf-8"))["passages"]
ENGLISH = [" ".join(s["t"] for s in p["sentences"]) for p in _texts]
FRENCH = "Il était une fois une petite fille de village, la plus jolie qu'on eût su voir : sa mère en était folle, et sa mère-grand plus folle encore. " * 8


def png(size=(60, 90), color=(180, 40, 40)):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "PNG")
    return b.getvalue()


def epub(path, title="Pride and Prejudice", author="Jane Austen", lang="en", chapters=None, cover=True, drm=None, picture=False):
    chapters = ENGLISH if chapters is None else chapters
    if picture:
        chapters = ["1", "2", "3"]
    items, refs = [], []
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        if drm:
            z.writestr("META-INF/encryption.xml", '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:enc="http://www.w3.org/2001/04/xmlenc#">'
                       f'<enc:EncryptedData><enc:EncryptionMethod Algorithm="{drm}"/></enc:EncryptedData></encryption>')
        for i, text in enumerate(chapters, 1):
            img = '<img src="../img/cover.png"/>' if picture else ""
            z.writestr(f"OEBPS/text/ch%201{i}.xhtml".replace("%20", " "), '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>not body text</title></head>'
                       f'<body><h1>Chapter {i}</h1>{img}<p>{text.replace("&", "&amp;")}</p></body></html>')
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
