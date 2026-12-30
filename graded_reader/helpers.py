"""主機這一邊：別台電腦的模型。對排程來說它就是一個 Engine（call／ready／snapshot…），只是字是從網路收來的。
那台電腦配對過（lan.py）之後自己連過來：hello 說有什麼模型 → next 等工作 → said 一直把寫出來的字送回來。
主機不用連得到那台電腦，防火牆、換了位址都沒關係。時間一律看主機的，兩邊的時鐘不用一樣。"""
import queue
import secrets
import threading
import time

from . import who
from .llm import QUIET_S, Cancelled, Down, Hung, ModelError
from .text import tr

PROTOCOL = 1          # 溝通方式的版本：欄位只能加。意思變了才加一，兩邊不一樣就不接
LOST_S = 20           # 這麼久沒消息就當成不在了
WAIT_S = 8            # 沒有工作時，那台電腦的一次詢問最多等多久
LOOK_S = 0.05
NAME_MAX = 60
CHARS_PER_TOKEN = 8   # 送回來的字最多收這麼多，再長就是壞掉了


class BadHelper(ValueError):
    def __init__(self, message, code="helper"):
        super().__init__(message)
        self.code = code


class HelperCall:
    """交給那台電腦的一件事。cancel() 之後這邊馬上放手，那邊下一次送字時知道。"""
    def __init__(self, helper, messages, max_tokens, note):
        self.helper, self.id = helper, secrets.token_hex(8)
        self.job = {"id": self.id, "messages": messages, "max_tokens": max_tokens, "temperature": note.get("temperature", 0.3), "kind": note.get("kind", ""), "words": note.get("words", 0)}   # 後兩樣是那邊記用量用的
        self.most, self.got = 1000 + max_tokens * CHARS_PER_TOKEN, 0
        self.finish, self.timings, self.usage = None, {}, {}
        self.cancelled = False
        self.over = False         # 那邊說寫完了；這邊還沒收走之前不要再交出去一次
        self.inbox = queue.Queue()

    def cancel(self):
        self.cancelled = True

    def stream(self):
        h = self.helper
        h.give(self)
        try:
            quiet = time.monotonic() + QUIET_S
            while True:
                if self.cancelled:
                    raise Cancelled
                try:
                    text, end = self.inbox.get(timeout=LOOK_S)
                except queue.Empty:
                    if time.monotonic() > quiet:
                        raise Hung(tr("模型 {0} 秒沒有回應", QUIET_S)) from None
                    continue
                if text:
                    quiet = time.monotonic() + QUIET_S
                    self.got += len(text)
                    yield text[:max(0, self.most - self.got + len(text))]
                if self.got > self.most:
                    self.finish = "length"
                    return
                if end:
                    if end["error"]:
                        raise (Down if end["down"] else ModelError)(end["error"])
                    self.finish = end["finish"]
                    return
        finally:
            h.take_back(self)

    def text(self):
        return "".join(self.stream())


class Helper:
    port = None

    def __init__(self, device, name, model, journal, on_change, person=who.FIRST, share=True, outside=False):
        self.outside = outside    # 那台接的是它主人的外部 API：金鑰與花費都在那邊，只替主人做
        self.person, self.share = person, share   # 誰的電腦、是不是給全家用
        self.id, self.device, self.name, self.model, self.version = secrets.token_hex(16), device, name, model, name
        self.journal, self.on_change = journal, on_change
        self.state, self.message, self.gone = "stopped", "", False
        self._cv, self._job = threading.Condition(), None
        self.heard = time.monotonic()

    @property
    def ready(self):
        return self.state == "ready" and not self.gone

    def snapshot(self):
        return {"id": self.id, "name": self.name, "state": self.state, "message": self.message, "model": self.model, "person": self.person, "share": self.share, "outside": self.outside}

    def call(self, messages, max_tokens, note=None):
        return HelperCall(self, messages, max_tokens, note or {})

    # ---- 排程那一邊 ----
    def give(self, call):
        with self._cv:
            self._job = call
            self._cv.notify_all()

    def take_back(self, call):
        with self._cv:
            if self._job is call:
                self._job = None

    def down(self, e):
        """跟那台電腦的模型有關、換一段也一樣的錯：等它自己說又好了。"""
        self.set("error", str(e))

    def hung(self):
        self.set("error", tr("模型 {0} 秒沒有回應", QUIET_S))

    def pause(self):
        """暫停由那台電腦自己決定。"""
    start = stop = say_none = pause

    # ---- 那台電腦那一邊 ----
    def set(self, state, message=""):
        with self._cv:
            if (state, message) == (self.state, self.message):
                return
            self.state, self.message = state, message
        self.on_change()

    def next(self, wait=WAIT_S):
        """等下一件事；等不到回傳 None，那邊會再來問。"""
        end = time.monotonic() + wait
        with self._cv:
            while not self.gone:
                self.heard = time.monotonic()
                if self._job and not self._job.over and not self._job.cancelled:  # 上一次的回應在路上掉了的話，再問會再拿到
                    return self._job.job
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self._cv.wait(min(left, 1))
        return None

    def said(self, number, text, end):
        """收到幾個字。回傳要不要繼續寫。"""
        with self._cv:
            self.heard, call = time.monotonic(), self._job
        if not call or call.id != number or call.cancelled or self.gone:
            return False
        if end:
            call.timings, call.over = end["timings"], True
        call.inbox.put((text, end))
        return True

    def leave(self):
        with self._cv:
            self.gone = True
            self._cv.notify_all()


