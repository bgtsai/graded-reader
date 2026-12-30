"""桌面程式的部分：只開一份、自動結束、小圖示選單的內容。真正呼叫 Windows 的在 tray.py。"""
import http.client
import json
import os
import subprocess
import sys
import time
import webbrowser

from . import __version__
from .text import tr

TAKE_LIMIT_S = 20      # 另一份正在啟動或正在結束時最多等多久
TICK_S = 5
SLEPT_S = 30           # 兩次之間隔這麼久＝電腦睡著過


class Another(Exception):
    """已經有一份在執行，而且沒辦法直接叫出來。"""


class Instance:
    """同一個資料夾只開一份。鎖由系統管，程式當掉也會自己放開。"""
    def __init__(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        self._lock_path, self._info = folder / "running.lock", folder / "running.json"
        self._file = None

    def acquire(self):
        f = open(self._lock_path, "a+b")
        try:
            _lock(f)
        except OSError:
            f.close()
            return False
        self._file = f
        return True

    def announce(self, port):
        temp = self._info.with_suffix(".tmp")
        temp.write_text(json.dumps({"port": port, "version": __version__}), encoding="utf-8")
        os.replace(temp, self._info)

    def leaving(self):
        """要結束了：先拿掉門牌，別人才不會打開一個馬上就不見的網址。"""
        self._info.unlink(missing_ok=True)

    def release(self):
        if self._file:
            self._file.close()
            self._file = None

    def other(self):
        """正在執行的那一份：{port, version}；沒有回應是 None。"""
        try:
            d = json.loads(self._info.read_text(encoding="utf-8"))
            con = http.client.HTTPConnection("127.0.0.1", int(d["port"]), timeout=3)
            try:
                con.request("GET", "/api/status")
                return {"port": int(d["port"]), "version": json.loads(con.getresponse().read())["version"]}
            finally:
                con.close()
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            return None

    def take(self, show):
        """True＝輪到我執行；False＝已經有一份，叫出來了。"""
        end = time.monotonic() + TAKE_LIMIT_S
        while True:
            if self.acquire():
                return True
            other = self.other()
            if other:
                if other["version"] != __version__:
                    raise Another(tr("另一個版本（{0}）還在執行。先從右下角的小圖示按〔結束〕，再開一次。", other['version']))
                show(url(other["port"]))
                return False
            if time.monotonic() > end:
                raise Another(tr("程式已經在執行，但是沒有回應。從工作管理員結束 graded-reader，再開一次。"))
            time.sleep(0.3)


def _lock(f):
    if os.name == "nt":
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def url(port):
    return f"http://127.0.0.1:{port}/"


def show_page(address):
    if not webbrowser.open(address):
        print(f"瀏覽器打不開，請自己開 {address}", file=sys.stderr)


def show_folder(path):
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(path)  # noqa: S606
    else:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class IdleQuit:
    """頁面全關多久就結束。每 TICK_S 秒問一次 due()。"""
    def __init__(self, hub, settings, busy, now=time.monotonic):
        self.hub, self.settings, self.busy, self.now = hub, settings, busy, now
        self.alone = 0.0
        self.last = now()
        self.visit = hub.last_page

    def due(self):
        t = self.now()
        step, self.last = t - self.last, t
        been, self.visit = self.visit != self.hub.last_page, self.hub.last_page  # 兩次之間有頁面開過又關了
        # 電腦睡著的時間不算；剛醒來頁面還沒連上，重新算起
        if self.hub.count() or been or self.busy() or step > SLEPT_S:
            self.alone = 0.0
            return False
        self.alone += step
        limit = self.settings.get("idle_quit_min") * 60
        return bool(limit) and self.alone >= limit


OFF = ("paused", "stopped", "error")


def front(app, port):
    """打開哪一頁：連到主機的去主機，就算剛才先看過這台自己的。"""
    return url(port) + ("host" if app.join.on else "")


def menu(app, port, quit_, logs):
    """小圖示的選單：[(文字, 能不能按, 做什麼)]，None＝分隔線。每次打開都重新問。"""
    state = app.engine.state
    if state in OFF:
        engine = (tr("啟動模型"), True, app.start_engine)
    else:
        engine = (tr("暫停模型"), state != "none", app.engine.pause)
    on = app.prep.on
    away = [(tr("這台電腦的設定"), True, lambda: show_page(url(port) + "here#set=data"))] if app.join.on else []   # 平常看的是主機的，這台自己的設定要從這裡進來
    return [(tr("開啟"), True, lambda: show_page(front(app, port))), *away, engine, (tr("背景處理（開／關）：{0}", tr("開") if on else tr("關")), True, lambda: app.set_prep(not on)), (tr("開啟紀錄資料夾"), True, lambda: show_folder(logs)), None, (tr("結束"), True, quit_)]


def tip(app):
    p = app.prep.status() if app.engine.ready else {}
    more = tr("\n背景處理 {0}%　{1}", p['percent'], p['title']) if p.get("state") == "work" else ""
    return (tr("graded-reader：{0}", app.engine.message).rstrip(tr("。")) + more)[:120]
