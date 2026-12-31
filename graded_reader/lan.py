"""同一個 Wi-Fi 的其他裝置。另外開一個埠聽區域網路，本機那個（127.0.0.1）完全不動。

沒配對過的只看得到輸入配對碼的頁面；配對後裝置拿一年的 cookie，資料庫只存雜湊。
其他裝置能用的網址一條一條列在 ALLOW，沒列的都不行，所以新增網址時預設是關的。"""
import hashlib
import ipaddress
import json
import math
import re
import secrets
import socket
import threading
import time

from . import nas, who
from .settings import PERSONAL, SPEC, BadSetting, check, old_script
from .text import tr

PORT = 43217
PORT_TRIES = 20
COOKIE = "gr_device"
COOKIE_S = 365 * 86400
INVITE_S = 600         # 配對碼與 QR 多久失效；對話框開著時會自己換新的
WRONG_MAX, LOCK_S = 10, 600
SEEN_EVERY_S = 60
PASS_S, PASSES = 60, 20

ALLOW = [(m, re.compile(p)) for m, p in [
    ("GET", r"/|/read/\d+|/words|/review"),
    ("GET", r"/api/(status|packs|settings|shelf|calibre/books|calibre/books/\d+/cover|prep|dict|words|words/removed|words/\d+|sentences|sentences/removed|sentences/review|study|mix/words|review|review/count|lists|story|story/options|events|rewrite/stats)"),
    ("PUT", r"/api/settings"), ("POST", r"/api/settings/reset"),
    ("POST", r"/api/shelf|/api/shelf/file|/api/shelf/\d+/restore"), ("DELETE", r"/api/shelf/\d+|/api/books/\d+/made/[A-Za-z0-9+.@~-]+"), ("GET", r"/api/shelf/removed"),  # 清空回收桶只能在電腦上
    ("GET", r"/api/books/\d+(/cover|/file\.epub|/names)?"), ("POST", r"/api/books/\d+/(open|names|made/[A-Za-z0-9+.@~-]+/restore)"), ("PUT", r"/api/books/\d+/(state|prep)"),
    ("GET", r"/api/reader/book/\d+"), ("PUT", r"/api/reader/book/\d+/(navhist|bookmark/[\w-]{1,80})"), ("DELETE", r"/api/reader/book/\d+/bookmark/[\w-]{1,80}"),
    ("POST", r"/api/text/split|/api/rewrite/(get|redo)|/api/ask/(sense|sentence)|/api/feedback"), ("PUT", r"/api/rewrite/plan|/api/prep"),
    ("POST", r"/api/sentences|/api/sentences/(look|state|grade|undo)|/api/sentences/\d+/why|/api/words|/api/words/state|/api/words/\d+/(restore|explain)|/api/lists|/api/lists/look|/api/lists/\d+/restore|/api/review|/api/review/undo|/api/review/more|/api/story|/api/story/\d+/(done|undo|skip|keep|zh)"), ("PUT", r"/api/story/\d+|/api/story/ahead|/api/lists/\d+"), ("DELETE", r"/api/words/\d+|/api/lists/\d+"),
    ("POST", r"/api/help/(hello|state|said|bye)"), ("GET", r"/api/help/next"),
    ("GET", r"/api/prompts"), ("POST", r"/api/prompts|/api/prompts/try"), ("DELETE", r"/api/books/\d+/own/[A-Za-z0-9+.@~-]+"), ("POST", r"/api/books/\d+/own/[A-Za-z0-9+.@~-]+/(restore|share|unshare)"),
    ("POST", r"/api/pass|/api/bring/(start|finish|stop)"), ("GET", r"/api/bring"), ("PUT", r"/api/bring/file"),   # 搬資料只收第 1 個人的裝置，在 server.py 擋
    ("GET", r"/api/setfile"), ("POST", r"/api/setfile/(take|look|put|undo)"),   # 外部 API 那一類只給管理者，在 setfile.py 擋
    ("POST", r"/api/engine/(start|pause)|/api/notice/\d+/seen"),
]]
OPEN = re.compile(r"/pair|/text\.js|/api/pair|/(ui|web|old)/.+|/icon/\d+-[0-9a-f]{24}\.png")  # 還沒配對也能拿：配對頁、畫面上的字、本來就公開的程式檔，以及網址猜不到的主畫面圖示