class Helpers:
    """連著的那幾台。"""
    def __init__(self, app):
        self.app, self._lock, self._all = app, threading.RLock(), {}
        self._stop = threading.Event()
        threading.Thread(target=self._watch, daemon=True).start()

    def close(self):
        self._stop.set()
        for h in self.all():
            self.drop(h)

    def all(self):
        with self._lock:
            return [h for h, _ in self._all.values()]

    def hello(self, device, d):
        name, model, protocol = d.get("name"), d.get("model"), d.get("protocol")
        if protocol != PROTOCOL:
            newer = isinstance(protocol, int) and protocol > PROTOCOL
            raise BadHelper(tr("主機的程式比較舊，請更新主機。") if newer else tr("這台電腦的程式比較舊，請更新這台電腦。"), "helper_version")
        if not isinstance(name, str) or not name.strip() or not isinstance(model, str) or not model:
            raise BadHelper(tr("內容不對"))
        with self._lock:
            for h in [h for h, _ in self._all.values() if h.device == device]:
                self.drop(h)  # 同一台重新連上：舊的那一條已經沒有人了
            r = self.app.db.one("SELECT share FROM helper WHERE device_id=?", (device,))
            outside = d.get("outside") is True
            share = not outside and (d["share"] if isinstance(d.get("share"), bool) else not r or bool(r["share"]))
            h = Helper(device, name.strip()[:NAME_MAX], model[:200], self.app.journal, self._changed, self.app.lan.person_of(device), share, outside)
            self._keep(h)   # 先記好是誰的、給誰用，排程才不會先派了別人的工作
            self._all[h.id] = h, self.app.rewriter.join(h)
        self.app.db.run("UPDATE device SET name=? WHERE id=?", (h.name, device))  # 電腦的名稱比「Windows（Chrome）」好認
        self.app.journal.note(f"幫手連上：{h.name}　{h.model}")
        self.state(h, d)
        self._changed()
        return h

    def of(self, device, number):
        with self._lock:
            h = self._all.get(number, (None,))[0]
        if not h or h.device != device or h.gone:
            raise BadHelper(tr("要重新連上主機。"), "helper_gone")
        return h

    def _keep(self, h):
        if h.outside:   # 記著的是那台自己的模型給不給全家用
            return
        self.app.db.run("INSERT INTO helper(device_id,share,added_at) VALUES(?,?,?) ON CONFLICT(device_id) DO UPDATE SET share=excluded.share", (h.device, h.share, time.time()))

    def state(self, h, d):
        h.heard = time.monotonic()
        share = d.get("share")   # 舊版的電腦不會說：照原本的
        if isinstance(share, bool) and share != h.share and not h.outside:
            h.share = share
            self._keep(h)
            self.app.permits_changed()
        h.set("ready" if d.get("ready") is True else "waiting", str(d.get("message") or "")[:300])

    def drop(self, h):
        with self._lock:
            _, lane = self._all.pop(h.id, (None, None))
        if lane:
            h.leave()
            self.app.rewriter.leave(lane)
            self.app.journal.note(f"幫手離開：{h.name}")
            self._changed()

    def _changed(self):
        self.app.helpers_changed()

    def _watch(self):
        while not self._stop.wait(1):
            for h in self.all():
                if time.monotonic() - h.heard > LOST_S:
                    self.drop(h)


def end_of(d):
    """那台電腦說寫完了；還沒寫完是 None。"""
    if not d.get("done"):
        return None
    timings = d.get("timings") if isinstance(d.get("timings"), dict) else {}
    speed = timings.get("predicted_per_second")
    return {"finish": "stop" if d.get("finish") == "stop" else "length" if d.get("finish") == "length" else None, "error": str(d.get("error") or "")[:300], "down": d.get("down") is True,
            "timings": {"predicted_per_second": float(speed)} if isinstance(speed, (int, float)) and not isinstance(speed, bool) and 0 <= speed < 1e6 else {}}
