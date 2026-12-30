"""幫手那一邊：把這台電腦的模型借給主機。連上之後一直問有沒有事、做完送回去；書、提示詞都是主機給的，這裡什麼都不存。"""
import http.client
import json
import platform
import socket
import threading
import time
import urllib.parse

from . import vault
from .helpers import PROTOCOL, WAIT_S
from .lan import COOKIE, near
from .llm import Cancelled, Hung, ModelError
from .text import tr

SEND_S = 0.2                     # 寫出來的字多久送一次；沒有新字也送，主機才知道還在
AGAIN_S = (1, 2, 5, 10, 30)      # 連不上時等多久再試
REPLY_MAX = 4 << 20
OK_STATES = ("ready",)


class BadHost(ValueError):
    pass


class Refused(Exception):
    """主機說不行。"""
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


class Lost(Exception):
    """連不上。"""


def base_of(url):
    """使用者貼的網址 → (主機, 埠)。只連家裡的網路。"""
    text = str(url).strip()
    u = urllib.parse.urlsplit(text if "://" in text else f"http://{text}")
    try:
        host, port = u.hostname, u.port
    except ValueError:
        host = port = None
    if u.scheme != "http" or not host or not port:
        raise BadHost(tr("網址要像 http://192.168.1.20:43217，照主機的〔其他裝置〕上寫的打。"))
    try:
        address = socket.gethostbyname(host)
    except (OSError, UnicodeError) as e:
        raise BadHost(tr("找不到這個主機。")) from e
    if not near(address):
        raise BadHost(tr("只能連家裡同一個網路的主機。"))
    return address, port


