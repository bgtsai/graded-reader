"""啟動。平常雙擊 exe；開發用 python3 -m graded_reader [--port N] [--data 資料夾] [--quiet]。"""
import argparse
import os
import pathlib
import signal
import sys
import threading
import time
import traceback

from . import __version__, desktop, nas, place, update
from .paths import data_dir, program_dir, resource_dir, user_dir
from .server import App, make_server, serve_in_background
from .lan import PORT
from .packs import early
from .text import tr, use

LOG_MAX = 1 << 20
WINDOWS = os.name == "nt"
PORT_WAIT_S = 5        # 重開時等原本的埠放出來


def keep_log(folder):
    """打包後沒有命令列視窗，印出來的字寫進檔案。"""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "graded-reader.log"
    if path.exists() and path.stat().st_size > LOG_MAX:
        try:
            os.replace(path, folder / "graded-reader.old.log")
        except PermissionError:
            pass  # 已經有一份在執行、正在寫這個檔（Windows 換不掉）：接著寫就好，不能因此打不開
    sys.stdout = sys.stderr = open(path, "a", encoding="utf-8", buffering=1)
    print(f"---- {time.strftime('%Y-%m-%d %H:%M:%S')} graded-reader {__version__}")


class Program:
    """開著的這一份。quit() 哪裡呼叫都可以：小圖示、自動結束、關機、Ctrl+C。"""
    def __init__(self, folder, port=None, program=None, again=False, host=False):
        self.app, self.again = App(folder, program=program, nas=host), False
        self.app.restart = self.restart
        try:
            if host:
                self.app.lan.host(port or PORT)
                self.server = self.app.lan.server
            else:
                self.server = same_port(self.app, port) if again else make_server(self.app, port)
        except OSError:
            self.app.close()
            raise
        self.port, self.logs = self.server.server_port, folder / "logs"
        self.app.update.leave, self.app.update.port = self.quit, self.port
        self.over = threading.Event()
        self.tray = None
        if host:
            return
        serve_in_background(self.server)
        if self.app.settings.get("lan"):
            self.app.lan.start()
        self.app.hand.resume()

    def quit(self):
        self.over.set()
        if self.tray:
            self.tray.close()

    def restart(self):
        """結束後在同一個行程裡再開一次（main 的迴圈）。慢一點才關，讓頁面先收到回應。"""
        self.again = True
        threading.Timer(0.3, self.quit).start()
        return True

    def watch(self):
        """頁面全關一段時間就結束；順便更新小圖示的說明。"""
        app, told = self.app, ""
        idle = desktop.IdleQuit(app.hub, app.settings, lambda: app.download.busy or app.place.busy or app.carry.busy or app.update.busy or app.prep.busy() or app.lan.on or app.hand.on or app.join.busy)
        while not self.over.wait(desktop.TICK_S):
            if idle.due():
                print("頁面都關了，自動結束。", flush=True)
                self.quit()
            if WINDOWS:
                from .tray import keep_awake
                keep_awake(bool(app.lan.reading) or app.settings.get("prep_awake") and (app.prep.busy() or app.hand.state == "ready"))
            if self.tray and desktop.tip(app) != told:
                told = desktop.tip(app)
                self.tray.refresh()
        if WINDOWS:
            from .tray import keep_awake
            keep_awake(False)

    def run(self, on_ready):
        """跑到有人叫 quit() 為止。"""
        if WINDOWS:
            from .tray import Tray
            self.tray = Tray(resource_dir() / "ui" / "icon.ico", lambda: desktop.menu(self.app, self.port, self.quit, self.logs), lambda: desktop.tip(self.app),
                             lambda: desktop.show_page(desktop.front(self.app, self.port)), self.end_session)
            self.app.notice.popup = self.tray.popup
        threading.Thread(target=self.watch, daemon=True).start()
        self.app.first_start()
        on_ready(self.port)
        if self.tray:
            self.tray.run()
        else:
            self.over.wait()

    def end_session(self):
        """Windows 要關機或登出，只有幾秒：先把模型關掉、資料庫收好。"""
        self.over.set()
        self.app.close()

    def close(self):
        self.over.set()
        self.server.shutdown()
        self.server.server_close()
        self.app.close()


def same_port(app, port):
    """重開時用回原本的埠，開著的頁面才接得上；一直不放就換一個。"""
    end = time.monotonic() + PORT_WAIT_S
    while time.monotonic() < end:
        try:
            return make_server(app, port)
        except OSError:
            time.sleep(0.2)
    return make_server(app)


def main(argv=None):
    a = argparse.ArgumentParser(prog="graded-reader")
    a.add_argument("--port", type=int)
    a.add_argument("--data", type=pathlib.Path)
    a.add_argument("--quiet", action="store_true", help="不開瀏覽器")
    a.add_argument("--again", action="store_true", help="更新之後重開：等原本的埠，頁面自己會接回來，不另外開瀏覽器")
    a.add_argument("--host", action="store_true", default=nas.wanted(), help="跑在 NAS 這類沒有螢幕的主機上（nas.py）")
    args = a.parse_args(argv)
    if args.host:
        args.quiet = True
        signal.signal(signal.SIGTERM, signal.default_int_handler)   # docker stop 送的是這個；不接的話資料庫沒收好就被砍掉
    folder = args.data or data_dir()
    show = (lambda address: None) if args.quiet else desktop.show_page
    mine = desktop.Instance(folder)
    if not mine.take(show):
        return
    program, held, told, port = None, None, "", args.port
    where = None if args.data else program_dir()
    beside = where and folder == where / "data"
    use = folder
    try:
        if beside:
            use, held, told = place.settle(folder, user_dir())
        while True:
            again = program is not None or args.again
            program = Program(use, port, where, again, args.host)

            def ready(now):
                mine.announce(now)
                print(f"graded-reader {__version__}  {desktop.url(now)}", flush=True)
                if beside and use == folder:
                    place.remember(user_dir(), folder)
                if not again or now != port:
                    show(desktop.front(program.app, now))
                if told and not again:
                    print(told, flush=True)
                    program.app.notice.say(told, True)
                program.app.update.arrived()
            program.run(ready)
            port = program.port
            if not program.again:
                break
            program.close()
    except KeyboardInterrupt:
        pass
    finally:
        mine.leaving()
        if program:
            program.close()
        if held:
            held.release()
        mine.release()


def start():
    frozen = getattr(sys, "frozen", False)
    try:
        if frozen:
            keep_log(data_dir() / "logs")
        use(early(data_dir()))  # 小程式還沒建好就可能要說話（已經開著、搬家）
        if WINDOWS:
            from .tray import sharp
            sharp()
        main()
    except Exception as e:  # noqa: BLE001 — 雙擊後什麼都沒出現最難查，一定要講原因
        traceback.print_exc()
        if update.starting(program_dir()):  # 剛更新的這一版開不起來：外面那一份會換回舊版，不跳視窗
            update.gave_up(program_dir(), f"{type(e).__name__}: {e}")
            sys.exit(1)
        if not (WINDOWS and frozen):
            sys.exit(str(e))
        from .tray import alert
        alert(str(e) if isinstance(e, (desktop.Another, place.PlaceError)) else tr("程式開不起來：{0}: {1}\n\n紀錄在 {2}", type(e).__name__, e, data_dir() / 'logs'))
        sys.exit(1)


if __name__ == "__main__":
    start()