# 每台裝置各自記的設定；其他的共用
OWN = {k for k in SPEC if k.startswith(("compare_", "key_"))} | {"reader", "sides", "alone", "mode", "single", "tips_seen", "shelf_sort", "shelf_lang", "shelf_fold", "library_fold", "shelf_rows", "library_rows", "shelf_hide", "review_way", "review_type", "hover_sentence", "script"}
OWN_FRESH = {"reader", "review_type", "tips_seen"}  # 第一次用時不沿用電腦的：電腦大螢幕的排版放到平板、手機上不合適
SHARED = {"levels", "versions", "pages_first", "pages_stock", "near_levels", "near_pages", "dwell_ms", "batch_words", "retries", "prep", "mark_seconds",
          "redo_on_back", "mix_ratio", "mix_line", "review_day", "story_genres", "story_size", "auto_add"}
HIDDEN = {k for k in SPEC if k.endswith("_path")} | {"port", "helping", "follow_host", "brought"}


def addresses():
    """這台電腦在區域網路上的位址，最可能的在前。"""
    out = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # 不會真的送出東西，只是問系統會從哪個位址出去
            out.append(s.getsockname()[0])
        except OSError:
            pass
    try:
        out += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return [a for a in dict.fromkeys(out) if near(a) and not ipaddress.ip_address(a).is_loopback]


def near(address):
    """家裡的位址：私人網段。169.254 是沒拿到位址時系統自己編的，連不到。"""
    try:
        a = ipaddress.ip_address(address)
    except ValueError:
        return False
    return a.is_loopback or a.is_private and not a.is_link_local