class Hand:
    def __init__(self, app):
        self.app, self._lock = app, threading.RLock()
        self._token = ""
        self._turn = 0             # 開一次、關一次就加一，舊的執行緒看到就自己結束
        self._thread = None
        self.state, self.message, self.working = "off", "", False
        self._con = None

    # ---- 開關 ----
    @property
    def on(self):
        return self.state != "off"

    def snapshot(self):
        return {"state": self.state, "message": self.message, "working": self.working, "url": self._kept.get("url", ""), "share": self.lends}

    @property
    def _kept(self):
        return self.app.settings.get("helping")

    @property
    def lends(self):
        """給主機那邊全家用；False＝只給這台電腦的主人。"""
        return self._kept.get("share", True)

    def share(self, on):
        self.app.settings.update({"helping": {**self._kept, "share": on}})
        self.app.hub.send("hand", **self.snapshot())

    def resume(self):
        """開程式時：上次在幫忙就接著連。"""
        d = self.app.settings.get("helping")
        if not d.get("on"):
            return
        try:
            self._token = vault.unseal(d.get("sealed", "")) if d.get("sealed") else ""
        except vault.Locked:
            self._token = ""
        self._go() if self._token else self._set("error", tr("要重新配對主機。"))

    def pair(self, url, code):
        """用主機上的配對碼連上，之後就記得。"""
        host, port = base_of(url)
        try:
            status, d, headers = self._ask((host, port), "POST", "/api/pair", {"code": "".join(str(code).split()), "touch": False}, token="")
        except Lost as e:
            raise BadHost(tr("連不上主機：{0}", e)) from e
        if status != 200:
            raise BadHost(str(d.get("message") or status))
        got = next((c.split(";")[0].split("=", 1)[1] for c in headers.get_all("Set-Cookie") or [] if c.startswith(COOKIE + "=")), "")
        if not got:
            raise BadHost(tr("那個網址不是 graded-reader 的主機。"))
        self.stop()
        self._token = got
        self.app.settings.update({"helping": {"on": True, "url": f"http://{host}:{port}", "sealed": vault.seal(got), "share": self.lends}})
        self._go()

    def start(self):
        d = self.app.settings.get("helping")
        if not d.get("url") or not self._token:
            raise BadHost(tr("還沒跟主機配對。"))
        self.app.settings.update({"helping": {**d, "on": True}})
        self._go()

    def stop(self, forget=False):
        """先不要幫忙。手上那一批停掉，主機會給別台。"""
        d = self.app.settings.get("helping")
        self.close()
        if forget:
            self._token = ""
            self.app.settings.update({"helping": {}})
        elif d.get("on"):
            self.app.settings.update({"helping": {**d, "on": False}})
        self._set("off")

    def close(self):
        with self._lock:
            self._turn += 1
            thread, self._thread = self._thread, None
        if thread and thread is not threading.current_thread():
            thread.join(WAIT_S + 3)

    def _go(self):
        self.close()
        with self._lock:
            self._thread = threading.Thread(target=self._loop, args=(self._turn,), daemon=True)
        self._set("connecting", tr("正在連主機"))
        self._thread.start()

    def _set(self, state, message=""):
        if (state, message) != (self.state, self.message):
            self.state, self.message = state, message
            self.app.hub.send("hand", **self.snapshot())
            lent = state != "off"
            if lent != self.app.prep.lent:
                self.app.prep.lent = lent
                self.app.prep.changed()

    def _busy(self, on):
        self.working = on
        self.app.hub.send("hand", **self.snapshot())

    # ---- 跟主機講話 ----
    def _ask(self, where, method, path, body=None, token=None, timeout=WAIT_S + 10):
        con = http.client.HTTPConnection(*where, timeout=timeout)
        try:
            con.request(method, path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", "Cookie": f"{COOKIE}={self._token if token is None else token}"})
            r = con.getresponse()
            raw = r.read(REPLY_MAX + 1)
            d = json.loads(raw) if len(raw) <= REPLY_MAX else {}
            return r.status, d if isinstance(d, dict) else {}, r.headers
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise Lost(str(e) or type(e).__name__) from e
        finally:
            con.close()

    def _host(self, method, path, body=None):
        u = urllib.parse.urlsplit(self.app.settings.get("helping").get("url", ""))
        status, d, _ = self._ask((u.hostname, u.port), method, path, body)
        if status != 200:
            raise Refused(str(d.get("message") or status), d.get("error", ""))
        return d

    def _me(self):
        e = self.app.local
        if self.app.rewriter.wanted:
            return {"ready": False, "message": tr("那台電腦正在做自己的事"), "share": self.lends}
        return {"ready": e.state in OK_STATES, "message": "" if e.state in OK_STATES else e.message, "share": self.lends}

    def _loop(self, turn):
        tries, number = 0, ""
        while turn == self._turn:
            try:
                if not number:
                    if not self.app.local.model:  # 還沒載過模型：主機要知道是哪一個才能排
                        self._set("waiting", tr("這台電腦的模型還沒啟動。"))
                        time.sleep(1)
                        continue
                    model = self.app.local.model
                    number = self._host("POST", "/api/help/hello", {"protocol": PROTOCOL, "name": platform.node() or "PC", "model": model, **self._me()})["id"]
                    said = None
                tries, me = 0, self._me()
                if self.app.local.model != model:  # 換了模型：主機那邊要當成另一個
                    number = ""
                    continue
                if me != said:
                    self._host("POST", "/api/help/state", {"id": number, **me})
                    said = me
                self._set("ready" if me["ready"] else "waiting", "" if me["ready"] else me["message"])
                job = self._host("GET", f"/api/help/next?id={number}&wait={WAIT_S if me['ready'] else 2}").get("job")
                if job and turn == self._turn:
                    if self._work(number, job, turn):
                        said = None  # 主機聽到「現在不行」就先不派工作了：好了要再說一次
            except Refused as e:
                if e.code == "helper_gone":
                    number = ""
                    time.sleep(0.2)
                elif e.code in ("pair", "helper_version", "forbidden"):  # 再試也一樣
                    return self._set("error", str(e))
                else:
                    number, tries = "", self._rest(turn, tries, str(e))
            except Lost as e:
                number, tries = "", self._rest(turn, tries, str(e))
        if number:
            try:
                self._host("POST", "/api/help/bye", {"id": number})
            except (Refused, Lost):
                pass

    def _rest(self, turn, tries, why):
        self._set("connecting", tr("連不上主機，過一會再試。（{0}）", why))
        end = time.monotonic() + AGAIN_S[min(tries, len(AGAIN_S) - 1)]
        while turn == self._turn and time.monotonic() < end:
            time.sleep(0.1)
        return tries + 1

    def _work(self, number, job, turn):
        """做一件，邊寫邊送。另一條執行緒負責送：沒有新字時主機也要知道還在。"""
        call = self.app.local.call(job["messages"], int(job["max_tokens"]), {"temperature": float(job.get("temperature", 0.3))})
        box, over, end = [], threading.Event(), {}
        self._busy(True)

        def send():
            """主機說不用了、連不上、這邊關了：停手。"""
            while True:
                last = over.wait(SEND_S)
                n = len(box)
                text = "".join(box[:n])
                try:
                    go = self._host("POST", "/api/help/said", {"id": number, "job": job["id"], "text": text, **(end if last else {})}).get("go")
                except (Refused, Lost):
                    go = False
                del box[:n]
                if last:
                    return
                if not go or turn != self._turn:
                    call.cancel()
                    return
                if self.app.rewriter.wanted and not end:  # 自己的電腦先做自己的事。最後那一次還是要送，主機才不會一直等
                    end.update(error=tr("那台電腦正在做自己的事"), down=True)
                    call.cancel()
        sender = threading.Thread(target=send, daemon=True)
        sender.start()
        step = self.app.journal.step("替主機寫")
        try:
            for piece in call.stream():
                box.append(piece)
            end.update(finish=call.finish)
        except Cancelled:
            end.setdefault("finish", "cancelled")
        except ModelError as e:
            end.update(error=str(e), down=False)
            if isinstance(e, Hung):
                self.app.local.hung()
        except Exception as e:  # noqa: BLE001 — 主機一定要收到一個結果，不然會一直等
            end.update(error=f"{type(e).__name__}: {e}", down=True)
        finally:
            end.update(done=True, timings=call.timings)
            over.set()
            sender.join(WAIT_S + 12)
            step.end("中斷" if call.cancelled else "完成" if call.finish else "失敗")
            self._busy(False)
        return bool(end.get("down"))
