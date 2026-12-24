"""Calibre 書庫。一律唯讀：只用 mode=ro 開 metadata.db、只讀取書檔。"""
import json
import os
import pathlib
import re
import sqlite3
import threading
import time
import urllib.parse

from .text import mark, tr

BUSY_RETRIES = 4
BUSY_WAIT_S = 0.5
SQLITE_WAIT_S = 1
LIST_WAIT_S = 8       # NAS 關著時 Windows 會卡二三十秒，不讓畫面跟著卡
FILE_WAIT_S = 3

MESSAGES = {
    "none": mark("還沒選書庫。"),
    "missing": mark("找不到書庫：{path}。硬碟或 NAS 沒有開的話，開了再試一次。"),
    "not_library": mark("這個資料夾不是 Calibre 書庫（裡面沒有 metadata.db）：{path}。一般的資料夾填在下面那一格。"),
    "busy": mark("Calibre 正在寫入書庫，等一下再試。"),
    "broken": mark("書庫的 metadata.db 讀不出來：{detail}"),
    "loading": mark("書庫回應很慢，還在讀。"),
    "folder_missing": mark("找不到資料夾：{path}。硬碟或 NAS 沒有開的話，開了再試一次。"),
    "folder_broken": mark("資料夾讀不出來：{detail}"),
}


def ro_uri(path):
    """SQLite 的唯讀網址。NAS 的 \\\\主機\\資料夾 要變成 file:////主機/…（主機寫在 // 後面會被 SQLite 拒絕）。"""
    p = str(path).replace("\\", "/")
    if not re.match(r"/|[A-Za-z]:/", p):
        p = os.path.abspath(p).replace("\\", "/")
    head = "file://" if p.startswith("/") else "file:///"
    return head + urllib.parse.quote(p, safe="/:") + "?mode=ro"


def find_libraries(config_dir=None):
    """從 Calibre 自己的設定找書庫：目前用的排第一，再來是用過最多次的。"""
    if config_dir is None:
        env = os.environ.get("CALIBRE_CONFIG_DIRECTORY")
        base = os.environ.get("APPDATA")
        config_dir = env or (pathlib.Path(base) / "calibre" if base else pathlib.Path.home() / ".config" / "calibre")
    config_dir = pathlib.Path(config_dir)
    found = []

    def read(name):
        try:
            data = json.loads((config_dir / name).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}
    current = read("global.py.json").get("library_path")
    if isinstance(current, str) and current:
        found.append(current)
    stats = read("gui.json").get("library_usage_stats")
    if isinstance(stats, dict):
        found += [p for p, _ in sorted(stats.items(), key=lambda kv: -kv[1] if isinstance(kv[1], (int, float)) else 0)]
    seen, out = set(), []
    for p in found:
        k = os.path.normcase(os.path.normpath(p))
        if k not in seen:
            seen.add(k)
            out.append(os.path.normpath(p))
    return out


def with_timeout(fn, seconds):
    """在另一條執行緒跑，逾時就先回來（那條執行緒自己跑完就結束）。回傳 (有沒有做完, 結果)。"""
    box = {}

    def work():
        try:
            box["value"] = fn()
        except Exception as e:  # noqa: BLE001 — 原樣帶回呼叫端丟出
            box["error"] = e
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(seconds)
    if "error" in box:
        raise box["error"]
    return "value" in box, box.get("value")


class LibraryError(Exception):
    def __init__(self, state, **kw):
        super().__init__(tr(MESSAGES[state]).format(**kw))
        self.state = state


def read_books(library):
    library = pathlib.Path(library)
    db = library / "metadata.db"
    if not library.is_dir():
        raise LibraryError("missing", path=library)
    if not db.is_file():
        raise LibraryError("not_library", path=library)
    for attempt in range(BUSY_RETRIES):
        try:
            return _query(db)
        except sqlite3.OperationalError as e:
            text = str(e).lower()
            # 唯讀開檔時碰到寫到一半的交易，SQLite 回的是 readonly／unable to open，等對方寫完就好
            if not any(w in text for w in ("lock", "busy", "readonly", "unable to open")):
                raise LibraryError("broken", detail=e) from e
            if attempt == BUSY_RETRIES - 1:
                raise LibraryError("busy") from e
            time.sleep(BUSY_WAIT_S)
        except sqlite3.DatabaseError as e:
            raise LibraryError("broken", detail=e) from e


def _query(db):
    con = sqlite3.connect(ro_uri(db), uri=True, timeout=SQLITE_WAIT_S)
    try:
        def many(sql):
            out = {}
            for book, value in con.execute(sql):
                out.setdefault(book, []).append(value)
            return out
        con.execute("BEGIN")  # 幾個查詢要看到同一個時間點的書庫
        authors = many("SELECT l.book, a.name FROM books_authors_link l JOIN authors a ON a.id=l.author ORDER BY l.id")
        langs = many("SELECT l.book, g.lang_code FROM books_languages_link l JOIN languages g ON g.id=l.lang_code ORDER BY l.id")
        series = many("SELECT l.book, s.name FROM books_series_link l JOIN series s ON s.id=l.series")
        rows = con.execute(
            "SELECT b.id, b.uuid, b.title, b.sort, b.author_sort, b.path, b.has_cover, b.series_index,"
            " strftime('%s', b.timestamp), strftime('%s', b.last_modified), d.name"
            " FROM books b JOIN data d ON d.book=b.id AND upper(d.format)='EPUB' ORDER BY b.id").fetchall()
        return [{
            "id": r[0], "uuid": r[1] or "", "title": r[2], "title_sort": r[3] or r[2], "author_sort": r[4] or "",
            # Calibre 把作者名字裡的逗號存成 |
            "author": "、".join(a.replace("|", ",") for a in authors.get(r[0], [])),
            "langs": langs.get(r[0], []), "series": (series.get(r[0]) or [""])[0], "series_index": r[7],
            "added": int(r[8] or 0), "modified": int(r[9] or 0), "has_cover": bool(r[6]),
            "path": r[5], "file": r[10] + ".epub",
        } for r in rows]
    finally:
        con.close()


class Calibre:
    """記住上次讀到的清單；metadata.db 沒變就不重讀。"""
    def __init__(self):
        self._lock = threading.Lock()
        self._library = None
        self._stamp = None
        self._books = {}

    def _load(self, library):
        with self._lock:
            try:
                st = os.stat(os.path.join(library, "metadata.db"))
                stamp = (st.st_size, st.st_mtime_ns)
            except OSError:
                stamp = None
            if stamp is None or library != self._library or stamp != self._stamp:
                self._books = {b["id"]: b for b in read_books(library)}
                self._library, self._stamp = library, stamp
            return self._books

    def books(self, library, wait=None):
        if not library:
            raise LibraryError("none")
        done, value = with_timeout(lambda: self._load(library), LIST_WAIT_S if wait is None else wait)
        if not done:
            raise LibraryError("loading")
        return value

    def file_of(self, library, book):
        return _inside(library, book["path"], book["file"])

    def cover_of(self, library, book):
        return _inside(library, book["path"], "cover.jpg")


def _inside(library, *parts):
    root = os.path.abspath(library)
    full = os.path.abspath(os.path.join(root, *parts))
    if os.path.commonpath([root, full]) != root:
        raise LibraryError("broken", detail=tr("書的路徑跑到書庫外面"))
    return full