def device_name(agent, touch):
    for want, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Macintosh", "iPad" if touch else "Mac"), ("Windows", "Windows"), ("CrOS", "Chromebook"), ("Linux", "Linux")):
        if want in agent:
            break
    else:
        name = tr("裝置")
    for want, browser in (("Aloha", "Aloha"), ("Edg", "Edge"), ("Firefox", "Firefox"), ("FxiOS", "Firefox"), ("SamsungBrowser", "Samsung"), ("CriOS", "Chrome"), ("Chrome", "Chrome"), ("Safari", "Safari")):
        if want in agent:
            return tr("{0}（{1}）", name, browser)
    return name


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Lan:
    def __init__(self, app, make):
        """make(port)：開一個聽區域網路的伺服器。"""
        self.app, self.db, self.make = app, app.db, make
        self._lock = threading.RLock()
        self.server, self.error = None, ""
        self._invites = {}        # 每個人一組配對碼：{是誰的: {key, code, until}}
        self._door = None         # 沒有螢幕的主機（nas.py）：寫在紀錄裡、給管理者用的那一組
        self._passes = {}         # 配對過的電腦替自己的瀏覽器要的：{鑰匙: (是誰的, 到什麼時候, 排版這些設定)}
        self._wrong, self._locked = 0, 0.0
        self._seen, self._cache, self._owner = {}, {}, {}   # _owner：裝置 → 是誰的
        self.reading = 0          # 其他裝置現在開著幾頁

    # ---- 開關 ----
    @property
    def on(self):
        return self.server is not None

    def start(self):
        with self._lock:
            if self.server:
                return
            self.error = ""
            for port in [*range(PORT, PORT + PORT_TRIES), 0]:
                try:
                    self.server = self.make(port)
                    break
                except OSError as e:
                    self.error = tr("開不起來：{0}", e)
            if self.server:
                self.error = ""
                threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()

    def host(self, port):
        """沒有螢幕的主機：這個埠就是唯一的門，一直開著；開不起來就講出來，不換別的埠（對外的埠是 Docker 設定好的）。"""
        with self._lock:
            self.server = self.make(port)
            threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()
            self.door()

    def alone(self):
        """管理者還沒有任何一台裝置。"""
        return not self.db.one("SELECT 1 FROM device WHERE person=?", (who.FIRST,))

    def door(self):
        """給管理者的配對碼，寫在容器的紀錄。還沒有他的裝置時一直有效；有了就跟平常一樣 10 分鐘，每次啟動印一次，換了裝置、清掉瀏覽器才進得來。"""
        with self._lock:
            alone = self.alone()
            self._door = {**self._new(), "until": math.inf if alone else time.time() + INVITE_S}
            nas.announce(self._door["code"], alone, self.server.server_port)

    def stop(self):
        with self._lock:
            server, self.server, self._invites, self._door = self.server, None, {}, None
        if server:
            server.shutdown()
            server.server_close()

    def set(self, on):
        self.app.settings.update({"lan": on})
        self.start() if on else self.stop()
        self.app.hub.send("lan")

    # ---- 配對 ----
    def _new(self):
        used = {i["code"] for i in [*self._invites.values(), *([self._door] if self._door else [])]}
        code = next(c for c in iter(lambda: f"{secrets.randbelow(10**6):06}", "") if c not in used)
        return {"key": secrets.token_urlsafe(16), "code": code, "until": time.time() + INVITE_S}

    def _fresh(self, person):
        self._invites[person] = self._new()
        return self._invites[person]

    def invite(self, person=who.FIRST):
        """用這一組配對的裝置就是這個人的。"""
        with self._lock:
            if not self.on:
                return None
            i = self._invites.get(person)
            return i if i and i["until"] - time.time() > INVITE_S / 2 else self._fresh(person)

    def uninvite(self):
        with self._lock:
            self._invites = {}

    def pass_for(self, device, settings):
        """配對過的電腦（join.py）替它的瀏覽器要一把鑰匙：同一個人的、一分鐘內用一次。settings＝那台的閱讀排版，配對時跟著過去。"""
        now, key, ok = time.time(), secrets.token_urlsafe(16), {}
        for k, v in settings.items():
            if k in OWN:
                try:
                    ok[k] = check(k, v)
                except BadSetting:
                    pass   # 那台的版本不一樣：這一項照主機預設的
        with self._lock:
            live = [(k, p) for k, p in self._passes.items() if p[1] > now]
            self._passes = {**dict(live[-PASSES + 1:]), key: (self.person_of(device), now + PASS_S, ok)}
        return key

    def _admit(self, person, agent, touch, settings=None):
        """收下這台裝置。"""
        token, name, now = secrets.token_urlsafe(32), device_name(agent, touch), time.time()
        device = self.db.run("INSERT INTO device(hash,name,added_at,seen_at,person) VALUES(?,?,?,?,?)", (_hash(token), name, now, now, person))
        if settings:
            self.put(device, settings)
        return token, name

    def pair(self, key, code, agent, touch):
        """成功回傳 (cookie, 名字)；不成功回傳要給使用者看的原因。"""
        now = time.time()
        with self._lock:
            person, until, settings = self._passes.pop(key, (0, 0, None)) if key else (0, 0, None)
            if until > now:
                got = self._admit(person, agent, touch, settings)
                self.app.hub.send("lan")
                return got
            live = [(p, i) for p, i in [*self._invites.items(), *([(who.FIRST, self._door)] if self._door else [])] if i["until"] > now]
            what, said = ("key", key) if key else ("code", code)
            person, used = next(((p, i) for p, i in live if secrets.compare_digest(said.encode(), i[what].encode())), (None, None))
            if key:
                if person is None:
                    return tr("這個 QR code 已經失效了，回電腦重新打開〔其他裝置〕再掃一次。")
            else:
                if now < self._locked:
                    return tr("猜錯太多次，{0} 分鐘後再試，或改用掃 QR code。", int((self._locked - now) // 60) + 1)
                if not live:
                    return tr("請管理者打開書架的〔其他裝置〕，才能配對。管理者自己進不來的話，重新啟動容器，配對碼在容器的紀錄裡。") if self.app.nas else tr("電腦上的〔其他裝置〕要開著，才能配對。")
                if person is None:
                    self._wrong += 1
                    if self._wrong >= WRONG_MAX:
                        self._wrong, self._locked = 0, now + LOCK_S
                        for p, i in live:
                            self.door() if i is self._door else self._fresh(p)
                    return tr("配對碼不對，看電腦上現在顯示的那一組。")
            self._wrong = 0
            token, name = self._admit(person, agent, touch)
            if used is self._door:
                self._door = None
            else:
                self._fresh(person)  # 一組只能用一次
        self.app.hub.send("lan")
        return token, name

    def known(self, token):
        """這個 cookie 是哪台裝置；不認得是 None。"""
        if not token or len(token) > 100:
            return None
        h = _hash(token)
        with self._lock:
            if h not in self._cache:
                r = self.db.one("SELECT id FROM device WHERE hash=? AND person IN (SELECT id FROM person WHERE gone_at IS NULL)", (h,))
                if not r:
                    return None  # 亂猜的不留在記憶體
                self._cache[h] = r["id"]
            i, now = self._cache[h], time.time()
            if now - self._seen.get(i, 0) > SEEN_EVERY_S:
                self._seen[i] = now
                self.db.run("UPDATE device SET seen_at=? WHERE id=?", (now, i))
            return i

    def person_of(self, device):
        """這台裝置是誰的。就在這台電腦上的是第 1 個人。"""
        with self._lock:
            if device not in self._owner:
                r = self.db.one("SELECT person FROM device WHERE id=?", (device,)) if device else None
                self._owner[device] = r["person"] if r else who.FIRST
            return self._owner[device]

    def people_changed(self):
        """有人被移除、復原：他的裝置重新認一次。"""
        with self._lock:
            self._cache, self._owner = {}, {}
            here = who.everyone(self.db)
            self._invites = {p: i for p, i in self._invites.items() if p in here}
        self.app.hub.send("lan")

    def remove(self, device):
        with self._lock:
            self.db.run("DELETE FROM device WHERE id=?", (device,))
            self._cache = {h: i for h, i in self._cache.items() if i != device}
            self._owner.pop(device, None)
            if self.app.nas and self.server and self.alone():
                self.door()   # 管理者的最後一台也移除了：不印的話就再也進不來
        self.app.hub.send("lan")

    def welcome(self, device, server):
        """連著的這一條還能不能用：區域網路關了、裝置被移除就不行。"""
        with self._lock:
            return self.server is server and self.db.one("SELECT 1 FROM device WHERE id=? AND person IN (SELECT id FROM person WHERE gone_at IS NULL)", (device,)) is not None

    def info(self, base=""):
        """base＝沒有螢幕的主機：現在這個頁面用的網址。容器只看得到自己裡面的位址，不能拿來給別人連。"""
        port = self.server.server_port if self.server else 0
        return {"on": self.on, "error": self.error, "urls": ([base] if base else [f"http://{a}:{port}/" for a in addresses()]) if self.on else [],
                "devices": self.db.all("SELECT id, name, added_at, seen_at, person FROM device WHERE person IN (SELECT id FROM person WHERE gone_at IS NULL) ORDER BY seen_at DESC")}

    # ---- 各自的設定 ----
    def settings(self, device, whole=False):
        """whole＝沒有螢幕的主機上管理者的裝置：電腦上看得到的都要看得到。"""
        mine = {r["key"]: json.loads(r["value"]) for r in self.db.all("SELECT key, value FROM device_setting WHERE device_id=?", (device,))}
        script = None if "script" in mine else old_script(mine.get("reader") or {})
        if script:
            mine["script"] = script
            self.put(device, {"script": script})
        out = {k: v for k, v in self.app.settings.all().items() if whole or k not in HIDDEN}
        if {"compare_left", "compare_right"} & mine.keys():
            out["sides"] = {}  # 這台以前自己選過左右：照這台的，不要被電腦上每種語言的蓋過去
        if "single" in mine:
            out["alone"] = {}  # 單頁看什麼也一樣
        return {**out, **{k: SPEC[k]["default"] for k in OWN_FRESH}, **{k: v for k, v in mine.items() if k in OWN}}

    def split(self, keys):
        """要改的設定分成 (這台裝置自己的, 這個人的或全家的)；有不能改的就回傳它。全家的只有第 1 個人能改。"""
        ours = SHARED if who.me() == who.FIRST else SHARED & PERSONAL
        bad = next((k for k in keys if k not in OWN and k not in ours), None)
        return bad, [k for k in keys if k in OWN], [k for k in keys if k in SHARED]

    def put(self, device, changes):
        with self.db.tx():
            for k, v in changes.items():
                self.db.run("INSERT INTO device_setting VALUES(?,?,?) ON CONFLICT(device_id,key) DO UPDATE SET value=excluded.value", (device, k, json.dumps(v, ensure_ascii=False)))

    def reset(self, device, keys):
        for k in keys:
            self.db.run("DELETE FROM device_setting WHERE device_id=? AND key=?", (device, k))

    def veil(self, text):
        """送給其他裝置的內容裡，電腦上的路徑換掉（錯誤訊息裡會有）。"""
        paths = {*(self.app.settings.get(k) for k in HIDDEN if k.endswith("_path")), str(self.app.folder), str(self.app.place.data)}
        for p in sorted(paths, key=len, reverse=True):  # 長的先換，不然換掉資料夾後會剩下檔名
            if p and len(p) > 3:
                text = text.replace(json.dumps(p, ensure_ascii=False)[1:-1], tr("（電腦上的檔案）"))
        return text
