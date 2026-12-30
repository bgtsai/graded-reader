"""這台電腦怎麼用：自己用，或連到家裡的主機（NAS、另一台一直開著的電腦）。只在 PC 上有。

連到主機＝打開小程式就去主機的書架；這台自己的資料原封不動，改回來就看得到。跟主機說話用 hand.py 配對時拿到的通行碼，
所以「看主機的書」和「幫忙跑模型」共用一次配對，但各自開關。瀏覽器另外要一張自己的 cookie：請主機開一次性的鑰匙（/api/pass），由頁面帶過去。
把這台的資料搬到主機也在這裡，主機那一邊是 bring.py。"""
import http.client
import json
import shutil
import sqlite3
import threading
import time
import urllib.parse

from . import place
from .bring import PROTOCOL, STAY, files_of
from .hand import BadHost, Lost, Refused
from .lan import COOKIE, OWN
from .paths import DB
from .text import tr

OUT = "outgoing"
SLOW_S = 600           # 主機核對、升級資料庫最多等多久
BACK_S = 90            # 換上之後主機重開，最多等多久
EVERY_S = 0.5
CHUNK = 1 << 18


class Stopped(Exception):
    pass


class Unsure(Exception):
    """資料都傳過去了，但不知道換上了沒有：不能說主機沒有變。"""


