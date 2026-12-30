"""幫手那一邊：把這台電腦的模型借給主機。連上之後一直問有沒有事、做完送回去；書、提示詞都是主機給的，這裡什麼都不存。"""
import http.client
import json
import pathlib
import platform
import socket
import threading
import time
import urllib.parse

from . import vault, who
from .carry import SPLIT
from .helpers import PROTOCOL, WAIT_S
from .lan import COOKIE, near
from .llm import Cancelled, Down, Hung, ModelError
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
        self._engine = None        # 借出去的是哪一個

    # ---- 開關 ----
    @property
    def on(self):
        return self.state != "off"

    def snapshot(self):
        return {"state": self.state, "message": self.message, "working": self.working, "url": self._kept.get("url", ""), "share": self.lends, "source": self.source}

    @property
    def _kept(self):
        return self.app.settings.get("helping")

    @property
    def lends(self):
        """給主機那邊全家用；False＝只給這台電腦的主人。"""
        return self._kept.get("share", True)

    @property
    def source(self):
        """借哪一個：0＝這台電腦的模型，其他＝自己的外部 API（sources.py 的編號）。金鑰不給主機，由這台去呼叫，所以只替自己做。"""
        return self._kept.get("source", 0)

    def choices(self):
        """現在能拿來幫忙的：這台裝好的模型檔（正在用的那個、和放模型的資料夾裡的），再來是填好金鑰的外部 API。"""
        now, out = self.app.settings.get("model_path"), []
        for folder in dict.fromkeys([*([pathlib.Path(now).parent] if now else []), pathlib.Path(self.app.settings.get("download_path") or self.app.place.models)]):
            for p in sorted(folder.glob("*.gguf")) if folder.is_dir() else []:
                cut = SPLIT.fullmatch(p.name)
                if p not in out and "mmproj" not in p.name.lower() and (not cut or p.name == next(x.name for x in sorted(folder.glob("*.gguf")) if (m := SPLIT.fullmatch(x.name)) and m.groups() == cut.groups())):   # 分成好幾個檔的只列第一個；mmproj 是看圖用的附件
                    out.append(p)
        return [{"source": 0, "model": str(p), "name": p.name, "size": p.stat().st_size, "pace": self.app.local.pace(str(p)), "now": not self.source and now != "" and p == pathlib.Path(now)} for p in out] + [
            {"source": s["id"], "model": s["model"], "name": s["name"], "url": s["url"], "now": s["id"] == self.source} for s in self.app.sources.rows() if self.app.sources.key(s)[0]]

    def use(self, number, model=""):
        """換成用哪一個幫忙。model＝這台的哪一個模型檔：顯示卡一次只放得下一個，所以這台自己看書也跟著換。"""
        if number and not self.app.sources.row(number):
            raise BadHost(tr("這一組已經不在了。"))
        if model and not number and model != self.app.settings.get("model_path"):
            if model not in [c["model"] for c in self.choices() if not c["source"]]:
                raise BadHost(tr("找不到那個模型檔。"))
            self.app.settings.update({"model_path": model})
            if not self.app.engine.outside:
                self.app.start_engine()
        self.app.settings.update({"helping": {**self._kept, "source": number}})
        self._go() if self.on else self.app.hub.send("hand", **self.snapshot())

    def source_changed(self, number):
        """那一組外部 API 改過或移除了。"""
        if number == self.source:
            self.use(number if self.app.sources.row(number) else 0)

    def _pick(self):
        """要借出去的模型。外部 API 另外開一個，跟這台自己在用的分開算能不能用。"""
        if not self.source:
            return self.app.local
        e = self.app.sources.remote(self.source, lambda: None)
        if e:
            e.start()
        return e

    def share(self, on):
        self.app.settings.update({"helping": {**self._kept, "share": on}})
        self.app.hub.send("hand", **self.snapshot())

    def resume(self):
        """開程式時：上次在幫忙就接著連。沒在幫忙也要拿出通行碼：看主機的書（join.py）、之後再按〔開始幫忙〕都要用。"""
        d = self.app.settings.get("helping")
        try:
            self._token = vault.unseal(d.get("sealed", "")) if d.get("sealed") else ""
        except vault.Locked:
            self._token = ""
        self.lend()
        if d.get("on"):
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
        self.app.settings.update({"helping": {"on": True, "url": f"http://{host}:{port}", "sealed": vault.seal(got), "share": self.lends, "source": self.source}})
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
            self.app.settings.update({"helping": {}, "follow_host": False})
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
        self.lend()

    def lend(self):
        """這台自己的背景處理要不要先停：模型借出去了，或現在看的是主機的書。"""
        lent = self.state != "off" and not self.source or self.app.join.away   # 借的是外部 API 時，這台的模型還是自己的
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

    @property
    def token(self):
        return self._token

    def host(self, method, path, body=None, timeout=WAIT_S + 10):
        u = urllib.parse.urlsplit(self.app.settings.get("helping").get("url", ""))
        status, d, _ = self._ask((u.hostname, u.port), method, path, body, timeout=timeout)
        if status != 200:
            raise Refused(str(d.get("message") or status), d.get("error", ""))
        return d

    def _me(self):
        e = self._engine
        if e.outside:   # 可以跟自己的事同時做，不用停手
            return {"ready": e.state in OK_STATES, "message": "" if e.state in OK_STATES else e.message, "share": False, "outside": True}
        if self.app.rewriter.wanted:
            return {"ready": False, "message": tr("那台電腦正在做自己的事"), "share": self.lends}
        return {"ready": e.state in OK_STATES, "message": "" if e.state in OK_STATES else e.message, "share": self.lends}

    def _loop(self, turn):
        tries, number, e = 0, "", self._pick()
        if not e:
            return self._set("error", tr("這一組已經不在了。"))
        self._engine = e
        while turn == self._turn:
            try:
                if not number:
                    if not e.model:  # 還沒載過模型：主機要知道是哪一個才能排
                        self._set("waiting", tr("這台電腦的模型還沒啟動。"))
                        time.sleep(1)
                        continue
                    model = e.model
                    d = self.host("POST", "/api/help/hello", {"protocol": PROTOCOL, "name": platform.node() or "PC", "model": model, **self._me()})
                    number, said = d["id"], None
                    if e.outside and d.get("outside") is not True:   # 舊的主機會當成不用錢的，一直派工作過來
                        self.host("POST", "/api/help/bye", {"id": number})
                        return self._set("error", tr("主機的程式比較舊，請更新主機。"))
                tries, me = 0, self._me()
                if e.model != model:  # 換了模型：主機那邊要當成另一個
                    number = ""
                    continue
                if me != said:
                    self.host("POST", "/api/help/state", {"id": number, **me})
                    said = me
                self._set("ready" if me["ready"] else "waiting", "" if me["ready"] else me["message"])
                job = self.host("GET", f"/api/help/next?id={number}&wait={WAIT_S if me['ready'] else 2}").get("job")
                if job and turn == self._turn:
                    if self._work(number, job, turn):
                        said = None  # 主機聽到「現在不行」就先不派工作了：好了要再說一次
            except Refused as x:
                if x.code == "helper_gone":
                    number = ""
                    time.sleep(0.2)
                elif x.code in ("pair", "helper_version", "forbidden"):  # 再試也一樣
                    return self._set("error", str(x))
                else:
                    number, tries = "", self._rest(turn, tries, str(x))
            except Lost as x:
                number, tries = "", self._rest(turn, tries, str(x))
        if number:
            try:
                self.host("POST", "/api/help/bye", {"id": number})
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
        engine = self._engine
        call = engine.call(job["messages"], int(job["max_tokens"]), {"temperature": float(job.get("temperature", 0.3)), "kind": str(job.get("kind", ""))[:40], "words": int(job.get("words", 0)), "person": who.FIRST})
        box, over, end = [], threading.Event(), {}
        self._busy(True)

        def send():
            """主機說不用了、連不上、這邊關了：停手。"""
            while True:
                last = over.wait(SEND_S)
                n = len(box)
                text = "".join(box[:n])
                try:
                    go = self.host("POST", "/api/help/said", {"id": number, "job": job["id"], "text": text, **(end if last else {})}).get("go")
                except (Refused, Lost):
                    go = False
                del box[:n]
                if last:
                    return
                if not go or turn != self._turn:
                    call.cancel()
                    return
                if self.app.rewriter.wanted and not end and not engine.outside:  # 自己的電腦先做自己的事。最後那一次還是要送，主機才不會一直等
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
            down = engine.outside and isinstance(e, Down)   # 額度用完、金鑰不對：換一段也一樣
            end.update(error=str(e), down=down)
            if down:
                engine.down(e)
            elif isinstance(e, Hung):
                engine.hung()
        except Exception as e:  # noqa: BLE001 — 主機一定要收到一個結果，不然會一直等
            end.update(error=f"{type(e).__name__}: {e}", down=True)
        finally:
            end.update(done=True, timings=call.timings)
            over.set()
            sender.join(WAIT_S + 12)
            step.end("中斷" if call.cancelled else "完成" if call.finish else "失敗")
            self._busy(False)
        return bool(end.get("down"))
