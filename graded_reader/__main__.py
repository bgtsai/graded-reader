"""啟動。平常雙擊 exe；開發用 python3 -m graded_reader [--port N] [--data 資料夾] [--quiet]。"""
import argparse
import os
import pathlib
import sys
import threading
import time
import traceback

from . import __version__, desktop
from .paths import data_dir, resource_dir
from .server import App, make_server, serve_in_background

LOG_MAX = 1 << 20
WINDOWS = os.name == "nt"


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
    def __init__(self, folder, port=None):
        self.app = App(folder)
        try:
            self.server = make_server(self.app, port)
        except OSError:
            self.app.close()
            raise
        self.port, self.logs = self.server.server_port, folder / "logs"
        self.over = threading.Event()
        self.tray = None
        serve_in_background(self.server)
        if self.app.settings.get("lan"):
            self.app.lan.start()

    def quit(self):
        self.over.set()
        if self.tray:
            self.tray.close()

    def watch(self):
        """頁面全關一段時間就結束；順便更新小圖示的說明。"""
        app, told = self.app, ""
        idle = desktop.IdleQuit(app.hub, app.settings, lambda: app.download.busy or app.prep.busy() or app.lan.on)
        while not self.over.wait(desktop.TICK_S):
            if idle.due():
                print("頁面都關了，自動結束。", flush=True)
                self.quit()
            if WINDOWS:
                from .tray import keep_awake
                keep_awake(bool(app.lan.reading) or app.settings.get("prep_awake") and app.prep.busy())
            if self.tray and desktop.tip(app) != told:
                told = desktop.tip(app)
                self.tray.refresh()

    def run(self, on_ready):
        """跑到有人叫 quit() 為止。"""
        if WINDOWS:
            from .tray import Tray
            self.tray = Tray(resource_dir() / "ui" / "icon.ico", lambda: desktop.menu(self.app, self.port, self.quit, self.logs), lambda: desktop.tip(self.app),
                             lambda: desktop.show_page(desktop.url(self.port)), self.end_session)
            self.app.notice.popup = self.tray.popup
        threading.Thread(target=self.watch, daemon=True).start()
        self.app.start_engine()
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


def main(argv=None):
    a = argparse.ArgumentParser(prog="graded-reader")
    a.add_argument("--port", type=int)
    a.add_argument("--data", type=pathlib.Path)
    a.add_argument("--quiet", action="store_true", help="不開瀏覽器")
    args = a.parse_args(argv)
    folder = args.data or data_dir()
    show = (lambda address: None) if args.quiet else desktop.show_page
    mine = desktop.Instance(folder)
    if not mine.take(show):
        return
    program = None
    try:
        program = Program(folder, args.port)

        def ready(port):
            mine.announce(port)
            print(f"graded-reader {__version__}  {desktop.url(port)}", flush=True)
            show(desktop.url(port))
        program.run(ready)
    except KeyboardInterrupt:
        pass
    finally:
        mine.leaving()
        if program:
            program.close()
        mine.release()


def start():
    frozen = getattr(sys, "frozen", False)
    try:
        if frozen:
            keep_log(data_dir() / "logs")
        if WINDOWS:
            from .tray import sharp
            sharp()
        main()
    except Exception as e:  # noqa: BLE001 — 雙擊後什麼都沒出現最難查，一定要講原因
        traceback.print_exc()
        if not (WINDOWS and frozen):
            sys.exit(str(e))
        from .tray import alert
        alert(str(e) if isinstance(e, desktop.Another) else f"程式開不起來：{type(e).__name__}: {e}\n\n紀錄在 {data_dir() / 'logs'}")
        sys.exit(1)


if __name__ == "__main__":
    start()
