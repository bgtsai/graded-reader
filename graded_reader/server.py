"""本機伺服器。只聽 127.0.0.1，並擋掉別的網站與改過 DNS 的網址（DNS rebinding）。"""
import html
import http.cookies
import http.server
import json
import os
import platform
import re
import queue
import socket
import socketserver
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse

from . import nas as nas_
from . import __released__, __version__, export, nas, newbook, pick, prompts, segment, setfile, study, vault, who
from .books import Books, NotFound
from .bring import BadBring, Bring, done, swap_in
from .calibre import LibraryError, find_libraries
from .carry import Carry
from .db import SETTING_MIGRATIONS, Database
from .dictionary import Dictionary
from .download import ITEMS, DownloadError, Downloader
from .engine import Engine, sha256_of, EASY_MB, KEEP_MB
from .epub import BadEpub
from .events import Hub
from .folder import ID_FROM
from .getpack import ZIP_MAX, BadZip, GetPack, fetch, found
from .grade import Grades
from .hand import BadHost, Hand
from .helpers import BadHelper, Helper, Helpers, WAIT_S, end_of
from .join import Join
from .journal import Journal

from .lan import ALLOW, COOKIE, COOKIE_S, OPEN, OWN, Lan, near
from .notice import Notice
from .packs import Packs, mixed, system_native, translated
from .paths import DB, dict_path, resource_dir
from .place import SETTINGS, Place, PlaceError
from .names import BadName, Names
from .people import BadPerson, People
from .prep import BadChoice, Prep
from .prompts import SENSE, SENTENCE, STORY, WHY, BadPrompt, Prompts
from .rewrite import BadPlan, NotReady, Rewriter, Superseded, seen_by
from .settings import SIDES, SPEC, BadSetting, Settings, check
from .llm import ModelError, Numbered
from .remote import models
from .review import WAYS, Review
from .sources import CURRENCIES, BadSource, Sources
from .story import BadStory, Stories
from .text import tr, use
from .update import BadUpdate, Updater
from .wordlist import BadList, WordLists
from .sentences import Sentences
from .words import TEXT_MAX, WORD_MAX, BadWord, Words

DEFAULT_PORT = 43117
PORT_TRIES = 20
MAX_JSON = 8 << 20
MAX_EPUB = 1 << 30

# 不用 mimetypes：Windows 會去讀登錄檔，.js 常被別的程式改成 text/plain，module script 就載不進來
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".json": "application/json; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
         ".zip": "application/zip", ".ico": "image/x-icon", ".woff2": "font/woff2", ".epub": "application/epub+zip"}
STATIC = {"ui": "ui", "web": "web", "old": "web-old"}  # 網址第一段 → 程式資料夾裡的位置


MINE = re.compile(r"/(?:api/books|api/reader/book|api/shelf)/(\d{1,18})(?=/|$)")   # 網址裡有書號的：要是自己書架（或回收桶）裡的，別人在讀什麼看不到


class HttpError(Exception):
    def __init__(self, status, message, code="error"):
        super().__init__(message)
        self.status, self.code = status, code