class Join:
    def __init__(self, app):
        self.app, self.aside, self.held = app, False, False   # aside＝這次先看這台自己的；held＝模型是因為連到主機才沒載入
        self._lock, self._stop, self._thread, self._told, self._n = threading.Lock(), threading.Event(), None, 0, 0
        self.state, self.message, self.done, self.total = "idle", "", 0, 0

    # ---- 用哪一邊 ----
    @property
    def url(self):
        return self.app.settings.get("helping").get("url", "")

    @property
    def on(self):
        return not self.app.nas and self.app.settings.get("follow_host") and bool(self.url)

    @property
    def away(self):
        """現在看的是主機的：這台自己的書先不處理。"""
        return self.on and not self.aside

    def _changed(self):
        self.app.hand.lend()
        self.app.hub.send("host", **self.info())

    def join(self, url="", code=""):
        """連到主機。配對過就不用再輸入。"""
        if url or code or not self.url:
            self.app.hand.pair(url, code)
        self.app.settings.update({"follow_host": True})
        self.aside = False
        self._changed()

    def leave(self):
        """只用這台。配對留著，幫忙照舊。"""
        self.app.settings.update({"follow_host": False})
        self.aside = False
        if self.held:
            self.held = False
            self.app.start_engine()
        self._changed()

    def look_here(self, here):
        """here＝這次先看這台自己的。下次開程式還是去主機。"""
        if here != self.aside:
            self.aside = here
            self._changed()

    def open(self):
        """主機的網址。帶一把一次性的鑰匙：這個瀏覽器還沒配對過才會用到，用的時候閱讀的排版跟著過去。"""
        mine = {k: self.app.settings.get(k) for k in OWN if self.app.settings.has(k)}
        return f"{self.url}/pair#~{self._ask('POST', '/api/pass', {'settings': mine})['key']}"

    def _ask(self, method, path, body=None, timeout=20):
        try:
            return self.app.hand.host(method, path, body, timeout)
        except Lost as e:
            raise BadHost(tr("{0} 沒有回應。主機可能關著，或這台不在同一個網路。", self.where)) from e
        except Refused as e:
            raise BadHost(tr("主機不認得這台電腦了，要重新配對。") if e.code == "pair" else tr("主機的程式比較舊，請更新主機。") if e.code in ("forbidden", "not_found") else str(e)) from e

    @property
    def where(self):
        return urllib.parse.urlsplit(self.url).netloc

    # ---- 給頁面看 ----
    def own(self):
        """這台自己有什麼。"""
        one = lambda sql: self.app.db.one(f"SELECT count(*) AS n FROM {sql}")["n"]  # noqa: E731
        return {"books": one("our_book WHERE on_shelf=1"), "words": one("word WHERE removed_at IS NULL"),
                "size": place.db_size(self.app.place.data) + sum(p.stat().st_size for _, p in self._files())}

    def snapshot(self):
        return {"state": self.state, "message": self.message, "done": self.done, "total": self.total, "n": self._n}

    def info(self):
        return {"on": self.on, "url": self.url, "aside": self.aside, "helping": self.app.hand.on, "own": self.own(), "move": self.snapshot()}

    def _files(self):
        return files_of(self.app.place, self.app.folder / "packs")

    # ---- 搬到主機 ----
    def look(self):
        """主機是不是空的、能不能搬。"""
        if not self.url:
            raise BadHost(tr("還沒跟主機配對。"))
        d = self._ask("GET", "/api/bring")
        return {"has": d["has"], "empty": not any(d["has"].values()), "own": self.own()}

    @property
    def busy(self):
        return self.state == "running"

    def move(self):
        with self._lock:
            if self.busy:
                return
            self._stop.clear()
            self.done, self.total = 0, max(1, self.own()["size"])
            self._set("running", tr("整理這台的資料"))
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        t = self._thread
        if t and t is not threading.current_thread():
            t.join(15)

    def _set(self, state, message):
        self.state, self.message, self._told, self._n = state, message, time.monotonic(), self._n + 1
        self.app.hub.send("joining", **self.snapshot())

    def _tick(self, n):
        if self._stop.is_set():
            raise Stopped
        self.done = min(self.total, self.done + n)
        if time.monotonic() - self._told > EVERY_S:
            self._set("running", tr("正在搬到主機，可以照常看書"))

    def _run(self):
        box, number, own = self.app.place.data / OUT, "", {}
        try:
            shutil.rmtree(box, ignore_errors=True)
            with self.app.books.hold():   # 資料庫和書檔要是同一個時候的
                self.app.db.copy(box / DB)
                files, own = [(DB, box / DB), *self._files()], self.own()
            want = []
            for name, path in files:
                self._tick(0)
                want.append({"name": name, "size": path.stat().st_size, "sha256": place._digest(path).hex()})
            d = self._ask("POST", "/api/bring/start", {"protocol": PROTOCOL, "version": self.app.db.version, "files": want}, SLOW_S)
            number, need, sizes = d["id"], set(d["need"]), {w["name"]: w["size"] for w in want}
            self.total, self.done = max(1, sum(sizes.values())), sum(s for n, s in sizes.items() if n not in need)   # 上次傳到一半的不用重傳
            for name, path in files:
                if name in need:
                    self._send(number, name, path, sizes[name])
            self._set("running", tr("主機正在核對、換上"))
            settings = {k: v for k, v in self.app.settings.all().items() if k not in STAY and self.app.settings.has(k)}
            try:
                back = self.app.hand.host("POST", "/api/bring/finish", {"id": number, "settings": settings}, SLOW_S)["restarting"]
            except Lost:   # 回應沒收到，可能已經在換了
                back = True
            number = ""
            self._wait(own, back)
        except Stopped:
            self._set("idle", tr("停下來了。主機沒有變，這台的也沒有少。"))
        except Unsure as e:
            self._set("error", str(e))
        except (OSError, sqlite3.Error, BadHost, Lost, Refused, place.PlaceError) as e:
            self._set("error", tr("沒有搬成：{0}。主機沒有變，這台的也沒有少。", place.why(e)))
        else:
            self.done = self.total
            keys = self.app.db.one("SELECT 1 FROM source WHERE removed_at IS NULL AND sealed<>''")
            self._set("done", tr("搬好了：{0} 本書、{1} 個單字。這台原本的還留著，之後不會跟著主機變。", own["books"], own["words"]) + (tr("外部 API 的金鑰要在主機上重新填。") if keys else ""))
        finally:
            shutil.rmtree(box, ignore_errors=True)
            if number:
                try:
                    self._ask("POST", "/api/bring/stop", {"id": number})
                except BadHost:
                    pass   # 主機下次開程式會自己清掉

    def _send(self, number, name, path, size):
        """一個檔。邊讀邊送，不整個放進記憶體。"""
        u = urllib.parse.urlsplit(self.url)
        con = http.client.HTTPConnection(u.hostname, u.port, timeout=60)
        try:
            con.putrequest("PUT", f"/api/bring/file?{urllib.parse.urlencode({'id': number, 'name': name})}")
            for k, v in (("Content-Length", str(size)), ("Content-Type", "application/octet-stream"), ("Cookie", f"{COOKIE}={self.app.hand.token}")):
                con.putheader(k, v)
            con.endheaders()
            with open(path, "rb") as f:
                while chunk := f.read(CHUNK):
                    con.send(chunk)
                    self._tick(len(chunk))
            r = con.getresponse()
            raw = r.read(1 << 16)
            if r.status != 200:
                raise BadHost(str(json.loads(raw).get("message") or r.status))
        except (OSError, http.client.HTTPException, ValueError) as e:
            if isinstance(e, BadHost):
                raise
            raise BadHost(tr("傳到一半斷線了")) from e
        finally:
            con.close()

    def _wait(self, own, restarting):
        """主機重開、換上之後，數過本數一樣才說搬好了。"""
        end = time.monotonic() + (BACK_S if restarting else 0)
        while True:
            try:
                has = self.app.hand.host("GET", "/api/bring")["has"]
                if (has["books"], has["words"]) == (own["books"], own["words"]):
                    return
            except (Lost, Refused):
                pass
            if time.monotonic() > end:
                raise Unsure(tr("資料已經傳過去，但主機還沒有換上。到主機的書架看看，書都在就是好了。"))
            time.sleep(0.5)
