"""我的書架：Calibre 的書與自己開啟的檔案。上架時抄一份 EPUB 到資料夾，書庫不在也能讀。"""
import hashlib
import hmac
import io
import json
import os
import shutil
import tempfile
import threading
import time
import traceback

from . import calibre as cal, who
from .db import SHARED, dumps
from .epub import BadEpub, Epub
from .folder import ID_FROM, Folder
from .settings import sides_of
from .text import tr

COVER_SIZE = (308, 448)  # 畫面上 154×224，兩倍給高解析度螢幕
ICON = 180                 # iPad 主畫面圖示的邊長
COPY_CHUNK = 1 << 20
KEEP_S = 30 * 86400  # 從書架移除的書，書檔在回收桶放這麼久


class NotFound(Exception):
    pass


class Books:
    def __init__(self, db, settings, folder, packs):
        self.db, self.settings, self.packs = db, settings, packs
        self.calibre = cal.Calibre()
        self.folder = Folder(db, lambda: [self.files])
        self.grade = lambda key, code=None: None  # 由外面接上：原文大概是哪一級（grade.py）
        self.use(folder)
        for left in self.files.glob("*.part"):  # 上次抄到一半就關掉的
            left.unlink(missing_ok=True)
        self._lock = threading.RLock()  # 同一本書不同時抄兩次
        self.seen = lambda turned: None   # 由外面接上：有一本核對過語言了，turned＝語言因此變了
        self.arrived = lambda book_id: None   # 由外面接上：有一本書剛加進書架
        self._stop, self._again = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._look_all, daemon=True)

    # ---- 內文是哪種語言 ----
    def start(self):
        self._thread.start()

    def close(self):
        self._stop.set()
        self._again.set()
        if self._thread.is_alive():
            self._thread.join(10)

    def changed(self):
        """語言包多了、少了：以前看不出來的可能看得出來了。"""
        self._again.set()

    def _look_all(self):
        """書架上的書重看一次是哪種語言，看過的不會再看。"""
        while not self._stop.is_set():
            self._again.clear()
            for r in self.db.all("SELECT id FROM our_book WHERE on_shelf=1 ORDER BY COALESCE(read_at, added_at) DESC"):
                if self._stop.is_set():
                    return
                try:
                    self.check(r["id"])
                except Exception:  # noqa: BLE001 — 一本看不了，別本照看
                    if not self._stop.is_set():
                        traceback.print_exc()
            self._again.wait()

    def looked(self, info):
        return info.get("looked") == self.packs.sign

    def check(self, book_id):
        """這本還沒用內文核對過語言就看一次。只補上看到的，其他的照舊。"""
        with self._lock:
            r = self.get(book_id)
            old = json.loads(r["info"])
            if self.looked(old) or not self._file(book_id).exists():
                return
            try:
                with Epub(self._file(book_id)) as e:
                    new = e.info(self.packs.guess)
            except BadEpub:
                new = {}
            except OSError:   # 這次讀不到，下次開程式或打開它時再看
                return
            with self.db.tx():
                turned = self._learn(book_id, {**new, **old, "guess": new.get("guess", old.get("guess", ""))})
        self.seen(turned)

    def _learn(self, book_id, info):
        """記下書檔看到的（呼叫的人包在 tx 裡）。語言因此變了的話，看哪一級跟使用者自己改語言一樣各記各的，做好的都不動。回傳變了沒有。"""
        was, code = self.pair(book_id).book, self.code_of(book_id)
        self.db.run("UPDATE book SET info=? WHERE id=?", (dumps({**info, "looked": self.packs.sign}), book_id))
        if self.code_of(book_id) == code:
            return False
        for state in self._everyone(book_id):
            self._put(book_id, self._levels(book_id, was, state))
            if state.get("prep", {}).get("paid"):   # 換了語言等於整本重做，外部 API 要錢，不能自己開始
                self._put(book_id, {"prep": {**state["prep"], "paid": False}})
        if info.get("guess") and info.get("lang"):
            print(f"《{self.get(book_id)['title']}》書檔標的語言是 {info['lang']}，照內文當成 {info['guess']}", flush=True)
        return True

    def code_of(self, book_id):
        """這本書用哪一個語言包，None＝沒有合的。"""
        r = self.get(book_id)
        return self.packs.language(json.loads(r["info"]), json.loads(r["lang"]) if r["lang"] else None)

    def use(self, folder):
        self.files, self.covers = folder / "books", folder / "covers"
        self.files.mkdir(parents=True, exist_ok=True)
        self.covers.mkdir(parents=True, exist_ok=True)

    def hold(self):
        """搬到別的地方時握著，這段時間不能加書、換書。"""
        return self._lock

    @property
    def library(self):
        return self.settings.get("library_path")

    # ---- 清單 ----
    def shelf(self, device=None):
        self.seed_all()
        rows = self.db.all("SELECT b.*, s.value AS position, l.value AS level, v.value AS view, g.value AS lang, w.value AS versions, x.value AS sides, y.value AS alone FROM my_book b LEFT JOIN my_state s ON s.book_id=b.id AND s.key='position'"
                           " LEFT JOIN my_state x ON x.book_id=b.id AND x.key='sides' LEFT JOIN my_state y ON y.book_id=b.id AND y.key='alone' LEFT JOIN my_state l ON l.book_id=b.id AND l.key='level' LEFT JOIN my_state v ON v.book_id=b.id AND v.key='view' LEFT JOIN my_state w ON w.book_id=b.id AND w.key='versions' LEFT JOIN book_state g ON g.book_id=b.id AND g.key='lang' WHERE on_shelf=1 ORDER BY COALESCE(read_at, added_at) DESC, b.id DESC")
        return [{**self._public(r), "level": self.level_of(r), "view": json.loads(r["view"]) if r["view"] else None, **{k: json.loads(r[k]) if r[k] else None for k in ("versions", "sides", "alone")}, **self._on(r["id"], device), "grade": self.grade_of(r)} for r in rows]

    def grade_of(self, r):
        """原文大概是哪一級。語言包沒有分級資料的沒有；剛改成別的語言的，以前算的不算數。"""
        code = self.packs.language(json.loads(r["info"]), json.loads(r["lang"]) if r["lang"] else None)
        return self.grade(f"b{r['id']}", code) if code else None

    def layer(self):
        """難度分兩層：通用設定，和只有這本書的（book_state 的 level，有寫就是這本單獨改過）。
        以前加入書架時就記死的（level_old，資料庫第 17 步改的名）只看一次：跟通用設定一樣的當成沒改過，以後跟著變；
        不一樣的可能是使用者在書裡換過，留著當這本單獨改過的。看過的改名 level_was，不刪。"""
        for r in self.db.all("SELECT b.id, b.info, l.value AS level, g.value AS lang FROM book b JOIN my_state l ON l.book_id=b.id AND l.key='level_old' LEFT JOIN book_state g ON g.book_id=b.id AND g.key='lang'"):
            code, old = self.packs.language(json.loads(r["info"]), json.loads(r["lang"]) if r["lang"] else None), json.loads(r["level"])
            if not code:
                continue  # 那種語言的包現在不在，等它在的時候再看
            keep = old in self.packs.books[code].levels and old != self.packs.level(self.packs.books[code]) and "level" not in self.state(r["id"])
            self.set_state(r["id"], {**({"level": old} if keep else {}), "level_old": None, "level_was": old})

    # ---- 用什麼打開 ----
    def seed_all(self):
        """書架上每一本都要有自己的一份，還沒有的抄通用設定。加入書架、剛看出是哪種語言、換了語言、以前加的書（更新之後第一次）都走這裡。"""
        for r in self.db.all("SELECT b.id, b.info, g.value AS lang, k.value AS kept FROM my_book b LEFT JOIN book_state g ON g.book_id=b.id AND g.key='lang' LEFT JOIN my_state k ON k.book_id=b.id AND k.key='kept' WHERE b.on_shelf=1"):
            code = self.packs.language(json.loads(r["info"]), json.loads(r["lang"]) if r["lang"] else None)
            if code and (not r["kept"] or json.loads(r["kept"]) != code):
                self.set_state(r["id"], self._seed(r["id"], code))

    def seed_everyone(self):
        """更新之後打開程式：在有人改通用設定之前，把每個人書架上的書照現在看到的樣子記下來。"""
        for r in self.db.all("SELECT DISTINCT person FROM person_book ORDER BY person"):
            with who.acting(r["person"]):
                self.seed_all()

    def _seed(self, book_id, code):
        """這本書自己的一份：難度、兩格各放什麼、左右、單頁。以前單獨改過的照改過的，沒有的抄通用設定；之後通用設定怎麼改都不影響它。
        以前每台裝置可以自己選單頁與左右，跟電腦不一樣的另外記成 alone@裝置、sides@裝置。"""
        state, pair, values = self.state(book_id), self.packs.pair(code), self.settings.all()
        level = state.get("level") if state.get("level") in pair.levels else self.packs.level(pair.book)
        two = self.versions(pair, level, state.get("versions"))
        def view(v):
            alone = self.alone(pair, two, level, v, state.get("alone"), state.get("view"))
            return {"sides": list(state.get("sides") or sides_of(v, code)), "alone": "*" if alone == level else alone}
        out = {"kept": code, "level": level, "versions": ["*" if two[0] == level else two[0], two[1] or "-"], **view(values)}
        if "sides" in state or "alone" in state:
            return out
        for d in self.db.all("SELECT id FROM device WHERE person=me()"):
            own = {r["key"]: json.loads(r["value"]) for r in self.db.all("SELECT key, value FROM device_setting WHERE device_id=?", (d["id"],)) if r["key"] in ("sides", "alone", "mode", "single", "compare_left", "compare_right")}
            if own.keys() & {"compare_left", "compare_right"}:
                own.setdefault("sides", {})
            if "single" in own:
                own.setdefault("alone", {})
            theirs = view({**values, **own})
            out.update({f"{k}@{d['id']}": x for k, x in theirs.items() if x != out[k]})
        return out

    def _on(self, book_id, device):
        """這台裝置以前自己選過的單頁、左右。這本改過一次之後就沒有了，大家一樣。"""
        if not device:
            return {}
        return {r["key"].split("@")[0]: json.loads(r["value"]) for r in self.db.all("SELECT key, value FROM my_state WHERE book_id=? AND key IN (?,?)", (book_id, f"alone@{device}", f"sides@{device}"))}

    def open_with(self, book_id, changes):
        """改這本用什麼打開。單頁、左右改過的，各裝置以前自己的就不要了。"""
        old = [k for k in self.state(book_id) if k.split("@")[0] in changes and "@" in k]
        self.set_state(book_id, {**changes, **dict.fromkeys(old)})

    def speak(self, book_id, lang):
        """改這本書的語言，全家一起變。每種語言看哪一級各自記著，改回來就是原本那一級。"""
        was = self.pair(book_id).book
        with self.db.tx():
            self._put(book_id, {"lang": lang})
            for state in self._everyone(book_id):
                self._put(book_id, self._levels(book_id, was, state))

    def _everyone(self, book_id):
        """輪到每一個記過這本書的人，給他記的東西；這時候改的就是他的。"""
        for r in self.db.all("SELECT DISTINCT person FROM person_state WHERE book_id=? ORDER BY person", (book_id,)):
            with who.acting(r["person"]):
                yield self.state(book_id)

    def _levels(self, book_id, was, state):
        """語言剛從 was 換掉：原本那一級收起來，拿出現在這種語言的。"""
        levels = {**state.get("levels", {}), **({was.code: state["level"]} if state.get("level") in was.levels else {})}
        return {"versions": None, "alone": None, "sides": None, "kept": None, **{k: None for k in state if "@" in k}, "levels": levels, "level": levels.get(self.pair(book_id).book.code)}

    def level_of(self, r):
        """這本單獨改過的級數，None＝照通用設定。換了語言包以後沒有那一級，也當成沒改過。"""
        level, code = json.loads(r["level"]) if r["level"] else None, self.packs.language(json.loads(r["info"]), json.loads(r["lang"]) if r["lang"] else None)
        return level if code and level in self.packs.books[code].levels else None

    def pair(self, book_id):
        """這本書的語言＋母語。沒有合的語言包、沒有這本書，都當成英文（查字要有東西可以用）。"""
        try:
            r = self.get(book_id) if isinstance(book_id, int) else None
        except NotFound:
            r = None
        return self.packs.pair(self.packs.language(json.loads(r["info"]), json.loads(r["lang"]) if r["lang"] else None) if r else None)

    def versions(self, pair, level, own=None):
        """這本書看哪兩份：(第 1 份, 第 2 份)，沒有的是空字串。level＝現在的難度；own＝這本單獨選的（book_state 的 versions）。
        語言包拿掉了、級數不見了的就當成沒選過。第 1 份是 "*"＝這本要改寫（平常設定的是翻譯），照這本的難度。頁面那邊是 web/two.js 的 twoOf()。"""
        usual = self.packs.settings.get("versions").get(pair.book.code) or ["", ""]
        if own and own[1] == "-":   # 這本沒有第 2 份（母語寫的書）
            own, usual = [own[0], ""], [usual[0], ""]
        first, second = (next((level if x == "*" else x for x in (mine, theirs) if x and (x == "*" or pair.can(x))), "") for mine, theirs in zip(own or ["", ""], usual))
        return first or level, second or ("" if pair.same else pair.tag)

    @staticmethod
    def alone(pair, two, level, values, own=None, view=""):
        """單頁時看哪一份的代碼（"original"＝原文）。values＝設定；own＝這本單獨選的；view＝以前在書架上選過看原文或改寫的。頁面那邊是 web/two.js 的 aloneOf()。"""
        def real(code):
            return level if code == "*" else code if code == "original" or pair.can(code) else ""
        if got := real(own):
            return got
        if view:
            return "original" if view == "original" else two[0]
        if got := real(values["alone"].get(pair.book.code)):
            return got
        kind = values["single"] if values["mode"] == "compare" else values["mode"]
        return "original" if kind == "original" else (two[1] or two[0]) if kind == "zh" else two[0]

    def speaks(self, book_id):
        """這本書的語言有沒有語言包（圖片書、認不出語言的沒有）。"""
        r = self.get(book_id)
        info = json.loads(r["info"])
        return info.get("kind") == "text" and bool(self.packs.language(info, json.loads(r["lang"]) if r["lang"] else None))

    def _public(self, r):
        out = {k: r[k] for k in ("id", "source", "calibre_id", "title", "author", "added_at", "read_at")}
        out["on_shelf"] = bool(r["on_shelf"])
        out["info"] = json.loads(r["info"])
        out["lang"] = json.loads(r["lang"]) if r.get("lang") else None      # 使用者自己選的語言
        out["pack"] = self.packs.public(self.packs.language(out["info"], out["lang"]))
        out["tag"] = out["lang"] or self.packs.tag(out["info"])
        out["speaks"] = out["pack"]["code"] if out["pack"] else self.packs.of_tag(self.packs.tag(out["info"]))   # 給書架篩選：沒標語言是空字串，沒有那種語言的包是 None
        out["position"] = json.loads(r["position"]) if r.get("position") else None
        return out

    def calibre_books(self):
        """全部書籍。讀不到時丟 LibraryError，由呼叫端寫明原因。"""
        shelf = {r["source_key"]: r["id"] for r in self.db.all("SELECT id, source_key FROM my_book WHERE source='calibre' AND on_shelf=1")}
        speaks = self._speaks()
        out = []
        for b in self.calibre.books(self.library).values():
            row = {k: v for k, v in b.items() if k not in ("path", "file", "uuid")}
            row["book_id"] = shelf.get(self._key(b))
            row["lang"] = speaks.get(row["book_id"]) or self.packs.of_tags(b["langs"])
            row["grade"] = self.grade(self._key(b)) or (self.grade(f"b{row['book_id']}") if row["book_id"] else None)
            out.append(row)
        return out

    def _speaks(self):
        """書架上每一本是哪種語言。全部書籍裡同一本的跟著它，兩邊的篩選才一樣。"""
        rows = self.db.all("SELECT b.*, g.value AS lang FROM my_book b LEFT JOIN book_state g ON g.book_id=b.id AND g.key='lang' WHERE on_shelf=1")
        return {r["id"]: self._public(r)["speaks"] for r in rows}

    def folder_books(self):
        folder = self.settings.get("folder_path")
        if not folder:
            raise cal.LibraryError("none")
        on = self._speaks()
        books, linked = self.folder.books(folder), self.folder.linked()
        out = []
        for b in books.values():
            mine = linked.get(b["path"]) if linked.get(b["path"]) in on else None
            out.append({**{k: v for k, v in b.items() if k != "path"}, "lang": on.get(mine) or self.packs.of_tags(b["langs"]), "book_id": mine, "grade": self.grade(f"f{b['id']}") or (self.grade(f"b{mine}") if mine else None)})
        return out

    def library_files(self):
        """兩種書庫裡的每一本，給 grade.py：(身分, 檔案版本, 在哪裡, 哪一個語言包, 畫面上是哪一本)。讀不到的那一邊略過。"""
        library, folder = self.library, self.settings.get("folder_path")
        for read, key, path in ((lambda: self.calibre.books(library), self._key, lambda b: self.calibre.file_of(library, b)),
                                (lambda: self.folder.books(folder) if folder else {}, lambda b: f"f{b['id']}", lambda b: b["path"])):
            try:
                books = read()
            except cal.LibraryError:
                continue
            for b in sorted(books.values(), key=lambda b: -b["added"]):
                yield key(b), str(b["modified"]), (lambda b=b, path=path: path(b)), self.packs.of_tags(b["langs"]), {"row": b["id"]}

    def all_books(self):
        books, wrong = [], []
        for read in (self.calibre_books, self.folder_books):
            try:
                books += read()
            except cal.LibraryError as e:
                wrong.append(e)
        if len(wrong) == 2:  # 兩邊都沒有：沒設定的那一邊不用講
            raise next((e for e in wrong if e.state != "none"), wrong[0])
        return {"books": books, "wrong": [{"code": "library_" + e.state, "message": str(e)} for e in wrong if e.state != "none"], "folder": self.folder.state()}

    def _key(self, b):
        return b["uuid"] or f"{os.path.normcase(self.library)}#{b['id']}"

    def get(self, book_id):
        r = self.db.one("SELECT b.*, s.value AS position, g.value AS lang FROM my_book b LEFT JOIN my_state s ON s.book_id=b.id AND s.key='position' LEFT JOIN book_state g ON g.book_id=b.id AND g.key='lang' WHERE b.id=?", (book_id,))
        if not r:
            raise NotFound(tr("沒有這本書。"))
        return r

    def mine(self, book_id):
        """放過自己的書架（移除了也算，位置還留著）。"""
        return self.db.one("SELECT 1 FROM person_book WHERE person=me() AND book_id=?", (book_id,)) is not None

    def public(self, book_id):
        return self._public(self.get(book_id))

    # ---- 上架 ----
    def add_calibre(self, calibre_id):
        b = self.calibre.books(self.library).get(calibre_id)
        if not b:
            raise NotFound(tr("Calibre 書庫裡沒有這本書，或它沒有 EPUB。"))
        src = self.calibre.file_of(self.library, b)
        with self._lock:
            old = self.db.one("SELECT id, file_stamp FROM book WHERE source='calibre' AND source_key=?", (self._key(b),))
            try:
                stamp = _stamp(src)
                if not (old and old["file_stamp"] == stamp and self._file(old["id"]).exists()):
                    part = self._copy(src)
                else:
                    part = None
            except OSError as e:
                raise NotFound(tr("讀不到這本書的檔案。書庫的硬碟或 NAS 沒有開的話，開了再試一次。")) from e
            return self._store("calibre", self._key(b), b["id"], b["title"], b["author"], stamp, part)

    def add_folder(self, number):
        """一般資料夾裡的一本。身分跟自己開啟的檔案一樣是檔案內容，所以以前開過同一個檔就會接上。"""
        b = self.folder.books(self.settings.get("folder_path")).get(number)
        if not b:
            raise NotFound(tr("資料夾裡沒有這本書了。"))
        with self._lock:
            old = self.db.one("SELECT b.id, b.source, b.source_key, b.file_stamp FROM scan s JOIN book b ON b.id=s.book_id WHERE s.path=?", (b["path"],))
            return self._from_path(b["path"], old)

    def _from_path(self, path, old):
        """old＝已經是書架上哪一本：檔案改過也還是它。"""
        try:
            stamp = _stamp(path)
            part = None if old and old["file_stamp"] == stamp and self._file(old["id"]).exists() else self._copy(path)
        except OSError as e:
            raise NotFound(tr("讀不到這本書的檔案。硬碟或 NAS 沒有開的話，開了再試一次。")) from e
        key = old["source_key"] if old else _sha(part)
        out = self._store(old["source"] if old else "file", key, None, None, None, stamp, part, os.path.splitext(os.path.basename(path))[0])
        self.folder.link(path, out["id"])
        return out

    def add_file(self, stream, length, name=""):
        part = self._part()
        digest = hashlib.sha256()
        try:
            with open(part, "wb") as f:
                left = length
                while left:
                    chunk = stream.read(min(COPY_CHUNK, left))
                    if not chunk:
                        raise BadEpub(tr("檔案沒有傳完，請再試一次。"))
                    digest.update(chunk)
                    f.write(chunk)
                    left -= len(chunk)
        except BaseException:
            _remove(part)
            raise
        stem = os.path.splitext(name)[0]
        with self._lock:
            return self._store("file", digest.hexdigest(), None, None, None, "", part, stem)

    def _store(self, source, key, calibre_id, title, author, stamp, part, fallback=""):
        """part＝剛抄好的檔（None＝沿用原本那份）。檔案沒問題才寫資料庫。"""
        try:
            info = turned = None
            if part and os.path.dirname(part) != str(self.files):  # 等鎖的時候書搬到別的磁碟了，換名字不能跨磁碟
                stale, part = part, self._copy(part)
                _remove(stale)
            if part:
                with Epub(part) as e:
                    info = e.info(self.packs.guess)
                    title = title or e.title or fallback or tr("沒有書名")
                    author = e.author if author is None else author
            with self.db.tx():
                old = self.db.one("SELECT id FROM book WHERE source=? AND source_key=?", (source, key))
                if old:
                    book_id = old["id"]
                    self.db.run("UPDATE book SET calibre_id=?, title=COALESCE(?,title), author=COALESCE(?,author) WHERE id=?", (calibre_id, title, author, book_id))
                else:
                    book_id = self.db.run("INSERT INTO book(source,source_key,calibre_id,title,author,added_at) VALUES(?,?,?,?,?,?)",
                                          (source, key, calibre_id, title, author or "", time.time()))
                self._shelve(book_id)
                if part:
                    try:
                        os.replace(part, self._file(book_id))
                    except PermissionError:
                        # Windows：舊的那份正在被讀，換不掉。先用舊的，stamp 不更新，下次開書會再試
                        if not self._file(book_id).exists():
                            raise
                    else:
                        self.db.run("UPDATE book SET file_stamp=? WHERE id=?", (stamp, book_id))
                        turned = self._learn(book_id, info) and old
                        self._forget_cover(book_id)
            self.check(book_id)   # 沿用原本那份檔的
            if turned:
                self.seen(True)
            self.arrived(book_id)
            return self.public(book_id)
        finally:
            if part:
                _remove(part)

    def _shelve(self, book_id):
        """放上這個人的書架；本來就在的，什麼時候加的不變。"""
        self.db.run("INSERT INTO person_book(person,book_id,on_shelf,added_at) VALUES(me(),?,1,?) ON CONFLICT(person,book_id) DO UPDATE SET"
                    " added_at=CASE on_shelf WHEN 1 THEN added_at ELSE excluded.added_at END, on_shelf=1, removed_at=NULL", (book_id, time.time()))

    def _part(self):
        fd, path = tempfile.mkstemp(suffix=".part", dir=self.files)
        os.close(fd)
        return path

    def _copy(self, src):
        part = self._part()
        try:
            with open(src, "rb") as a, open(part, "wb") as b:
                shutil.copyfileobj(a, b, COPY_CHUNK)
            return part
        except BaseException:
            _remove(part)
            raise

    def remove(self, book_id):
        """放進回收桶：書檔留 30 天。位置、書籤、改寫一直都留著，書檔刪了以後再加回來也會接上。"""
        self.get(book_id)
        with self._lock:
            self.db.run("UPDATE person_book SET on_shelf=0, removed_at=? WHERE person=me() AND book_id=? AND on_shelf=1", (time.time(), book_id))
        self._purge()

    def removed(self):
        """回收桶：最近移除的在前。until＝書檔什麼時候刪掉。"""
        self._purge()
        return [{"id": r["id"], "title": r["title"], "author": r["author"], "source": r["source"], "until": r["removed_at"] + KEEP_S}
                for r in self.db.all("SELECT * FROM my_book WHERE on_shelf=0 AND removed_at IS NOT NULL ORDER BY removed_at DESC, id DESC")]

    def restore(self, book_id):
        r = self.get(book_id)
        with self._lock:
            if not r["on_shelf"] and not self._file(book_id).exists():
                self._refresh(r)  # 書檔已經刪了，書庫裡還有就再抄一份
                if not self._file(book_id).exists():
                    raise NotFound(tr("這本書的檔案已經刪掉了，再加入一次就會接回原本的位置。"))
            self.db.run("UPDATE person_book SET on_shelf=1, removed_at=NULL WHERE person=me() AND book_id=?", (book_id,))
            self.check(book_id)
        return self.public(book_id)

    def purge(self):
        """清空自己的回收桶。"""
        self._purge(0, who.me())

    def _purge(self, keep_s=KEEP_S, person=None):
        """放滿時間的清掉。書檔全家共用：還在別人的書架上、別人的回收桶裡，就先留著。"""
        with self._lock:
            for r in self.db.all("SELECT person, book_id FROM person_book WHERE on_shelf=0 AND removed_at<=? AND ? IN (person, 0)", (time.time() - keep_s, person or 0)):
                number = r["book_id"]
                if not self.db.one("SELECT 1 FROM person_book WHERE book_id=? AND person<>? AND (on_shelf=1 OR removed_at IS NOT NULL)", (number, r["person"])):
                    _remove(self._file(number))
                    if self._file(number).exists():  # Windows：正在被讀，刪不掉，下次再說
                        continue
                    self._forget_cover(number)
                    self.db.run("UPDATE book SET file_stamp='' WHERE id=?", (number,))
                self.db.run("UPDATE person_book SET removed_at=NULL WHERE person=? AND book_id=?", (r["person"], number))

    # ---- 讀 ----
    def _file(self, book_id):
        return self.files / f"{book_id}.epub"

    def open(self, book_id):
        """要開始讀了：Calibre 那邊換過檔就重抄，書庫連不上就用手上這份。"""
        r = self.get(book_id)
        if r["removed_at"]:  # 從主畫面圖示、單詞本打開回收桶裡的書：要讀它，就放回書架
            self.restore(book_id)
        if r["source"] == "calibre" or self.folder.path_of(book_id):
            try:
                cal.with_timeout(who.carry(lambda: self._refresh(r)), cal.FILE_WAIT_S)
            except (cal.LibraryError, NotFound, BadEpub, OSError):
                pass
        if not self._file(book_id).exists():
            raise NotFound(tr("這本書的檔案不在了。書庫的硬碟或 NAS 沒有開的話，開了再試一次。"))
        self.check(book_id)   # 背景還沒輪到它：打開之前先看，才不會讀到一半換語言
        self.db.run("UPDATE person_book SET read_at=? WHERE person=me() AND book_id=?", (time.time(), book_id))
        return self.public(book_id)

    def last(self):
        """最近讀的那一本文字書；沒有是 None。複習的文字跟著它用的設定檔。"""
        for r in self.db.all("SELECT id, info FROM my_book WHERE read_at IS NOT NULL ORDER BY read_at DESC"):
            if json.loads(r["info"] or "{}").get("kind", "text") == "text":
                return r["id"]
        return None

    def _refresh(self, r):
        if r["source"] != "calibre":
            path = self.folder.path_of(r["id"])
            if path:
                with self._lock:
                    self._from_path(path, r)
            return
        for b in self.calibre.books(self.library).values():
            if self._key(b) == r["source_key"]:
                self.add_calibre(b["id"])
                return

    def file(self, book_id):
        self.get(book_id)
        p = self._file(book_id)
        if not p.exists():
            raise NotFound(tr("這本書的檔案不在了。"))
        return p

    # ---- 每本書的狀態 ----
    def state(self, book_id):
        self.get(book_id)
        return {r["key"]: json.loads(r["value"]) for r in self.db.all("SELECT key, value FROM my_state WHERE book_id=?", (book_id,))}

    def set_state(self, book_id, changes):
        self.get(book_id)
        with self.db.tx():
            self._put(book_id, changes)

    def _put(self, book_id, changes):
        for k, v in changes.items():
            table, mine, key = ("book_state", "", "book_id,key") if k in SHARED else ("person_state", "person=me() AND ", "person,book_id,key")
            if v is None:
                self.db.run(f"DELETE FROM {table} WHERE {mine}book_id=? AND key=?", (book_id, k))
            else:
                self.db.run(f"INSERT INTO {table} VALUES({'' if k in SHARED else 'me(),'}?,?,?,?) ON CONFLICT({key}) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                            (book_id, k, dumps(v), time.time()))

    def set_bookmark(self, book_id, mark, data):
        """書籤逐筆改，不整包蓋掉：同一本書可能開在兩個分頁。data＝None 刪除。"""
        self.get(book_id)
        with self.db.tx():
            marks = self.state(book_id).get("bookmarks", {})
            if data is None:
                marks.pop(mark, None)
            else:
                marks[mark] = data
            self._put(book_id, {"bookmarks": marks})

    # ---- 封面 ----
    def _forget_cover(self, book_id):
        for p in self.covers.glob(f"b{book_id}.*"):
            p.unlink(missing_ok=True)

    def cover(self, book_id):
        def make():
            with Epub(self.file(book_id)) as e:
                return e.cover()
        return self._thumb(self.covers / f"b{book_id}.jpg", make)

    # 放到 iPad 主畫面時的圖示。系統去拿圖時不一定帶配對的 cookie，所以網址裡放一段猜不到的字，不另外認裝置
    def icon_sign(self, book_id):
        key = self.covers / "icon.key"
        try:
            secret = key.read_bytes()
        except FileNotFoundError:
            secret = os.urandom(32)
            key.write_bytes(secret)
        return hmac.new(secret, str(int(book_id)).encode(), hashlib.sha256).hexdigest()[:24]

    def icon(self, book_id, sign):
        """正方形的封面：整張封面放中間，兩側用同一張放大、模糊、壓暗墊著，書名才不會被裁掉。"""
        if not hmac.compare_digest(sign, self.icon_sign(book_id)):
            raise NotFound(tr("沒有這個圖示。"))
        out = self.covers / f"b{book_id}.icon.png"
        cover = self.cover(book_id)
        if out.exists() and out.stat().st_mtime_ns >= cover.stat().st_mtime_ns:
            return out
        from PIL import Image, ImageEnhance, ImageFilter, ImageOps
        with Image.open(cover) as im:
            im = im.convert("RGB")
            back = ImageEnhance.Brightness(ImageOps.fit(im, (ICON, ICON)).filter(ImageFilter.GaussianBlur(ICON / 12))).enhance(0.6)
            front = ImageOps.contain(im, (ICON, ICON), Image.Resampling.LANCZOS)
        back.paste(front, ((ICON - front.width) // 2, (ICON - front.height) // 2))
        fd, tmp = tempfile.mkstemp(suffix=".part", dir=out.parent)
        with os.fdopen(fd, "wb") as f:
            back.save(f, "PNG")
        os.replace(tmp, out)
        return out

    def folder_cover(self, number):
        b = self.folder.books(self.settings.get("folder_path")).get(number)
        if not b:
            raise NotFound(tr("沒有封面。"))
        stem = f"f{number}"
        out = self.covers / f"{stem}_{b['modified']}.jpg"
        if not out.exists():
            for old in self.covers.glob(f"{stem}_*"):
                old.unlink(missing_ok=True)

        def make():
            with Epub(b["path"]) as e:
                return e.cover()
        return self._thumb(out, make)

    def calibre_cover(self, calibre_id):
        if calibre_id >= ID_FROM:
            return self.folder_cover(calibre_id)
        b = self.calibre.books(self.library).get(calibre_id)
        if not b or not b["has_cover"]:
            raise NotFound(tr("沒有封面。"))
        # 檔名帶修改時間：在 Calibre 換了封面就自動重做。換過的舊檔在這裡順手清掉
        stem = "c" + hashlib.sha256(self._key(b).encode()).hexdigest()[:16]
        out = self.covers / f"{stem}_{b['modified']}.jpg"
        if not out.exists():
            for old in self.covers.glob(f"{stem}_*"):
                old.unlink(missing_ok=True)

        def make():
            try:
                with open(self.calibre.cover_of(self.library, b), "rb") as f:
                    return f.read()
            except OSError:
                raise NotFound(tr("讀不到封面。")) from None
        return self._thumb(out, make)

    def _thumb(self, out, make):
        if out.exists():
            return out
        raw = make()
        if not raw:
            raise NotFound(tr("沒有封面。"))
        from PIL import Image  # 要用才載入，啟動快一點
        try:
            with Image.open(io.BytesIO(raw)) as im:
                im.draft("RGB", COVER_SIZE)
                im = im.convert("RGB")
                im.thumbnail(COVER_SIZE)
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=85)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
            raise NotFound(tr("封面圖讀不出來。")) from e
        fd, tmp = tempfile.mkstemp(suffix=".part", dir=out.parent)
        with os.fdopen(fd, "wb") as f:
            f.write(buf.getvalue())
        try:
            os.replace(tmp, out)
        except PermissionError:  # 兩個請求同時做同一張，另一個先放好了
            _remove(tmp)
        return out


def _stamp(path):
    st = os.stat(path)
    return f"{st.st_size}-{st.st_mtime_ns}"


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _remove(path):
    try:
        os.unlink(path)
    except OSError:
        pass
