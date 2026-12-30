"""一般的資料夾當書庫：裡面（含子資料夾）每一個 EPUB 就是一本。一律唯讀，不搬、不改名、不寫東西進去。

第一次要打開每個檔看書名，所以在背景慢慢看，看過的記在資料庫（表 scan）；之後只看新的、改過的。
路徑記得對到書架上哪一本（scan.book_id），檔案內容改過（換封面、改書名）還是同一本，讀到哪裡不會不見。"""
import hashlib
import json
import os
import pathlib
import threading
import time
import traceback

from .calibre import LibraryError, with_timeout
from .db import dumps
from .epub import BadEpub, Epub

ID_FROM = 1 << 48        # 編號從這裡開始，跟 Calibre 的書號（從 1 開始）不會撞
WAIT_S = 2               # 等這麼久還沒看完就先給已經看到的
SYSTEM = {"@eaDir", "#recycle", "#snapshot"}   # Synology 自己的：縮圖、回收桶
AGAIN_S = 5              # 剛看完不久就不重看
LANG3 = {"en": "eng", "fr": "fra", "de": "deu", "es": "spa", "it": "ita", "pt": "por", "ja": "jpn", "zh": "zho", "ko": "kor", "nl": "nld", "ru": "rus", "pl": "pol", "sv": "swe",
         "da": "dan", "no": "nor", "fi": "fin", "la": "lat", "el": "ell", "cs": "ces", "hu": "hun", "tr": "tur", "ar": "ara", "he": "heb"}  # 跟 Calibre 的寫法一樣，才篩得在一起


def number(path):
    return ID_FROM + int(hashlib.sha256(os.path.normcase(path).encode("utf-8", "surrogatepass")).hexdigest()[:12], 16)


def _look(path):
    """書名、作者、語言，只讀目錄那一個檔。"""
    stem = pathlib.Path(path).stem
    with Epub(path) as e:
        title, author, lang = e.title or stem, e.author, e._meta("language").lower().replace("_", "-").split("-")[0]
        cover = any((i.get("media-type") or "").startswith("image/") for i in e.manifest.values())
    first, *more = title.split(" ", 1)
    last = author.split("、")[0].split(" ")
    return {"title": title, "author": author, "cover": cover, "langs": [LANG3.get(lang, lang)] if lang and lang not in ("und", "zxx", "mul") else [],
            "title_sort": more[0] if more and first.lower() in ("the", "a", "an") else title, "author_sort": " ".join([last[-1], *last[:-1]])}


class Folder:
    def __init__(self, db, skip):
        """skip()＝不要看的資料夾（自己放書的地方，不然會列出抄來的那一份）。"""
        self.db, self.skip = db, skip
        self._lock = threading.Lock()
        self._path, self._found, self._error = "", {}, None  # {編號: 一本}
        self._left, self._bad, self._done_at, self._thread, self._run = 0, 0, 0.0, None, 0

    def books(self, folder):
        """{編號: 一本}，還沒看完的先給看到的。資料夾不在就丟 LibraryError。"""
        with self._lock:
            if folder != self._path:
                self._path, self._found, self._error, self._left, self._bad, self._done_at, self._thread = folder, {}, None, 0, 0, 0.0, None
                self._run += 1  # 還在看舊資料夾的那條自己停
            if not (self._thread and self._thread.is_alive()) and time.monotonic() - self._done_at > (AGAIN_S if self._done_at else 0):
                self._thread = threading.Thread(target=self._scan, args=(folder, self._run), daemon=True)
                self._thread.start()
            t = self._thread
        if t:
            t.join(WAIT_S)
        with self._lock:
            if self._error:
                raise self._error
            return dict(self._found)

    def state(self):
        """還有幾個檔沒看、幾個讀不出來。"""
        with self._lock:
            return {"left": self._left, "bad": self._bad, "busy": bool(self._thread and self._thread.is_alive())}

    def _scan(self, folder, run):
        try:
            done = self._walk(folder, run)
            error = None
        except LibraryError as e:
            done, error = True, e
        except Exception as e:  # noqa: BLE001 — 寫進紀錄，畫面上講得出原因
            traceback.print_exc()
            done, error = True, LibraryError("folder_broken", detail=f"{type(e).__name__}: {e}")
        with self._lock:
            if done and run == self._run:
                self._error, self._left, self._done_at = error, 0, time.monotonic()

    def _walk(self, folder, run):
        if not os.path.isdir(folder):
            raise LibraryError("folder_missing", path=folder)
        skip = {os.path.normcase(os.path.abspath(p)) for p in self.skip()}
        files = []
        for here, folders, names in os.walk(folder):
            folders[:] = sorted(f for f in folders if not f.startswith(".") and f not in SYSTEM and os.path.normcase(os.path.abspath(os.path.join(here, f))) not in skip)
            files += [os.path.join(here, n) for n in sorted(names) if n.lower().endswith(".epub") and not n.startswith(".")]
            if run != self._run:
                return False
        known = {r["path"]: r for r in self.db.all("SELECT * FROM scan")}
        found, todo, bad = {}, [], 0
        for p in files:
            try:
                st = os.stat(p)
            except OSError:
                continue
            stamp, r = f"{st.st_size}-{st.st_mtime_ns}", known.get(p)
            if r and r["stamp"] == stamp:
                bad += r["info"] == ""
                if r["info"]:
                    found[number(p)] = self._row(folder, p, st, json.loads(r["info"]))
            else:
                todo.append((p, st, stamp))
        with self._lock:
            if run != self._run:
                return False
            self._found, self._left, self._bad, self._error = found, len(todo), bad, None
        for p, st, stamp in todo:
            if run != self._run:
                return False
            try:
                info = _look(p)
            except (BadEpub, OSError, RecursionError):
                info = None
            self.db.run("INSERT INTO scan(path,stamp,info) VALUES(?,?,?) ON CONFLICT(path) DO UPDATE SET stamp=excluded.stamp, info=excluded.info", (p, stamp, dumps(info) if info else ""))
            with self._lock:
                if run != self._run:
                    return False
                self._left -= 1
                self._bad += info is None
                if info:
                    self._found[number(p)] = self._row(folder, p, st, info)
        return True

    @staticmethod
    def _row(folder, path, st, info):
        where = os.path.relpath(os.path.dirname(path), folder)
        return {"id": number(path), "title": info["title"], "title_sort": info["title_sort"], "author": info["author"], "author_sort": info["author_sort"], "langs": info["langs"],
                "series": "" if where == "." else where.replace("\\", "/"), "series_index": 0,  # 子資料夾的名稱也搜尋得到
                "added": int(st.st_mtime), "modified": int(st.st_mtime), "has_cover": info["cover"], "path": path}

    # ---- 跟書架的關係 ----
    def linked(self):
        """{路徑: 書號}"""
        return {r["path"]: r["book_id"] for r in self.db.all("SELECT path, book_id FROM scan WHERE book_id IS NOT NULL")}

    def link(self, path, book_id):
        self.db.run("INSERT INTO scan(path,stamp,info,book_id) VALUES(?,'','',?) ON CONFLICT(path) DO UPDATE SET book_id=excluded.book_id", (path, book_id))

    def path_of(self, book_id):
        """書架上這一本原本的檔，不在了就空的。同一本可能有好幾份，用還在的。"""
        rows = [r["path"] for r in self.db.all("SELECT path FROM scan WHERE book_id=?", (book_id,))]
        return next((p for p in rows if with_timeout(lambda p=p: os.path.isfile(p), WAIT_S)[1]), "")