class App:
    """程式的全部狀態；伺服器只負責把網址對到這裡。"""
    def __init__(self, folder, dictionary=None, program=None, nas=False):
        """nas＝跑在沒有螢幕的主機上（nas.py）。"""
        self.nas = nas
        self.folder, self._closed, self._told_error = folder, False, ""
        folder.mkdir(parents=True, exist_ok=True)
        self.journal = Journal(folder, f"graded-reader {__version__}（{__released__}）　{platform.platform()}")
        self.run, self.restart = os.urandom(4).hex(), None  # restart()：整個重開（__main__.py 接上），沒有接就是 None
        self.place = Place(folder, program)
        self.place.app = self
        brought = swap_in(self.place.data, folder)   # 別台電腦搬來的，重開時換上（bring.py）
        self.db = Database(self.place.data / DB)
        self.base = Database(folder / SETTINGS, SETTING_MIGRATIONS)
        self.settings = Settings(self.base)
        self.settings.split(self.db)
        self.settings.renew()
        if brought is not None:
            self.settings.update(brought)
            done(self.place.data)
        self.packs = Packs(self.settings, folder / "packs")
        self.get_pack = GetPack(folder / "packs", folder)
        if not self.settings.get("setup_done") and not self.settings.has("native"):  # 第一次使用：跟作業系統一樣的語言。已經在用的人不動
            native = system_native(self.packs.natives)
            if native:
                self.settings.update({"native": native})
        use(self.packs.words)
        self.place.follow(self.base, self.settings)
        self.books = Books(self.db, self.settings, self.place.data, self.packs)
        self.books.layer()
        if not self.settings.has("languages") and self.settings.get("setup_done"):  # 以前沒有勾選這回事：英文、書架上的書、自己裝的都算
            shelf = [r["pack"]["code"] for r in self.books.shelf() if r["pack"]]
            self.settings.update({"languages": self.packs.choose(["en", *shelf, *self.packs.mine])})
        self.books.seed_everyone()
        self.dict, self.dict_error = None, ""
        try:
            self.dict = Dictionary(dictionary or dict_path())
        except Exception as e:  # noqa: BLE001 — 沒有詞典照樣能看書，原因留在狀態裡
            self.dict_error = tr("詞典打不開：{0}", e)
            print(self.dict_error, file=sys.stderr)
        self.pick, self.can_pick = pick.pick, not nas and pick.available()
        self.hub = Hub()
        self.notice = Notice(self.hub, self.settings)
        self.download = Downloader(nas_.model_home(self.place.data) if nas else self.place.models, self._download_changed, self._downloaded)
        self.carry = Carry(self)
        self.update = Updater(self, program)
        self.rewriter = self.helpers = self.hand = None
        self.join, self.bring = Join(self), Bring(self)
        if nas:
            vault.keep_in(folder / "key")
            if nas_.llama() and self.settings.get("llama_path") != nas_.llama():
                self.settings.update({"llama_path": nas_.llama()})
        self.local = self.engine = Engine(self.settings, self.journal, self._engine_changed, none=tr("還沒有電腦來幫忙，也沒有設定外部 API。") if nas else "")  # engine＝現在用的那一個來源
        self.sources = Sources(self.db, self.journal, lambda person: self.permits_changed())
        self.engine = self.sources.remote(self.settings.get("source"), self._engine_changed) or self.local
        self.journal.note(f"顯示卡 {'、'.join(self.local.gpu.names()) or '讀不到'}　驅動 {self.local.gpu.driver or '?'}")
        self.prompts = Prompts(self.settings)
        self.words = Words(self.db, self.dict, self.hub, self.prompts, self.packs)
        self.words.pair_of = self.books.pair
        self.words.review = self.review = Review(self.db, self.settings, self.words)
        self.rewriter = Rewriter(self.db, self.settings, self.engine, self.hub, self.dict, self.prompts, self.books.pair)
        self.words.saved = self.saved = Sentences(self.db, self.words, self.packs, self.rewriter.store)
        self.story = Stories(self.db, self.settings, self.words, self.review, self.books, self.prompts, self.dict, self.hub)
        self.story.rewriter = self.rewriter
        self.review.stories = self.story
        self.lists = WordLists(self.db, self.words, self.review, self.packs)
        self.rewriter.idle_job, self.rewriter.may = self._idle, self.may_use
        self.rewriter.on_chinese = self.words.keep
        self.prep = self.rewriter.prep = Prep(self.db, self.settings, self.books, self.rewriter, self.hub)
        self.names = self.rewriter.names = self.words.names = Names(self.db, self.books, self.dict, self.hub)
        self.names.rewriter, self.names.prep = self.rewriter, self.prep
        self.prep.start()
        self.names.start()
        self.grades = Grades(self.db, self.books, self.dict, self.hub)
        self.books.grade, self.grades.told = self.grades.of, self.prep.changed
        self.books.seen = self._seen
        self.books.arrived = lambda book_id: setfile.arrived(self, book_id)
        self.prep.changed()
        self.grades.start()
        self.books.start()
        self.lan = Lan(self, lambda port: Server(("0.0.0.0", port), type("LanHandler", (Handler,), {"app": self, "lan": True})))
        self.people = People(self.db, self._people_changed)
        self.helpers, self.hand = Helpers(self), Hand(self)

    # ---- 誰可以用哪個模型 ----
    def why_not(self, engine, person):
        """這個人為什麼不能用這個模型；空的＝可以。主人自己一定可以。"""
        if isinstance(engine, Helper):
            return "" if engine.share or engine.person == person else tr("那台電腦只給它的主人用。")
        if engine.outside:
            return self.sources.why_not(engine.id, person)
        return "" if person == who.FIRST or self.settings.get("share_model") else tr("主機的模型現在只給它的主人用。")

    def may_use(self, engine, person):
        return not self.why_not(engine, person)

    def permits_changed(self):
        """誰可以用變了。"""
        if self._closed or not self.rewriter:
            return
        self._tell_engine()
        self.rewriter.wake()
        self.prep.changed()

    def _tell_engine(self):
        """每個人能用的不一樣，各自說各自的。"""
        for person in self.hub.people():
            self.hub.send("engine", person=person, **self.engine_now(person))

    def engine_now(self, person=None):
        """這個人現在能不能用模型（給頁面看的）。這台的沒開、但有別台在幫忙，也算能用。run＝能不能啟動、暫停這台的（只有主人）；closed＝不是停著，是沒有給他用。"""
        person = person or who.me()
        why = self.why_not(self.engine, person)
        own = {"state": "stopped", "message": why, "model": "", "source": 0, "closed": True} if why else self.engine.snapshot()
        own["run"] = person == who.FIRST
        helpers = [h.snapshot() for h in self.helpers.all() if self.may_use(h, person)] if self.helpers else []
        if own["state"] != "ready" and any(h["state"] == "ready" for h in helpers):
            out = {**own, "state": "ready", "message": tr("用別台電腦的模型：{0}", tr("、").join(h["name"] for h in helpers if h["state"] == "ready")), "own": own["state"], "helpers": helpers}
            if self.rewriter and self.rewriter.costs(person):   # 他自己的電腦接的外部 API：頁面照外部 API 那樣問，-1＝價格只有那台電腦知道
                out.update(source=-1, model=next(h["model"] for h in helpers if h["outside"]))
            return out
        return {**own, "helpers": helpers}

    def _people_changed(self):
        self.lan.people_changed()
        self.prep.changed()

    def helpers_changed(self):
        """來幫忙的電腦多了、少了、好了、停了。"""
        if self._closed:
            return
        self.permits_changed()

    def _seen(self, turned):
        """書架上有一本用內文核對過語言了，在等它的可以開始；turned＝語言變了，開著的書架也要跟著變。"""
        self.prep.changed()
        self.names.changed()
        if turned:
            self.grades.changed()
            self.hub.send("packs", what="books")

    def _idle(self, engine, people):
        """模型閒著時找一件事。外部 API 要錢，沒有人在等的事都不做，只有短文在使用者打開〔先寫好〕之後才寫；它自己開一條去寫，不佔這裡。people＝可以用這個模型的人。"""
        if isinstance(engine, Helper) and engine.outside:
            return None   # 自己的電腦替他接的外部 API：沒有人在等的事不做
        if engine.outside:
            return self.story.ahead_outside(people)
        # 選的是外部 API、別台來幫忙的：短文照〔先寫好〕的設定走 API，這裡不搶著寫
        return self.words.idle_job(engine.model, people) or (None if self.rewriter.engine.outside else self.story.idle_job(engine.model, people))

    def use_source(self, number):
        """換模型來源：0＝這台電腦的。換到外部 API 時把顯示卡還給別的程式。"""
        new = self.sources.remote(number, self._engine_changed) or self.local
        self.settings.update({"source": new.id if new.outside else 0})
        old, self.engine = self.engine, new
        self.rewriter.use(new)
        if old is not new:
            old.stop()
        self.start_engine()
        self.prep.changed()

    def start_engine(self):
        self.join.held = False
        if not self.engine.outside:
            self.notice.engine_started()
        if self.rewriter:
            self.rewriter.forgive()
        self.engine.start()
        self._download_changed()

    def first_start(self):
        """開程式時載入模型。上次開著模型卻沒有正常結束的話，先不載入，讓使用者決定。"""
        if self.join.on and not self.hand.on and not self.engine.outside:
            self.join.held = True
            return self.engine.hold(tr("書在主機那邊，這台也沒有在幫忙，所以沒有載入模型。"), "paused")
        last = self.journal.last
        if not last or not last["model"] or self.engine.outside:
            return self.start_engine()
        prep = self.settings.get("prep")
        if prep:
            self.set_prep(False)
        self.engine.hold(tr("上次沒有正常結束{0}，", tr("（電腦重新開過機）") if last['rebooted'] else '') + (tr("停在「{0}」", last['step']) if last["step"] else tr("當時模型閒著"))
                         + tr("。這次先不載入模型{0}。沒問題的話再啟動模型。", tr("，背景處理也先關掉") if prep else ''))
        return None

    def set_prep(self, on):
        self.settings.update({"prep": on})
        self.prep.changed()

    def _download_changed(self):
        d = self.download.snapshot()
        self.hub.send("download", **d)
        if d["state"] == "error" and d["message"] != self._told_error:
            self.notice.say(d["message"])
        self._told_error = d["message"] if d["state"] == "error" else ""
        self.engine.say_none(*([tr("模型下載中，{0}%", 100 * d['done'] // max(1, d['total']))] if self.download.busy else []))

    def _downloaded(self, paths):
        self.settings.update(paths)
        if self.engine.outside:
            return
        self.notice.say(tr("模型下載好了，正在載入。"))
        self.start_engine()

    def _engine_changed(self):
        self._tell_engine()
        self.notice.engine(self.engine.state, self.engine.message)
        if self.rewriter:
            self.rewriter.wake()
            if self.rewriter.prep:
                self.rewriter.prep.changed()
        if self.engine is self.local and self.engine.ready and not self.db.one("SELECT 1 FROM model WHERE id=?", (self.engine.model,)):
            # 7 GB 要讀一分鐘左右，等模型載好才算，不跟載入搶硬碟
            threading.Thread(target=self._hash_model, args=(self.engine.model, self.settings.get("model_path")), daemon=True).start()

    def _hash_model(self, name, path):
        try:
            self.db.run("INSERT OR IGNORE INTO model VALUES(?,?)", (name, sha256_of(path)))
        except Exception as e:  # noqa: BLE001 — 只是紀錄用，算不出來不影響改寫
            print(f"算不出模型的雜湊：{e}", file=sys.stderr)

    def close(self):
        self._closed, closed = True, self._closed
        if closed:  # 關機時會先收一次
            return
        self.journal.leaving()
        self.join.stop()
        self.hand.close()
        self.helpers.close()
        self.lan.stop()
        self.hub.close()
        self.download.stop()
        self.carry.stop()
        self.update.close()
        self.place.stop()
        self.books.close()
        self.grades.close()
        self.names.close()
        self.prep.close()
        self.rewriter.close()
        self.engine.stop()
        self.db.close()
        self.base.close()
        self.place.close()
        if self.dict:
            self.dict.close()
        self.journal.close()


ROUTES = []


def route(method, pattern):
    def wrap(fn):
        ROUTES.append((method, re.compile(pattern), fn))
        return fn
    return wrap


@route("GET", r"/api/status")
def status(app, req):
    return {"here": req.admin, "nas": app.nas, "run": app.run, "version": __version__, "released": __released__, "can_pick": app.can_pick, "data_version": app.db.version, "dictionary": app.dict is not None, "dictionary_error": app.dict_error}


@route("GET", r"/api/settings")
def get_settings(app, req):
    return {"values": values_for(app, req), "spec": SPEC, "here": req.admin, "nas": app.nas, "last": app.books.last()}


@route("PUT", r"/api/settings")
def put_settings(app, req):
    if not req.admin:
        return {"values": device_settings(app, req.device, req.json_object())}
    # Windows 的「複製路徑」前後有引號
    d = {k: v.strip().strip('"').strip() if k.endswith("_path") and isinstance(v, str) else v for k, v in req.json_object().items()}
    fits(app, d)
    d = merged(d, values_for(app, req))
    mine = {k: d.pop(k) for k in list(d) if req.device and k in OWN}
    for k, v in mine.items():
        check(k, v)
    if "native" in d or "languages" in d:
        d["languages"] = list(dict.fromkeys([*d.get("languages", app.packs.chosen), d.get("native", app.packs.native.code)]))
    if d.keys() & {"helping", "follow_host", "brought", "books_waiting"}:
        raise BadSetting(tr("這個不能這樣改。"))
    app.settings.update(d)
    if mine:
        app.lan.put(req.device, mine)
    use(app.packs.words)
    if "languages" in d:
        app.hub.send("packs")
    elif d.keys() & {"levels", "versions", "alone"}:
        app.hub.send("packs", what="levels")
    app.rewriter.wake()  # 要備幾頁可能變了
    if "share_model" in d:
        app.permits_changed()
    app.prep.changed()
    return {"values": values_for(app, req)}


def values_for(app, req):
    """這個頁面看得到的設定。沒有螢幕的主機上，管理者的裝置也各記各的排版，其他跟坐在電腦前一樣。"""
    if not req.admin:
        return app.lan.settings(req.device)
    return own_values(app.lan.settings(req.device, True) if req.device else app.settings.all())


def own_values(values):
    """給自己電腦上的頁面看的：連主機用的通行碼不給。"""
    return {**{k: v for k, v in values.items() if k != "brought"}, "helping": {k: v for k, v in values["helping"].items() if k != "sealed"}}


def merged(d, now):
    """每種語言各記各的設定只送改到的那幾種，其他語言的留著。"""
    return {**d, **{k: {**now[k], **check(k, d[k])} for k in ("levels", "sides", "versions", "alone") if k in d}}


def two_ok(pair, two, blank=("",)):
    """一本書看哪兩份，寫得對不對。"""
    return isinstance(two, list) and len(two) == 2 and all(x in blank[:2 - i] or i == 1 and len(blank) == 2 and x == "-" or pair.can(x) for i, x in enumerate(two))


def alone_ok(pair, code):
    """單頁看哪一份，寫得對不對。"""
    return code in ("original", "*") or pair.can(code)


def sides_ok(two):
    return isinstance(two, list) and len(two) == 2 and all(isinstance(x, str) and x in SIDES for x in two) and two[0] != two[1]


def fits(app, d):
    """母語、各語言的難度要對得到語言包。"""
    if "native" in d and d["native"] not in app.packs.natives:
        raise BadSetting(tr("沒有這種母語。"))
    if any(c not in app.packs.all for c in (check("languages", d["languages"]) if "languages" in d else [])):
        raise BadSetting(tr("沒有這種語言。"))
    for code, level in (check("levels", d["levels"]) if "levels" in d else {}).items():
        if code in app.packs.books and level not in app.packs.books[code].levels:
            raise BadSetting(tr("沒有這個難度。"))
    for code, two in (check("versions", d["versions"]) if "versions" in d else {}).items():
        if code not in app.packs.books or not two_ok(app.packs.pair(code), two):
            raise BadSetting(tr("沒有這個難度。"))
    for two in (check("sides", d["sides"]) if "sides" in d else {}).values():
        if not sides_ok(two):
            raise BadSetting(tr("左右兩邊不對。"))
    for code, one in (check("alone", d["alone"]) if "alone" in d else {}).items():
        if code not in app.packs.books or not alone_ok(app.packs.pair(code), one):
            raise BadSetting(tr("沒有這個難度。"))


def device_settings(app, device, d):
    """其他裝置改設定：閱讀器排版這些記在那台自己的份，共用的改主要那份，其他的不行。"""
    bad, mine, shared = app.lan.split(d)
    if bad:
        raise HttpError(403, tr("這個設定要在電腦上改。"), "forbidden")
    for k in mine:
        check(k, d[k])
    fits(app, d)
    d = merged(d, app.lan.settings(device))
    if shared:
        app.settings.update({k: d[k] for k in shared})
        if "levels" in shared:
            app.hub.send("packs", what="levels")
        app.rewriter.wake()
        app.prep.changed()
    app.lan.put(device, {k: d[k] for k in mine})
    return app.lan.settings(device)


@route("POST", r"/api/settings/reset")
def reset_settings(app, req):
    keys = req.json_object().get("keys")
    if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
        raise HttpError(400, tr("keys 要是設定名稱的清單"))
    if not req.admin:
        bad, mine, shared = app.lan.split(keys)
        if bad:
            raise HttpError(403, tr("這個設定要在電腦上改。"), "forbidden")
        app.lan.reset(req.device, mine)
        app.settings.reset(shared)
    else:
        mine = [k for k in keys if req.device and k in OWN]
        if mine:
            app.lan.reset(req.device, mine)
        app.settings.reset([k for k in keys if k not in ("helping", "follow_host", "brought", "books_waiting") and k not in mine])
    app.rewriter.wake()
    app.prep.changed()
    return {"values": values_for(app, req)}


@route("POST", r"/api/pick/(library|folder|model|llama|download|data)")
def pick_path(app, req, kind):
    return {"path": app.pick(kind, str(app.place.data) if kind == "data" else app.settings.get(kind + "_path"))}


# ---- 資料放在哪裡。只有在電腦上能看、能改（lan.py 沒有列） ----
@route("GET", r"/api/update")
def update_info(app, req):
    return app.update.snapshot()


@route("POST", r"/api/update/(check|start|stop)")
def update_do(app, req, what):
    getattr(app.update, what)()
    return app.update.snapshot()


@route("GET", r"/api/place")
def place_info(app, req):
    return app.place.info()


@route("POST", r"/api/place/(look|move|use|stop)")
def place_do(app, req, what):
    """look 只看會怎樣；move 搬過去（over＝那裡原本的改名留著）；use 改用那裡的那一份。"""
    if what == "stop":
        app.place.stop()
        return app.place.snapshot()
    d = req.json_object()
    path = d.get("path", "")
    if not isinstance(path, str):
        raise HttpError(400, tr("path 要是文字"))
    path = path.strip().strip('"').strip()
    if what == "look":
        return app.place.look(path)
    if what == "use":
        return {"restarting": app.place.adopt(path)}
    app.place.start(path, d.get("over") is True)
    return app.place.snapshot()


@route("POST", r"/api/carry/(look|move|stop)")
def carry_do(app, req, what):
    """模型一起搬。look 只看要搬什麼；move 搬過去，新下載的也改放那裡。folder 空的＝預設位置。"""
    if what == "stop":
        app.carry.stop()
        return app.carry.snapshot()
    folder = req.json_object().get("folder", "")
    if not isinstance(folder, str):
        raise HttpError(400, tr("folder 要是文字"))
    folder = folder.strip().strip('"').strip()
    if what == "look":
        return app.carry.look(folder)
    app.carry.start(folder)
    return app.carry.snapshot()


@route("GET", r"/api/calibre/libraries")
def libraries(app, req):
    calibre, plain = nas.folders() if app.nas else (find_libraries(), [])
    return {"found": calibre, "folders": plain, "current": app.settings.get("library_path")}


@route("GET", r"/api/calibre/books")
def calibre_books(app, req):
    """全部書籍：Calibre 書庫與一般資料夾放在一起。其中一個讀不到時，另一個照列，wrong 寫原因；都沒有才整個失敗。"""
    out = app.books.all_books()
    app.grades.changed()  # 可能剛換了書庫
    return out


@route("GET", r"/api/calibre/books/(\d+)/cover")
def calibre_cover(app, req, calibre_id):
    return req.file(app.books.calibre_cover(int(calibre_id)), cache=True)


@route("GET", r"/api/shelf")
def shelf(app, req):
    return {"books": app.books.shelf(req.device)}


@route("POST", r"/api/shelf")
def shelf_add(app, req):
    cid = req.json_object().get("calibre_id")
    if isinstance(cid, bool) or not isinstance(cid, int):
        raise HttpError(400, tr("少了 calibre_id"))
    out = app.books.add_folder(cid) if cid >= ID_FROM else app.books.add_calibre(cid)
    app.prep.changed()
    app.grades.changed()
    app.names.changed()
    return out


@route("POST", r"/api/shelf/file")
def shelf_file(app, req):
    n = req.length(MAX_EPUB)
    book = app.books.add_file(req.rfile, n, urllib.parse.unquote(req.headers.get("X-Filename", "")))
    req.body_read = True
    app.prep.changed()
    app.grades.changed()
    app.names.changed()
    return book


@route("GET", r"/api/shelf/removed")
def shelf_removed(app, req):
    return {"books": app.books.removed()}


@route("DELETE", r"/api/shelf/removed")
def shelf_purge(app, req):
    app.books.purge()
    return {}


@route("POST", r"/api/shelf/(\d+)/restore")
def shelf_restore(app, req, book_id):
    out = app.books.restore(int(book_id))
    app.prep.changed()
    return out


@route("DELETE", r"/api/shelf/(\d+)")
def shelf_remove(app, req, book_id):
    app.books.remove(int(book_id))
    app.prep.changed()
    return {}


@route("GET", r"/api/books/(\d+)")
def book(app, req, book_id):
    return {**app.books.public(int(book_id)), "state": app.books.state(int(book_id))}


@route("POST", r"/api/books/(\d+)/open")
def book_open(app, req, book_id):
    out = {**app.books.open(int(book_id)), "state": {**app.books.state(int(book_id)), **app.books._on(int(book_id), req.device)}, "grade": app.books.grade_of(app.books.get(int(book_id)))}
    app.prep.changed()
    return out


@route("PUT", r"/api/books/(\d+)/state")
def book_state(app, req, book_id):
    d = req.json_object()
    for k in ("prep", "prep_hold", "prep_first"):
        d.pop(k, None)  # 要不要準備走下面那個網址，外部 API 要錢，不能從別的地方改
    if "lang" in d and d["lang"] is not None and d["lang"] not in app.packs.books:
        raise HttpError(400, tr("沒有這種語言。"))
    if "lang" in d:  # 先換語言，級數才照新的檢查
        app.books.speak(int(book_id), d.pop("lang"))
        app.prep.changed()
        app.grades.changed()
        app.names.changed()
    if d.get("level") not in (None, *app.books.pair(int(book_id)).levels) or d.get("view") not in (None, "original", "rewrite", "rows"):
        raise HttpError(400, tr("沒有這個難度。"))
    if d.get("versions") is not None and not two_ok(app.books.pair(int(book_id)), d["versions"], ("", "*")):
        raise HttpError(400, tr("沒有這個難度。"))
    if d.get("alone") is not None and not alone_ok(app.books.pair(int(book_id)), d["alone"]):
        raise HttpError(400, tr("沒有這個難度。"))
    if d.get("sides") is not None and not sides_ok(d["sides"]):
        raise HttpError(400, tr("左右兩邊不對。"))
    app.books.open_with(int(book_id), d)
    if d.keys() & {"level", "view", "versions", "sides", "alone"}:
        app.prep.changed()
    if d.get("position"):
        app.hub.send("place", person=who.me(), book_id=int(book_id), position=d["position"])
    return {}


@route("PUT", r"/api/books/(\d+)/prep")
def book_prep(app, req, book_id):
    d = req.json_object()
    if isinstance(d.get("run"), bool):  # 暫停、開始：不會多做沒選過的，所以其他裝置也可以按
        app.prep.run(int(book_id), d["run"])
        return app.prep.tell()
    if isinstance(d.get("move"), int) and not isinstance(d["move"], bool):  # 改成排第幾，0＝現在就做
        app.prep.move(int(book_id), d["move"])
        return app.prep.tell()
    if not req.admin and who.me() == who.FIRST and app.rewriter.costs() and d.get("mode") != "off":  # 別人花的有每月上限，也沒有電腦可以按
        raise HttpError(403, tr("現在用外部 API，要花錢的事只能在電腦上決定。"), "forbidden")
    app.prep.choose(int(book_id), d.get("mode"), d.get("kinds", []))
    return app.prep.tell()


@route("DELETE", r"/api/books/(\d+)/made/([A-Za-z0-9+.@~-]+)")
def made_drop(app, req, book_id, kind):
    app.prep.drop(int(book_id), kind)
    return app.prep.tell()


@route("POST", r"/api/books/(\d+)/made/([A-Za-z0-9+.@~-]+)/restore")
def made_restore(app, req, book_id, kind):
    app.prep.drop(int(book_id), kind, back=True)
    return app.prep.tell()


@route("DELETE", r"/api/books/(\d+)/own/([A-Za-z0-9+.@~-]+)")
def own_drop(app, req, book_id, kind):
    """只有自己看得到的那一份（自己重做、用自己的提示詞做的）。"""
    app.prep.own(int(book_id), kind, "drop")
    return app.prep.tell()


@route("POST", r"/api/books/(\d+)/own/([A-Za-z0-9+.@~-]+)/(restore|share|unshare)")
def own_do(app, req, book_id, kind, do):
    app.prep.own(int(book_id), kind, do)
    return app.prep.tell()


@route("GET", r"/api/books/(\d+)/names")
def names_list(app, req, book_id):
    return app.names.list(int(book_id), req.query.get("tag", ""))


@route("POST", r"/api/books/(\d+)/names")
def names_do(app, req, book_id):
    """{do, name, said, change, tag 翻成哪種語言}：set 改譯名、add 加一個、remove／restore 不是人名、undo 復原剛才換掉的。回傳換了幾處與新的整份。"""
    d, book_id, did = req.json_object(), int(book_id), {"n": 0, "change": None}
    app.books.get(book_id)
    do = d.get("do")
    if do == "add":
        name = app.names.add(book_id, d.get("name"))
        did = app.names.set(book_id, name, d.get("said"), d.get("tag")) if d.get("said") else did
    elif do == "set":
        did = app.names.set(book_id, d.get("name"), d.get("said"), d.get("tag"))
    elif do in ("remove", "restore"):
        app.names.remove(book_id, d.get("name"), back=do == "restore")
    elif do == "undo":
        did = app.names.undo(book_id, d.get("change"), d.get("tag"))
    else:
        raise HttpError(400, tr("{0} 不對", "do"))
    return {**did, **app.names.list(book_id, d.get("tag") or "")}


@route("GET", r"/api/books/(\d+)/cover")
def book_cover(app, req, book_id):
    return req.file(app.books.cover(int(book_id)), cache=True)


@route("GET", r"/api/books/(\d+)/file\.epub")
def book_file(app, req, book_id):
    return req.file(app.books.file(int(book_id)))


# 閱讀器（mod）的書籤與跳轉紀錄，網址格式是它定的
@route("GET", r"/api/reader/book/(\d+)")
def reader_book(app, req, book_id):
    s = app.books.state(int(book_id))
    return {"bookmarks": list(s.get("bookmarks", {}).values()), "navhist": s.get("navhist")}


@route("PUT", r"/api/reader/book/(\d+)/bookmark/([\w-]{1,80})")
def reader_bookmark(app, req, book_id, mark):
    d = req.json_object()
    if not isinstance(d.get("cfi"), str):
        raise HttpError(400, tr("書籤少了位置"))
    app.books.set_bookmark(int(book_id), mark, {**d, "id": mark})
    return {}


@route("DELETE", r"/api/reader/book/(\d+)/bookmark/([\w-]{1,80})")
def reader_unmark(app, req, book_id, mark):
    app.books.set_bookmark(int(book_id), mark, None)
    return {}


@route("PUT", r"/api/reader/book/(\d+)/navhist")
def reader_navhist(app, req, book_id):
    app.books.set_state(int(book_id), {"navhist": req.json_object()})
    return {}


def in_native(app, page):
    """頁面檔裡的字換成使用者的母語，並且在程式之前先載入對照表與語言的名稱。母語是繁體中文時字不用換。"""
    if app.packs.words:
        page = re.sub(r">([^<>]*[\u4e00-\u9fff][^<>]*)<", lambda m: f">{html.escape(tr(m[1]))}<", page)
        page = page.replace('<html lang="zh-Hant">', f'<html lang="{app.packs.native.code}"{" data-wide" if app.packs.native.wide else ""}>', 1)
    return page.replace("<script ", '<script src="/text.js"></script>\n<script ', 1)


@route("GET", r"/text\.js")
def words_js(app, req):
    """ui/text.js 用的對照表。"""
    native = app.packs.native
    return req.script("window.grText = " + json.dumps({"lang": native.code, "native": native.short, "tongues": {p.code: p.own for p in [*app.packs.natives.values(), *app.packs.books.values()]}, "words": app.packs.words}, ensure_ascii=False) + ";\n")


@route("GET", r"/read/(\d+)")
def read_page(app, req, book_id):
    """名稱與圖示要一開始就在頁面裡：放到 iPad 主畫面時，Safari 看的是這裡。"""
    page = in_native(app, (resource_dir() / "web" / "read.html").read_text(encoding="utf-8"))
    row = app.db.one("SELECT title FROM book WHERE id=?", (int(book_id),)) if app.books.mine(int(book_id)) else None   # 不是自己的：頁面照開，由它說沒有這本書
    if row:
        title = html.escape(re.split(r"\s*[:：(（]", row["title"])[0].strip() or row["title"], quote=True)
        icon = f"/icon/{int(book_id)}-{app.books.icon_sign(book_id)}.png"
        page = page.replace("/ui/icon.ico", icon, 1).replace("/ui/touch.png", icon, 1)  # 瀏覽器的分頁標籤、主畫面
        page = page.replace("</title>", f'</title>\n<meta name="apple-mobile-web-app-title" content="{title}">', 1)
    return req.html(page)


@route("GET", r"/icon/(\d+)-([0-9a-f]{24})\.png")
def book_icon(app, req, book_id, sign):
    try:
        return req.file(app.books.icon(int(book_id), sign), cache=True)
    except (NotFound, BadEpub, OSError):  # 沒有封面的書用小程式的圖示
        return req.file(resource_dir() / "ui" / "touch.png", cache=True)


def number(v):
    """網址裡的書號，不是數字就當成沒給。"""
    return int(v) if v and v.isascii() and v.isdigit() else None


@route("GET", r"/api/dict")
def dict_lookup(app, req):
    if not app.dict:
        raise HttpError(503, app.dict_error, "no_dictionary")
    book, word = number(req.query.get("book")), req.query.get("w", "")[:200]
    return {**app.words.lookup(word, pair_of(app, book, req.query.get("lang"))), "name": app.names.about(book, word) if book is not None else None}


def pair_of(app, book, lang):
    """書裡點的照那本書的語言；短文不是書，照頁面給的語言。"""
    return app.packs.pair(lang) if book is None and isinstance(lang, str) else app.books.pair(book)


def texts(req, *names):
    d = req.json_object()
    for n in names:
        if not isinstance(d.get(n, ""), str) or len(d.get(n, "")) > TEXT_MAX * 2:
            raise HttpError(400, tr("{0} 不對", n))
    req.book = d.get("book_id") if type(d.get("book_id")) is int else None  # 記用量用
    req.lang = d.get("lang")
    return [segment.normal(d.get(n, "")) for n in names]


@route("POST", r"/api/ask/sense")
def ask_sense(app, req):
    word, sentence, simpler = texts(req, "word", "sentence", "simpler")
    if not word or len(word) > WORD_MAX:
        raise HttpError(400, tr("要查的字是空的，或太長了。"))
    return app.words.sense(word, sentence, simpler, app.rewriter, pair_of(app, req.book, req.lang), req.book)


@route("POST", r"/api/ask/sentence")
def ask_sentence(app, req):
    text, before = texts(req, "text", "before")
    if not text or len(text) > TEXT_MAX:
        raise HttpError(400, tr("要翻譯的內容是空的，或太長了。"))
    pair = pair_of(app, req.book, req.lang)
    if pair.same:
        raise HttpError(400, tr("這本書就是你的母語，不用翻譯。"))
    return app.words.translate(text, before, app.rewriter, pair, req.book)


@route("GET", r"/api/words")
def words_all(app, req):
    return {"words": app.words.all()}


@route("GET", r"/api/words/removed")
def words_removed(app, req):
    return {"words": app.words.removed()}


@route("POST", r"/api/words")
def words_add(app, req):
    out = app.words.add(req.json_object())
    app.rewriter.wake()
    return out


@route("GET", r"/api/words/(\d+)")
def words_detail(app, req, word_id):
    return {"clicks": app.words.detail(int(word_id))}


@route("DELETE", r"/api/words/(\d+)")
def words_remove(app, req, word_id):
    app.words.remove(int(word_id))
    return {}


@route("POST", r"/api/words/(\d+)/restore")
def words_restore(app, req, word_id):
    if not app.words.restore(int(word_id)):
        raise HttpError(404, tr("這個字已經刪掉了。"), "not_found")
    return {}


@route("POST", r"/api/words/state")
def words_state(app, req):
    """一次處理好幾個字：移除、復原、從回收桶永久刪除、已經會了、還要複習。"""
    d = req.json_object()
    ids, do = d.get("ids"), d.get("do")
    if not isinstance(ids, list) or not all(type(i) is int for i in ids) or do not in ("remove", "restore", "purge", "known", "learn"):
        raise HttpError(400, tr("ids、do 不對"))
    if do == "remove":
        app.words.remove(*ids)
    elif do == "restore":
        return {"count": app.words.restore(*ids)}
    elif do == "purge":
        app.words.purge(*ids)
    else:
        app.review.know(ids, do == "known")
    return {"count": len(ids)}


# ---- 收藏的句子 ----
@route("GET", r"/api/sentences")
def sentences_all(app, req):
    return {"sentences": app.saved.all()}


@route("GET", r"/api/sentences/removed")
def sentences_removed(app, req):
    return {"sentences": app.saved.removed()}


@route("GET", r"/api/sentences/review")
def sentences_queue(app, req):
    return app.saved.queue(req.query.get("lang", ""))


@route("POST", r"/api/sentences/look")
def sentences_look(app, req):
    """這一句收藏過沒有。卡片打開時問。"""
    [text] = texts(req, "text")
    return {"id": app.saved.find(text, pair_of(app, req.book, req.lang)) if text else None}


@route("POST", r"/api/sentences")
def sentences_add(app, req):
    out = app.saved.add(req.json_object())
    app.rewriter.wake()
    return out


@route("POST", r"/api/sentences/state")
def sentences_state(app, req):
    """一次處理好幾句：移除、復原、從回收桶永久刪除、已經懂了、還要讀。"""
    d = req.json_object()
    ids, do = d.get("ids"), d.get("do")
    if not isinstance(ids, list) or not all(type(i) is int for i in ids) or do not in ("remove", "restore", "purge", "known", "learn"):
        raise HttpError(400, tr("ids、do 不對"))
    if do == "restore":
        return {"count": app.saved.restore(*ids)}
    if do in ("known", "learn"):
        app.saved.know(ids, do == "known")
    else:
        getattr(app.saved, do)(*ids)
    return {"count": len(ids)}


@route("POST", r"/api/sentences/grade")
def sentences_grade(app, req):
    d = req.json_object()
    if type(d.get("id")) is not int or type(d.get("grade")) is not int or d["grade"] not in (0, 1):
        raise HttpError(400, tr("id、grade 不對"))
    out = app.saved.grade(d["id"], d["grade"])
    if not out:
        raise HttpError(404, tr("這一句已經移除了。"), "not_found")
    return out


@route("POST", r"/api/sentences/undo")
def sentences_undo(app, req):
    log = req.json_object().get("log")
    if type(log) is not int:
        raise HttpError(400, tr("log 不對"))
    return {"card": app.saved.undo(log)}


@route("POST", r"/api/sentences/(\d+)/why")
def sentences_why(app, req, number):
    out = app.saved.why(int(number), app.rewriter, req.json_object().get("again") is True)
    if not out:
        raise HttpError(404, tr("這一句已經移除了。"), "not_found")
    return out


@route("GET", r"/api/mix/words")
def mix_words(app, req):
    """練單字先換哪些：first＝該複習的、收了還沒開始學的；known＝已經會了的。"""
    states, out, lang = app.review.states(), {"first": [], "known": []}, req.query.get("lang", "")
    for r in app.db.all("SELECT w.id, w.key FROM word w JOIN my_word m ON m.id=w.id"):
        s = {"due": "first", None: "first"}.get(s := states.get(r["id"], {}).get("state"), s)
        head, _, tail = r["key"].rpartition("|")[2].rpartition(":")
        if s in out and (head or "en") == lang:
            out[s].append(tail)
    return out


@route("GET", r"/api/review")
def review_queue(app, req):
    return app.review.queue(req.query.get("lang", ""))


@route("POST", r"/api/review/more")
def review_more(app, req):
    """今天還想多學幾個。"""
    n = req.json_object().get("count")
    if type(n) is not int or not 1 <= n <= 100:
        raise HttpError(400, tr("count 不對"))
    app.review.more(n)
    app.rewriter.wake()
    return {}


@route("GET", r"/api/review/count")
def review_count(app, req):
    return app.review.counts()


@route("POST", r"/api/review")
def review_grade(app, req):
    d = req.json_object()
    if type(d.get("id")) is not int or d.get("grade") not in (0, 1, 2) or type(d["grade"]) is not int or d.get("way") not in WAYS:
        raise HttpError(400, tr("id、grade、way 不對"))
    out = app.review.grade(d["id"], d["grade"], d["way"])
    if not out:
        raise HttpError(404, tr("這個字已經移除了。"), "not_found")
    return out


@route("POST", r"/api/review/undo")
def review_undo(app, req):
    log = req.json_object().get("log")
    if type(log) is not int:
        raise HttpError(400, tr("log 不對"))
    return {"card": app.review.undo(log)}


# ---- 單字表 ----
@route("GET", r"/api/lists")
def lists_all(app, req):
    return {"lists": app.lists.all(), "levels": app.lists.levels()}


@route("POST", r"/api/lists/look")
def lists_look(app, req):
    return app.lists.look(req.json_object())


@route("POST", r"/api/lists")
def lists_add(app, req):
    out = app.lists.add(req.json_object())
    app.rewriter.wake()
    return out


@route("PUT", r"/api/lists/(\d+)")
def lists_pause(app, req, number_):
    on = req.json_object().get("paused")
    if type(on) is not bool:
        raise HttpError(400, tr("paused 不對"))
    app.lists.pause(int(number_), on)
    app.rewriter.wake()
    return {}


@route("DELETE", r"/api/lists/(\d+)")
def lists_remove(app, req, number_):
    app.lists.remove(int(number_))
    return {}


@route("POST", r"/api/lists/(\d+)/restore")
def lists_restore(app, req, number_):
    if not app.lists.restore(int(number_)):
        raise HttpError(404, tr("這張單字表已經刪掉了。"), "not_found")
    app.rewriter.wake()
    return {}


@route("POST", r"/api/words/(\d+)/explain")
def words_explain(app, req, word_id):
    out = app.words.explain(int(word_id), app.rewriter)
    if not out:
        raise HttpError(404, tr("這個字已經刪掉了。"), "not_found")
    return out


# ---- 複習短文 ----
def story_of(req, d):
    """要哪一種短文：單字來源＋哪種語言的字（空的＝有字的第一種）。"""
    source, lang = d.get("source", "due"), d.get("lang", "")
    if source != "due" or not isinstance(lang, str):
        raise HttpError(400, tr("source、lang 不對"))
    return source, lang


@route("GET", r"/api/story")
def story_look(app, req):
    return app.story.look(*story_of(req, req.query))


@route("POST", r"/api/story")
def story_write(app, req):
    d = req.json_object()
    source, lang = story_of(req, d)
    app.story.write(source, lang, str(d.get("genre") or ""))
    return app.story.look(source, lang, read=False)


@route("GET", r"/api/story/options")
def story_options(app, req):
    return app.story.options()


@route("PUT", r"/api/story/ahead")
def story_ahead(app, req):
    """先寫好的開關：現在用的那一個模型。長度與類型是一般的設定，走 /api/settings。"""
    on = req.json_object().get("on")
    if type(on) is not bool:
        raise HttpError(400, tr("on 不對"))
    if on and not req.admin and who.me() == who.FIRST and app.rewriter.costs():
        raise HttpError(403, tr("現在用外部 API，要花錢的事只能在電腦上決定。"), "forbidden")
    app.story.set_ahead(on)
    return app.story.options()


@route("PUT", r"/api/story/(\d+)")
def story_note(app, req, number_):
    app.story.note(int(number_), req.json_object().get("marks"))
    return {}


@route("POST", r"/api/story/(\d+)/(done|undo|skip|keep|zh)")
def story_end(app, req, number_, how):
    d, number_ = req.json_object(), int(number_)
    if how == "done":
        return app.story.finish(number_, d.get("marks"))
    if how == "undo":
        app.story.undo(number_, d.get("undo"))
    elif how == "zh":
        app.story.translate(number_)
    elif how == "skip":
        app.story.skip(number_)
    else:
        app.story.keep(number_)
    return {}


@route("GET", r"/review")
def review_page(app, req):
    return req.page("review")


@route("GET", r"/words")
def words_page(app, req):
    return req.page("words")


@route("POST", r"/api/engine/(start|pause)")
def engine_do(app, req, what):
    if who.me() != who.FIRST:  # 停了全家都不能用，而且那台電腦可能正在做別的事
        raise HttpError(403, tr("這是主機的模型，只有它的主人能啟動或暫停。"), "forbidden")
    app.start_engine() if what == "start" else app.engine.pause()
    return app.engine_now()


# ---- 設定檔：匯出、匯入、復原 ----
def _setfile(do):
    try:
        return do()
    except setfile.BadFile as e:
        raise HttpError(400, str(e), "bad_file") from e


@route("GET", r"/api/setfile")
def setfile_have(app, req):
    return setfile.have(app, req)


@route("POST", r"/api/setfile/(take|look|put|undo)")
def setfile_do(app, req, what):
    d = req.json_object()
    if what == "take":
        return {"items": _setfile(lambda: setfile.take(app, req, d.get("leaves"), d.get("password")))}
    if what == "look":
        return setfile.look(app, req, d.get("items"), d.get("settings"))
    return _setfile(lambda: setfile.undo(app, req) if what == "undo" else setfile.put(app, req, d)) or {}


# ---- 模型來源。只有在電腦上能看、能改（lan.py 沒有列） ----
@route("GET", r"/api/sources")
def sources_list(app, req):
    return {"sources": app.sources.public(), "now": app.settings.get("source"), "currencies": CURRENCIES, "can_keep": vault.can_keep, "nas": app.nas, "pace": app.local.pace(app.settings.get("model_path"))}


@route("POST", r"/api/sources(?:/(\d+))?")
def source_save(app, req, number=None):
    number = app.sources.save(req.json_object(), int(number) if number else None)
    if app.settings.get("source") == number:
        app.use_source(number)
    app.hand.source_changed(number)
    app.permits_changed()
    return {**sources_list(app, req), "id": number}


@route("DELETE", r"/api/sources/(\d+)")
def source_remove(app, req, number):
    if app.settings.get("source") == int(number):
        app.use_source(0)
    app.sources.remove(int(number))
    app.hand.source_changed(int(number))
    return sources_list(app, req)


@route("POST", r"/api/sources/(\d+)/use")
def source_use(app, req, number):
    if int(number) and not app.sources.row(int(number)):
        raise HttpError(404, tr("這一組已經不在了。"), "not_found")
    app.use_source(int(number))
    return {**sources_list(app, req), "engine": app.engine_now()}


@route("POST", r"/api/sources/models")
def source_models(app, req):
    d = req.json_object()
    v = app.sources.check({**d, "model": d.get("model") or "?"}, app.sources.row(d.get("id") or 0))
    try:
        return {"models": models(v["url"], v["key"])}
    except ModelError as e:
        raise HttpError(502, str(e), "source") from e


TRY = ["It was a very long walk, and the old man did not say much.", "He stopped twice, and looked at the river."]


@route("POST", r"/api/sources/try")
def source_try(app, req):
    """拿兩句話真的改寫一次：金鑰、模型名稱、參數對不對，一次就知道。"""
    d = req.json_object()
    call = app.sources.trial(d, d.get("id") or None).call(prompts.messages(app.packs.pair("en").book.level, TRY, app.packs.pair("en")), 200, {"kind": "test"})
    begin = time.monotonic()
    try:
        text = call.text()
    except ModelError as e:
        raise HttpError(502, str(e), "source") from e
    got = Numbered(len(TRY))
    lines = {**got.feed(text), **got.finish(True)}
    tok_in, tok_out, _ = call.tokens()
    if len(lines) < len(TRY):
        raise HttpError(502, tr("連得上，但這個模型沒有照編號回答，可能不適合：{0}", text[:120]), "source")
    return {"text": " ".join(lines.values()), "seconds": round(time.monotonic() - begin, 1), "tok_in": tok_in, "tok_out": tok_out}


# ---- 提示詞 ----
TRY_WORDS, TRY_S = 200, 180  # 試改一次最多幾個字、等多久


def asked_pair(app, code):
    if code and code not in app.packs.books:
        raise HttpError(400, tr("沒有這種語言。"))
    return app.packs.pair(code)


def sample(app, pair):
    """試改用哪一段：最近改寫過的那一段；還沒讀過就用現成的兩句。查字用最近查的那一個。"""
    text = " ".join(TRY)
    for r in app.db.all(f"SELECT source, book_id FROM batch WHERE status='ok' AND {export.MINE} ORDER BY id DESC LIMIT 20"):
        if app.books.pair(r["book_id"]).book is not pair.book:
            continue
        parts = {}
        for key, _, s in json.loads(r["source"]):
            parts.setdefault(key, []).append(s)
        fit = [t for t in map(" ".join, parts.values()) if 20 <= segment.words(t, pair.book) <= TRY_WORDS]
        if fit:
            text = fit[0]
            break
    c = app.db.one("SELECT c.surface, c.shown FROM click c JOIN my_word w ON w.id=c.word_id WHERE c.shown<>'' AND w.lang=? ORDER BY c.id DESC LIMIT 1", (pair.book.code,)) or {"surface": "river", "shown": TRY[1]}
    return {"text": text, "word": c["surface"], "sentence": c["shown"]}


@route("GET", r"/api/packs")
def packs_all(app, req):
    """有哪些語言。languages＝全部的包（給語言頁）；books＝勾選的、看得了書的；natives＝可以當母語的。寫壞的列在 wrong，說明原因。"""
    p = app.packs
    return {"languages": [{"code": c, "own": x.own, "name": x.name, "flag": x.flag if (resource_dir() / "ui/flags" / f"{x.flag}.svg").exists() else "", "by": x.by, "tested": x.tested, "chosen": c in p.chosen,
                           "book": p.public(c) if c in p.books else None, "native": c in p.natives, "words": len(p.natives[c].words) if c in p.natives else 0, "source": p.mine.get(c)} for c, x in p.all.items()],
            "books": [p.public(c) for c in p.chosen if c in p.books], "natives": [{"code": c, "own": n.own, "chosen": c in p.chosen} for c, n in p.natives.items()],
            "native": p.native.code, "wrong": p.wrong}


def packs_changed(app):
    """語言包多了、少了、換了：介面文字、每本書用哪一個都要重看。提示詞不一樣的，做好的照舊、之後新做的用新的。"""
    app.packs.look()
    app.books.layer()
    app.books.changed()
    use(app.packs.words)
    setfile.prompts_changed(app)
    app.rewriter.wake()
    app.prep.changed()
    app.hub.send("packs")


def pack_wrong(e):
    return HttpError(400, str(e), "bad_pack")


@route("POST", r"/api/packs/look")
def packs_look(app, req):
    """先看裡面有什麼，還不裝。送來的是 zip，或 {url: GitHub 的網址}。"""
    try:
        if req.headers.get("Content-Type", "").startswith("application/zip"):
            n, name = req.length(ZIP_MAX), urllib.parse.unquote(req.headers.get("X-Filename", ""))[:200]
            raw = req.rfile.read(n)
            req.body_read = True
            return app.get_pack.look(found(raw), name)
        url = req.json_object().get("url")
        if not isinstance(url, str):
            raise HttpError(400, tr("url 要是文字"))
        return app.get_pack.look(fetch(url), url.strip())
    except BadZip as e:
        raise pack_wrong(e) from e


@route("POST", r"/api/packs/install")
def packs_install(app, req):
    try:
        done = app.get_pack.install(req.json_object().get("ticket"))
    except BadZip as e:
        raise pack_wrong(e) from e
    app.packs.look()
    app.settings.update({"languages": list(dict.fromkeys([*app.packs.chosen, *done]))})  # 裝了就是要用
    packs_changed(app)
    return {"done": done}


@route("DELETE", r"/api/packs/([A-Za-z0-9-]+)")
def packs_remove(app, req, code):
    try:
        app.get_pack.remove(code)
    except BadZip as e:
        raise pack_wrong(e) from e
    packs_changed(app)
    return {}


@route("POST", r"/api/packs/([A-Za-z0-9-]+)/restore")
def packs_restore(app, req, code):
    try:
        app.get_pack.restore(code)
    except BadZip as e:
        raise pack_wrong(e) from e
    packs_changed(app)
    return {}


def older(app, kind, version, mine):
    """有幾段不是用這個版本的提示詞做的。mine＝改的只給自己：連自己那一份一起看，只算自己書架上的書。"""
    keys = app.rewriter.store.older(kind, version, who.me() if mine else 0)
    return keys & app.prep.reading() if mine else keys


@route("GET", r"/api/prompts")
def prompts_look(app, req, code=None):
    pair = asked_pair(app, code or req.query.get("lang"))
    others = [t for t in app.packs.tags(pair) if t not in pair.work]
    all_, owner = app.prompts.public(pair, others=others), who.me() == who.FIRST
    for k in [*pair.work, *others]:  # 還有幾段是以前的提示詞做的；已經說要重做的不算。更新程式換了原本的提示詞時，靠這個才按得到〔重做舊的〕
        all_[k]["old"] = 0 if app.prompts.only(k, pair) else sum(len(older(app, x, app.prompts.version(x, pair), not owner or all_[k]["mine"])) for x in pair.family(k))
    return {"owner": owner, "many": len(who.everyone(app.db)) > 1, "prompts": all_, "sample": sample(app, pair), "words": TRY_WORDS, "pack": app.packs.public(pair.book.code), "langs": [c for c in app.packs.chosen if c in app.packs.books]}


@route("POST", r"/api/prompts")
def prompts_save(app, req):
    """redo 沒給、而以前做好的有不同版本：先不存，回傳有多少，讓使用者決定要不要重做。for＝all 全家都用（只有主人能改）、me 只有自己用；沒寫的話主人是 all，其他人是 me。"""
    d, owner = req.json_object(), who.me() == who.FIRST
    mine = d.get("for", "all" if owner else "me") != "all"
    if not mine and not owner:
        raise HttpError(403, tr("大家用的提示詞只有主人能改，你可以改自己用的。"))
    kind = d.get("kind")
    pair = asked_pair(app, d.get("lang"))
    text, redo = app.prompts.check(kind, pair, d.get("text")), d.get("redo")
    if redo is not None and not isinstance(redo, bool):
        raise HttpError(400, tr("redo 不對"))
    if redo is None:
        version = app.prompts.version(kind, pair, text)
        if pair.can(kind):
            all_ = [(k, older(app, k, app.prompts.version(k, pair, text + pair.rules(k)), mine)) for k in pair.family(kind)]
            words, seconds = (sum(x) for x in zip(*(app.prep.seconds(keys, k) for k, keys in all_)))
            old = {"old": sum(len(keys) for _, keys in all_), "words": words, "seconds": seconds}
        else:
            old = {"old": 0 if kind in (STORY, WHY) else app.words.old(kind, version, pair, mine)}     # 寫好的短文、問過的說明不重做
        if old["old"]:
            return {"ask": old}
    app.prompts.save(kind, pair, text, bool(redo), who.me() if mine else 0)
    for k in pair.family(kind) if pair.can(kind) else []:
        if redo and not mine:  # 主人以前自己重做的也讓開，不然他自己看不到新的；30 天內可以復原
            app.rewriter.drop(app.rewriter.store.made(k, None, who.me()), k, pair, shared=False)
        app.rewriter.edited(k, pair)
    return prompts_look(app, req, pair.book.code)


@route("POST", r"/api/prompts/try")
def prompts_try(app, req):
    """拿一段真的做一次，不存。回傳每句一格，null＝漏了那一句。"""
    d = req.json_object()
    kind, passage, word = d.get("kind"), d.get("passage"), d.get("word", "")
    pair = asked_pair(app, d.get("lang"))
    system = app.prompts.system(kind, pair, app.prompts.check(kind, pair, d.get("text")))
    if kind in (STORY, WHY) or not isinstance(passage, str) or not isinstance(word, str) or not passage.strip():
        raise HttpError(400, tr("還沒填要試的那一段。"))
    passage, word = segment.normal(passage), segment.normal(word)
    count = segment.words(passage, pair.book)
    if count > TRY_WORDS or len(passage) > TEXT_MAX:
        raise HttpError(400, tr("太長了，最多 {0} 個字，現在 {1} 個。", TRY_WORDS, count))
    if kind == SENSE and (not word or len(word) > WORD_MAX):
        raise HttpError(400, tr("還沒填要查的字，或太長了。"))
    sents, begin = segment.sentences(passage, pair.book) if pair.can(kind) else [passage], time.monotonic()
    ask = (prompts.sense(system, word, passage, same=pair.same) if kind == SENSE else prompts.translate(system, passage, hints=pair.book.hints) if kind == SENTENCE
           else prompts.messages(kind, sents, pair, system=system))
    raw = app.rewriter.ask(ask, 300 + 4 * count, TRY_S, slot="try")
    if pair.can(kind):
        got = Numbered(len(sents))
        lines = {**got.feed(raw), **got.finish(True)}
        out = [lines.get(n) for n in range(1, len(sents) + 1)]
    else:
        out = [" ".join(raw.split()) or None]
    if app.dict and (pair.book.code == "zh-Hant" if kind in pair.levels else pair.to(kind).native.post == "zh-hant"):
        out = [t and app.dict.traditional(t) for t in out]
    return {"source": sents, "out": out, "raw": "" if any(out) else raw[:300], "seconds": round(time.monotonic() - begin, 1)}


@route("GET", r"/api/journal")
def journal(app, req):
    """最近幾次的當機記錄。裡面有電腦上的路徑，所以只有在電腦上拿得到（lan.py 沒有列）。"""
    return {"text": app.journal.text()}


def missing(app):
    """還缺哪幾樣要下載。已經選好、檔案也在的不動。"""
    s = app.settings.all()
    return [k for k in (("model",) if app.nas else ("llama", "model")) if not s[k + "_path"] or not os.path.exists(s[k + "_path"])]


@route("GET", r"/api/download")
def download_look(app, req):
    ids = missing(app)
    more = {}
    if app.nas:   # 選之前、下載之前就說放不放得下，不用等到載入
        more = {"files": [{"path": p, "need": app.local.wants(p), "pace": app.local.pace(p)} for p in nas.models(app.download.default)], "cards": nas.cards(app.settings.get("llama_path")), "need": app.local.wants(size=next(i["size"] for i in ITEMS if i["id"] == "model")), "least": KEEP_MB, "easy": EASY_MB}
    return {**app.download.look(req.query.get("folder") or app.settings.get("download_path"), ids), "missing": ids, "now": app.download.snapshot(), **more}


@route("POST", r"/api/download/(start|stop)")
def download_do(app, req, what):
    if what == "stop":
        app.download.stop()
    elif app.carry.busy:
        raise HttpError(409, tr("正在搬模型，等它搬好。"), "busy")
    elif ids := missing(app):
        app.download.start(app.settings.get("download_path"), ids)
    return app.download.snapshot()


@route("POST", r"/api/notice/(\d+)/seen")
def notice_seen(app, req, number):
    if req.device is None:  # 別的裝置看到不算：使用者人可能在電腦前面，通知照樣要跳
        app.notice.seen(int(number))
    return {}


@route("GET", r"/")
def home(app, req):
    if app.join.away and not req.lan:
        req._head(302, TYPES[".html"], 0, [("Location", "/host"), ("Cache-Control", "no-store")])
        return SENT
    if app.settings.get("setup_done") or not req.admin and app.nas:
        return req.page("index")
    # 由伺服器轉，不由頁面轉：頁面還在載入時自己換頁，WebKit 偶爾會停在原地
    req._head(302, TYPES[".html"], 0, [("Location", "/setup"), ("Cache-Control", "no-store")])
    return SENT


@route("GET", r"/host")
def host_page(app, req):
    """連到主機的那台 PC：打開就去主機的書架，連不上才停在這一頁（web/host.js）。"""
    app.join.look_here(False)
    return req.page("host")


@route("GET", r"/here")
def here_page(app, req):
    """連到主機的那台 PC：這次先看它自己的。"""
    app.join.look_here(True)
    return req.page("index")


@route("GET", r"/setup")
def setup_page(app, req):
    return req.page("setup")


@route("POST", r"/api/text/split")
def split(app, req):
    d = req.json_object()
    texts = d.get("texts")
    if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
        raise HttpError(400, tr("texts 要是文字的清單"))
    return {"paras": [segment.analyse(t, app.books.pair(d.get("book_id")).book) for t in texts]}


def keys_level(app, d):
    keys, level, pair = d.get("keys"), d.get("level"), app.books.pair(d.get("book_id"))
    if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys) or not pair.can(level):
        raise HttpError(400, tr("keys 或 level 不對"))
    return keys, level, pair


@route("POST", r"/api/rewrite/get")
def rewrite_get(app, req):
    keys, level, pair = keys_level(app, req.json_object())
    return {"paras": app.rewriter.store.get(keys, level, app.engine.model, app.prompts.version(level, pair))}


@route("PUT", r"/api/rewrite/plan")
def rewrite_plan(app, req):
    return {"progress": app.rewriter.set_plan(req.json_object(), req.device or 0), "engine": app.engine_now()}


@route("POST", r"/api/rewrite/redo")
def rewrite_redo(app, req):
    d = req.json_object()
    keys, level, pair = keys_level(app, d)
    kind = "retry" if d.get("kind") == "retry" else "redo"
    for k in keys:
        add_feedback(app, {**d, "kind": kind, "key": k})
    app.rewriter.redo(keys, level, pair, kind)
    return {"progress": app.rewriter.progress()}


@route("GET", r"/api/prep")
def prep_status(app, req):
    return app.prep.tell()


@route("PUT", r"/api/prep")
def prep_all(app, req):
    do = req.json_object().get("do")
    if do not in ("stop", "resume", "start"):
        raise HttpError(400, tr("do 不對"))
    app.prep.run_all(do)
    return app.prep.tell()


@route("GET", r"/api/rewrite/stats")
def rewrite_stats(app, req):
    return app.rewriter.stats()


def add_feedback(app, d):
    kind, level, key = d.get("kind"), d.get("level"), d.get("key", "")
    number, book = d.get("sentence"), d.get("book_id")
    pair = app.books.pair(book)
    if kind not in ("redo", "retry", "level", "report") or not pair.can(level) or not isinstance(key, str):
        raise HttpError(400, tr("回報的內容不對"))
    # 記的是畫面上那一份改寫用的模型與提示詞，不一定是目前設定的
    shown = app.rewriter.store.get([key], level, app.engine.model, app.prompts.version(level, pair)).get(key, {})
    app.db.run("INSERT INTO feedback(at,kind,book_id,level,model,prompt,key,sentence,note,text,zh,person) VALUES(?,?,?,?,?,?,?,?,?,?,?,me())",
               (time.time(), kind, book if isinstance(book, int) else None, level, shown.get("model", ""), shown.get("prompt", ""), key,
                number if isinstance(number, int) else None, *(str(d.get(k, ""))[:2000] for k in ("note", "text", "zh"))))


@route("POST", r"/api/feedback")
def feedback(app, req):
    add_feedback(app, req.json_object())
    return {}


def _book_paras(app, book_id):
    """這本書值得做的段落：[(身分, 字數)]"""
    return [(k, n) for k, n in app.prep.sizes(book_id) if n]


@route("GET", r"/api/books/(\d+)/newbook")
def newbook_info(app, req, book_id):
    """每一種還有幾段沒做好：{難度: [沒做好, 全部]}"""
    rows, out = _book_paras(app, int(book_id)), {}
    pair = app.books.pair(int(book_id))
    for kind in app.prep.counted(int(book_id)) or pair.work:
        keys = {k for k, n in rows if translated(kind) or n >= segment.MIN_WORDS}
        app.rewriter.know(list(keys), [kind], pair)
        out[kind] = [len(keys) - sum(app.rewriter.has(k, kind, pair) for k in keys), len(keys)]
    return {"kinds": out}


@route("GET", r"/api/books/(\d+)/newbook/([A-Za-z0-9+.@-]+)\.epub")
def newbook_file(app, req, book_id, kind):
    pair = app.books.pair(int(book_id))
    if mixed(kind) or not pair.can(kind) and (kind != newbook.BOTH or pair.same):
        raise HttpError(400, tr("沒有這一種。"))
    book, level = app.books.public(int(book_id)), pair.tag if kind == newbook.BOTH else kind
    fd, path = tempfile.mkstemp(suffix=".part", dir=app.folder)
    os.close(fd)

    def get(keys):
        return {k: r["out"] for k, r in app.rewriter.store.get(keys, level, app.engine.model, app.prompts.version(level, pair)).items()}
    try:
        newbook.write(app.books.file(int(book_id)), path, kind, get, pair)
        name = export.file_name(tr("{0}（{1}）", book['title'], newbook.label(kind, pair))) + ".epub"
        return req.file(path, extra=[("Content-Disposition", f"attachment; filename=\"book-{book_id}-{kind}.epub\"; filename*=UTF-8''{urllib.parse.quote(name)}")])
    finally:
        os.unlink(path)


@route("GET", r"/api/study")
def study_all(app, req):
    """匯出學習資料要的：單字與查到它的句子、收藏的句子、書籤。檔案由頁面做。"""
    return study.gather(app)


@route("GET", r"/api/export/records\.zip")
def export_records(app, req):
    fd, path = tempfile.mkstemp(suffix=".zip", dir=app.folder)
    os.close(fd)
    try:
        export.write(app.db, path)
        name = f"graded-reader-records-{time.strftime('%Y%m%d-%H%M%S')}.zip"
        return req.file(path, extra=[("Content-Disposition", f'attachment; filename="{name}"')])
    finally:
        os.unlink(path)


# ---- 其他裝置 ----
@route("GET", r"/api/lan")
def lan_info(app, req):
    return lan_now(app, req)


def lan_now(app, req):
    helping = {h.device: h.snapshot() for h in app.helpers.all()}
    d = app.lan.info(req.base)
    return {**d, "nas": app.nas, "people": app.people.list(), "devices": [{**x, "helper": helping.get(x["id"])} for x in d["devices"]]}


@route("PUT", r"/api/lan")
def lan_set(app, req):
    on = req.json_object().get("on")
    if not isinstance(on, bool):
        raise HttpError(400, tr("on 要是 true 或 false"))
    app.lan.set(on)
    return lan_now(app, req)


@route("POST", r"/api/lan/invite")
def lan_invite(app, req):
    """這個人（沒說就是第 1 個人）現在的配對碼，以及每個網址的 QR code。對話框開著時才有。"""
    person = req.json_object().get("person", who.FIRST) if req.has_body else who.FIRST
    if not app.people.here(person):
        raise BadPerson(tr("沒有這個人了。"))
    i = app.lan.invite(person)
    if not i:
        raise HttpError(409, tr("還沒有打開。"))
    import segno
    urls = [f"{u}pair#{i['key']}" for u in app.lan.info(req.base)["urls"]]
    return {"code": i["code"], "until": i["until"], "qr": [segno.make(u, error="m", micro=False).svg_inline(scale=1, border=4, omitsize=True, dark="#000", light="#fff") for u in urls]}


@route("DELETE", r"/api/lan/invite")
def lan_uninvite(app, req):
    app.lan.uninvite()
    return {}


@route("DELETE", r"/api/lan/devices/(\d+)")
def lan_remove(app, req, device):
    app.lan.remove(int(device))
    return {}


# ---- 家裡的人：只有在這台電腦上才能改 ----
@route("POST", r"/api/people")
def person_add(app, req):
    return {"id": app.people.add(req.json_object().get("name")), **lan_now(app, req)}


@route("PUT", r"/api/people/(\d+)")
def person_rename(app, req, person):
    app.people.rename(int(person), req.json_object().get("name"))
    return lan_now(app, req)


@route("DELETE", r"/api/people/(\d+)")
def person_remove(app, req, person):
    app.people.remove(int(person))
    return lan_now(app, req)


@route("POST", r"/api/people/(\d+)/restore")
def person_restore(app, req, person):
    app.people.restore(int(person))
    return lan_now(app, req)


@route("GET", r"/pair")
def pair_page(app, req):
    page = in_native(app, (resource_dir() / "web" / "pair.html").read_text(encoding="utf-8"))
    return req.html(page.replace("<body ", f'<body data-nas="{"first" if app.lan.alone() else "more"}" ', 1)) if app.nas else req.page("pair")


@route("POST", r"/api/pair")
def pair(app, req):
    if not req.lan:
        raise HttpError(404, tr("沒有這個頁面"), "not_found")
    d = req.json_object()
    if not all(isinstance(d.get(k, ""), str) and len(d.get(k, "")) < 100 for k in ("key", "code")):
        raise HttpError(400, tr("內容不對"))
    got = app.lan.pair(d.get("key", ""), d.get("code", ""), req.headers.get("User-Agent", ""), d.get("touch") is True)
    if isinstance(got, str):
        raise HttpError(403, got, "pair_failed")
    req.cookie = got[0]
    return {"name": got[1]}


# ---- 別台電腦來幫忙跑模型（主機這一邊）。配對過的電腦連過來，自己這台不會叫到 ----
def helper_of(app, req, d):
    return app.helpers.of(req.device, d.get("id") if isinstance(d.get("id"), str) else "")


@route("POST", r"/api/help/hello")
def help_hello(app, req):
    if not req.device:
        raise HttpError(404, tr("沒有這個頁面"), "not_found")
    h = app.helpers.hello(req.device, req.json_object())
    return {"id": h.id, "outside": h.outside}


@route("POST", r"/api/help/state")
def help_state(app, req):
    d = req.json_object()
    app.helpers.state(helper_of(app, req, d), d)
    return {}


@route("GET", r"/api/help/next")
def help_next(app, req):
    """等下一件事。沒有事就等一下才回，那邊馬上再來問。"""
    wait = req.query.get("wait", "")
    return {"job": helper_of(app, req, req.query).next(min(WAIT_S, int(wait)) if wait.isdecimal() else WAIT_S)}


@route("POST", r"/api/help/said")
def help_said(app, req):
    d = req.json_object()
    h, text = helper_of(app, req, d), d.get("text")
    return {"go": h.said(d.get("job"), text if isinstance(text, str) else "", end_of(d))}


@route("POST", r"/api/help/bye")
def help_bye(app, req):
    app.helpers.drop(helper_of(app, req, req.json_object()))
    return {}


# ---- 把這台電腦的模型借給主機（幫手這一邊）。只有在電腦上能改（lan.py 沒有列） ----
@route("GET", r"/api/hand")
def hand_info(app, req):
    return {**app.hand.snapshot(), "choices": app.hand.choices()}


@route("POST", r"/api/hand/(pair|start|stop|forget|share|use)")
def hand_do(app, req, what):
    d = req.json_object()
    if what == "pair":
        app.hand.pair(d.get("url", ""), d.get("code", ""))
    elif what == "start":
        app.hand.start()
    elif what == "share":
        if not isinstance(d.get("share"), bool):
            raise HttpError(400, tr("{0} 要是 true 或 false", "share"))
        app.hand.share(d["share"])
    elif what == "use":
        if type(d.get("source")) is not int or not isinstance(d.get("model", ""), str):
            raise HttpError(400, tr("內容不對"))
        app.hand.use(d["source"], d.get("model", ""))
    else:
        app.hand.stop(forget=what == "forget")
    return {**app.hand.snapshot(), "choices": app.hand.choices()}


# ---- 這台電腦怎麼用：自己用，或連到主機（join.py）。只有在電腦上能改 ----
@route("GET", r"/api/host")
def host_info(app, req):
    return app.join.info()


@route("POST", r"/api/host/(join|leave|open|look|move|stop)")
def host_do(app, req, what):
    if what == "join":
        d = req.json_object()
        app.join.join(d.get("url", ""), d.get("code", ""))
    elif what == "open":
        return {"url": app.join.open()}
    elif what == "look":
        return app.join.look()
    else:
        getattr(app.join, what)()
    return app.join.info()


# ---- 別台電腦連到這台主機（主機這一邊，bring.py） ----
@route("POST", r"/api/pass")
def host_pass(app, req):
    if not req.device:
        raise HttpError(404, tr("沒有這個頁面"), "not_found")
    mine = req.json_object().get("settings")
    return {"key": app.lan.pass_for(req.device, mine if isinstance(mine, dict) else {})}


def boss(app, req):
    """搬資料會換掉整個主機的，只收管理者的裝置。"""
    if not req.device or app.lan.person_of(req.device) != who.FIRST:
        raise HttpError(403, tr("這個要管理者才能做。"), "not_admin")


@route("GET", r"/api/bring")
def bring_info(app, req):
    boss(app, req)
    return {"has": app.bring.has()}


@route("POST", r"/api/bring/(start|finish|stop)")
def bring_do(app, req, what):
    boss(app, req)
    d = req.json_object()
    if what == "start":
        return app.bring.start(d)
    if what == "finish":
        return {"restarting": app.bring.finish(d.get("id"), d.get("settings"))}
    app.bring.stop(d.get("id"))
    return {}


@route("PUT", r"/api/bring/file")
def bring_file(app, req):
    boss(app, req)
    number, name = req.query.get("id", ""), req.query.get("name", "")
    app.bring.put(number, name, req.rfile, req.length(app.bring.size(number, name)[0]))
    req.body_read = True
    return {}


@route("GET", r"/api/events")
def events(app, req):
    """開著的頁面一條連線。連上先給完整狀態，之後有變才送；沒事每 PING_S 秒送一行，斷線才發現得了。"""
    app.lan.reading += req.lan
    client = req.query.get("client", "")[:100]
    q = app.hub.join(client)
    try:
        req.close_connection = True
        req.start_stream("text/event-stream; charset=utf-8")
        first = {"type": "hello", "version": __version__, "engine": app.engine_now(), "progress": app.rewriter.progress_of(client), "download": app.download.snapshot(), "prep": app.prep.tell(), "doing": seen_by(who.me(), app.rewriter.doing)}
        req.wfile.write(sse(first, req.veil))
        while True:
            try:
                e = q.get(timeout=PING_S)
            except queue.Empty:
                if not req.welcome():
                    return SENT
                req.wfile.write(b": ping\n\n")
                continue
            if e is None or not req.welcome():
                return SENT
            req.wfile.write(sse(e, req.veil))
    except OSError:
        return SENT
    finally:
        app.lan.reading -= req.lan
        app.hub.leave(q)


def sse(d, veil):
    return f"data: {veil(json.dumps(d, ensure_ascii=False))}\n\n".encode()


PING_S = 5
SENT = object()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "graded-reader"
    sys_version = ""
    timeout = 60  # 開著不說話的連線佔一條執行緒，到時間就關
    app = None
    lan = False       # True＝聽區域網路的那個伺服器
    base = ""         # 沒有螢幕的主機：現在用的網址
    device = None     # 配對過的裝置的編號；None＝就在這台電腦上
    cookie = None     # 剛配對好，要給出去的 cookie

    def log_message(self, *a):
        pass

    # ---- 讀請求 ----
    def length(self, limit):
        if self.headers.get("Transfer-Encoding"):
            raise HttpError(411, tr("請求要有長度"))
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = -1
        if n < 0:
            raise HttpError(400, tr("請求長度不對"))
        if n > limit:
            raise HttpError(413, tr("檔案太大"))
        return n

    def json_object(self):
        raw = self.rfile.read(self.length(MAX_JSON))
        self.body_read = True
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise HttpError(400, tr("內容要是 JSON 物件"))
        return data

    @property
    def has_body(self):
        return self.headers.get("Content-Length", "0") != "0"

    def _token(self):
        try:
            c = http.cookies.SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except http.cookies.CookieError:
            return ""
        return c.value if c else ""

    @property
    def admin(self):
        """原本只有坐在電腦前能做的，現在能不能做。只用一台 PC 時就是在這台電腦上；沒有螢幕的主機上是管理者的裝置。"""
        return not self.lan or self.app.nas and self.device is not None and self.app.lan.person_of(self.device) == who.FIRST

    def welcome(self):
        return not self.lan or self.app.lan.welcome(self.device, self.server)

    def veil(self, text):
        return text if self.admin else self.app.lan.veil(text)

    def _guard_lan(self, path):
        """其他裝置：先認裝置，再看這個網址給不給。回傳 False＝已經回應過了。"""
        if self.app.lan.server is not self.server:
            self.close_connection = True  # 已經關掉了，舊的連線不能再用
            raise HttpError(403, tr("電腦那邊關掉了。"), "lan_off")
        self.device = self.app.lan.known(self._token())
        if OPEN.fullmatch(path):
            return True
        if self.device is None:
            if self.command == "GET" and not path.startswith("/api/"):
                self._head(302, TYPES[".html"], 0, [("Location", "/pair"), ("Cache-Control", "no-store")])
                return False
            raise HttpError(401, tr("這台裝置還沒配對。"), "pair")
        method = "GET" if self.command == "HEAD" else self.command
        if self.admin:
            if nas.OFF.fullmatch(path) or (method, path) == ("PUT", "/api/lan"):
                raise HttpError(403, tr("這台主機上用不到這個。"), "forbidden")
        elif not any(m == method and p.fullmatch(path) for m, p in ALLOW):
            raise HttpError(403, tr("這個要管理者才能做。") if self.app.nas else tr("這個要在電腦上做。"), "forbidden")
        return True

    def _guard(self):
        port = self.server.server_port
        if self.lan:
            # 只收同一個網路的，而且網址一定是這台電腦的位址（改 DNS 指過來的不算）
            if not near(self.client_address[0]):
                self.close_connection = True
                raise HttpError(403, tr("只收同一個網路的裝置"), "forbidden")
            hosts = {f"{self.connection.getsockname()[0]}:{port}"} if not self.app.nas else None
        else:
            hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host", "")
        own = nas.origin_of(host, near) if hosts is None else f"http://{host}" if host in hosts else None
        if not own:
            raise HttpError(403, tr("網址不對"), "forbidden")
        origin = self.headers.get("Origin")
        if origin is not None and origin != own:
            raise HttpError(403, tr("不接受別的網站"), "forbidden")
        self.base = f"{own}/" if self.app.nas else ""
        # 不帶 Origin 的跨站請求（<img>、<script>）。使用者自己打網址或點書籤是 none；
        # 從別的網頁點連結進來只放行開頁面，不放行 API
        site = self.headers.get("Sec-Fetch-Site")
        opening = self.headers.get("Sec-Fetch-Mode") == "navigate" and self.command == "GET" and not self.path.startswith("/api/")
        if site not in (None, "same-origin", "none") and not opening:
            raise HttpError(403, tr("不接受別的網站"), "forbidden")

    # ---- 回應 ----
    def _head(self, status, kind, size, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(size))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in extra:
            self.send_header(k, v)
        # 每次開頁面都重新算一年，常用的裝置不會突然要重新配對
        token = self.cookie or (self._token() if self.device and kind == TYPES[".html"] else "")
        if token:
            self.send_header("Set-Cookie", f"{COOKIE}={token}; Max-Age={COOKIE_S}; Path=/; HttpOnly; SameSite=Lax")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()

    def start_stream(self, kind):
        self.send_response(200)
        for k, v in (("Content-Type", kind), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Connection", "close")):
            self.send_header(k, v)
        self.end_headers()

    def send_json(self, data, status=200):
        raw = self.veil(json.dumps(data, ensure_ascii=False)).encode()
        self._head(status, TYPES[".json"], len(raw), [("Cache-Control", "no-store")])
        if self.command != "HEAD":
            self.wfile.write(raw)

    def page(self, name):
        """web/ 裡的一頁。"""
        path = resource_dir() / "web" / f"{name}.html"
        return self.html(in_native(self.app, path.read_text(encoding="utf-8")))

    def script(self, text):
        return self.html(text, ".js")

    def html(self, text, kind=".html"):
        raw = text.encode()
        self._head(200, TYPES[kind], len(raw), [("Cache-Control", "no-store")])
        if self.command != "HEAD":
            self.wfile.write(raw)
        return SENT

    def file(self, path, cache=False, extra=()):
        """cache：網址對應的內容可能會換，所以每次都來問，沒變就回 304。"""
        with open(path, "rb") as f:
            st = os.fstat(f.fileno())
            size = st.st_size
            tag = f'"{size:x}-{st.st_mtime_ns:x}"'
            extra = [*extra, ("ETag", tag), ("Cache-Control", "no-cache" if cache else "no-store"), ("Accept-Ranges", "bytes")]
            if cache and self.headers.get("If-None-Match") == tag:
                self.send_response(304)
                for k, v in extra:
                    self.send_header(k, v)
                self.end_headers()
                return SENT
            start, end, status = 0, size, 200
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if m and (m[1] or m[2]):
                if m[1]:
                    start, end = int(m[1]), min(size, int(m[2]) + 1) if m[2] else size
                else:
                    start = max(0, size - int(m[2]))
                if start >= end:
                    self._head(416, TYPES[".json"], 0, [("Content-Range", f"bytes */{size}")])
                    return SENT
                status = 206
                extra.append(("Content-Range", f"bytes {start}-{end - 1}/{size}"))
            kind = TYPES.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
            self._head(status, kind, end - start, extra)
            if self.command != "HEAD":
                f.seek(start)
                left = end - start
                while left:
                    chunk = f.read(min(1 << 18, left))
                    if not chunk:
                        self.close_connection = True
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        return SENT

    def _static(self, path):
        first, _, rest = path.lstrip("/").partition("/")
        if first in STATIC and rest:
            root = os.path.realpath(resource_dir() / STATIC[first])
            full = os.path.realpath(os.path.join(root, rest))
            # 磁碟代號、NAS 路徑、.. 都會讓結果跑到 root 外面
            if full.startswith(root + os.sep) and os.path.isfile(full):
                return self.file(full, cache=True)
        raise HttpError(404, tr("沒有這個頁面"), "not_found")

    def _answer(self, method, path):
        mine = MINE.match(path)
        if mine and not self.app.books.mine(int(mine[1])):
            raise NotFound(tr("沒有這本書。"))
        known = False
        for m, pattern, fn in ROUTES:
            hit = pattern.fullmatch(path)
            if not hit:
                continue
            known = True
            if m == method:
                out = fn(self.app, self, *hit.groups())
                return None if out is SENT else self._reply(out)
        if known:
            raise HttpError(405, tr("不支援這個動作"))
        if method != "GET" or path.startswith("/api/"):
            raise HttpError(404, tr("沒有這個頁面"), "not_found")
        self._static(path)

    def _handle(self):
        self.body_read, self.device, self.cookie = False, None, None  # 同一條連線會處理好幾個請求
        method = "GET" if self.command == "HEAD" else self.command
        try:
            self._guard()
            url = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(url.path)
            self.query = dict(urllib.parse.parse_qsl(url.query, keep_blank_values=True))
            if self.lan and not self._guard_lan(path):
                return None
            with who.acting(self.app.lan.person_of(self.device)):
                self._answer(method, path)
        except HttpError as e:
            self._fail(e.status, str(e), e.code)
        except NotFound as e:
            self._fail(404, str(e), "not_found")
        except LibraryError as e:
            self._fail(503, str(e), "library_" + e.state)
        except pick.CannotPick as e:
            self._fail(409, str(e), "cannot_pick")
        except BadEpub as e:
            self._fail(422, str(e), "bad_epub")
        except DownloadError as e:
            self._fail(409, str(e), "download")
        except PlaceError as e:
            self._fail(409, str(e), "place")
        except BadUpdate as e:
            self._fail(409, str(e), "update")
        except BadPrompt as e:
            self._fail(400, str(e), "bad_prompt")
        except (BadStory, BadList) as e:
            self._fail(400, str(e), "bad_story")
        except BadSource as e:
            self._fail(400, str(e), "bad_source")
        except BadHelper as e:
            self._fail(409, str(e), e.code)
        except BadHost as e:
            self._fail(400, str(e), "bad_host")
        except BadBring as e:
            self._fail(409, str(e), "bring")
        except NotReady as e:
            self._fail(503, str(e), "model_not_ready")
        except Superseded as e:
            self._fail(409, str(e), "superseded")
        except BadWord as e:
            self._fail(400, str(e), "bad_word")
        except BadName as e:
            self._fail(400, str(e), "bad_name")
        except BadPerson as e:
            self._fail(400, str(e), "bad_person")
        except BadChoice as e:
            self._fail(400, str(e), "bad_choice")
        except BadPlan as e:
            self._fail(400, str(e), "bad_plan")
        except BadSetting as e:
            self._fail(400, str(e), "bad_setting")
        except (ConnectionError, TimeoutError):
            self.close_connection = True  # 頁面關了或換頁，正常
        except Exception as e:  # noqa: BLE001 — 一個請求出錯不影響其他的，原因印出來
            traceback.print_exc()
            self._fail(500, tr("程式出錯：{0}: {1}", type(e).__name__, e), "crash")
        return None

    def _reply(self, out):
        self._drain()
        self.send_json(out)

    def _fail(self, status, message, code):
        self._drain()
        try:
            self.send_json({"error": code, "message": message}, status)
        except OSError:
            self.close_connection = True

    def _drain(self):
        """內容沒讀完就回應的話，剩下的會被當成下一個請求；直接關連線。"""
        if not self.body_read and (self.headers.get("Content-Length", "0") != "0" or self.headers.get("Transfer-Encoding")):
            self.close_connection = True

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = _handle


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    # Windows 的 SO_REUSEADDR 會讓兩個程式同時佔用同一個埠；Linux 要開才不會卡在 TIME_WAIT
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # 不走 HTTPServer.server_bind：它會反查主機名稱，有些電腦的 DNS 會讓啟動卡好幾秒
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def make_server(app, port=None):
    """port 沒給就用設定或預設值，被占用往後找，都不行就讓系統挑。"""
    if port is None:
        first = app.settings.get("port") or DEFAULT_PORT
        ports = [p for p in range(first, first + PORT_TRIES) if p < 65536] + [0]
    else:
        ports = [port]
    handler = type("BoundHandler", (Handler,), {"app": app})
    for p in ports:
        try:
            return Server(("127.0.0.1", p), handler)
        except OSError:
            if p == ports[-1]:
                raise
    return None


def serve_in_background(server):
    t = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    t.start()
    return t
