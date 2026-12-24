"""打包好的 exe 在 Windows 上真的跑一遍：小圖示、選單、通知、只開一份、選檔視窗、連接埠、當掉與關機、下載、閱讀頁。
python tests/test_windows.py <graded-reader.exe> <假的 llama-server.exe 的資料夾> [--shots 資料夾] [--gguf 真的小模型]
全部從外面操作，跟使用者一樣；程式裡沒有為了測試加的東西。只能在 Windows 跑，會關掉開著的瀏覽器。"""
import ctypes
import faulthandler
import http.client
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes as w

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import psutil  # noqa: E402
from PIL import ImageGrab  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import __version__  # noqa: E402
from graded_reader.server import DEFAULT_PORT  # noqa: E402

BAD = []
SHOTS = pathlib.Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None
GGUF = str(pathlib.Path(sys.argv[sys.argv.index("--gguf") + 1]).resolve()) if "--gguf" in sys.argv else None

user32, shell32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("shell32")
ENUM = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
for name, result, args in (("PostMessageW", w.BOOL, (w.HWND, w.UINT, w.WPARAM, w.LPARAM)), ("SendMessageW", ctypes.c_ssize_t, (w.HWND, w.UINT, w.WPARAM, ctypes.c_void_p)),
                           ("GetClassNameW", ctypes.c_int, (w.HWND, w.LPWSTR, ctypes.c_int)), ("GetWindowTextW", ctypes.c_int, (w.HWND, w.LPWSTR, ctypes.c_int)),
                           ("GetWindowThreadProcessId", w.DWORD, (w.HWND, ctypes.POINTER(w.DWORD))), ("IsWindowVisible", w.BOOL, (w.HWND,)), ("WindowFromPoint", w.HWND, (w.POINT,)), ("GetDlgItem", w.HWND, (w.HWND, ctypes.c_int)), ("GetAncestor", w.HWND, (w.HWND, w.UINT)), ("GetWindowRect", w.BOOL, (w.HWND, ctypes.POINTER(w.RECT))),
                           ("GetMenuItemCount", ctypes.c_int, (w.HMENU,)), ("GetMenuStringW", ctypes.c_int, (w.HMENU, w.UINT, w.LPWSTR, ctypes.c_int, w.UINT)),
                           ("GetMenuState", w.UINT, (w.HMENU, w.UINT, w.UINT)), 
                           ("EnumChildWindows", w.BOOL, (w.HWND, ENUM, w.LPARAM))):
    f = getattr(user32, name)
    f.restype, f.argtypes = result, args
WM_SETTEXT, WM_COMMAND, WM_KEYDOWN, WM_QUERYENDSESSION, WM_ENDSESSION, MN_GETHMENU = 0xC, 0x111, 0x100, 0x11, 0x16, 0x1E1
WM_LBUTTONUP, WM_RBUTTONUP, WM_ICON = 0x202, 0x205, 0x400 + 20
VK_DOWN, VK_RETURN, VK_ESCAPE = 0x28, 0xD, 0x1B


def check(label, ok, got=""):
    print(("ok   " if ok else "FAIL ") + label + ("" if ok else f"  {got!r}"[:600]), flush=True)
    if not ok:
        BAD.append(label)


def until(fn, seconds=10):
    end = time.monotonic() + seconds
    while True:
        got = fn()
        if got or time.monotonic() > end:
            return got
        time.sleep(0.05)


def shot(label):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        try:
            ImageGrab.grab().save(SHOTS / f"{label}.png")
        except OSError as e:
            print(f"（拍不到螢幕：{e}）")


def text_of(hwnd, fn=None):
    b = ctypes.create_unicode_buffer(512)
    (fn or user32.GetWindowTextW)(hwnd, b, 512)
    return b.value


def windows(pid, visible=True):
    """這個程式的視窗：[(代號, 類別, 標題)]。"""
    out = []

    def each(h, _):
        p = w.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and (not visible or user32.IsWindowVisible(h)):
            out.append((h, text_of(h, user32.GetClassNameW), text_of(h)))
        return True
    user32.EnumWindows(ENUM(each), 0)
    return out


def inside(hwnd):
    out = []
    user32.EnumChildWindows(hwnd, ENUM(lambda h, _: out.append(text_of(h)) or True), 0)
    return out


class Ident(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("guid", ctypes.c_byte * 16)]


class Exe:
    """開著的一份 exe。"""
    def __init__(self, exe, data, **env):
        self.data, self.info = data, data / "running.json"
        self.info.unlink(missing_ok=True)
        self.proc = subprocess.Popen([str(exe)], env={**os.environ, "GRADED_READER_DATA": str(data), **env}, cwd=tempfile.gettempdir())
        self.port = None

    def ready(self, seconds=30):
        if until(lambda: self.info.exists() or self.proc.poll() is not None, seconds) and self.info.exists():
            self.port = json.loads(self.info.read_text(encoding="utf-8"))["port"]
        return self.port

    def __call__(self, method, path, body=None, timeout=60, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            c.request(method, path, None if body is None else body if isinstance(body, bytes) else json.dumps(body), headers)
            r = c.getresponse()
            raw = r.read()
            self.head = r.headers
            return r.status, json.loads(raw) if "json" in (r.headers.get("Content-Type") or "") else raw
        finally:
            c.close()

    def engine(self):
        """模型的狀態只有開著的頁面拿得到：當一下頁面，讀第一則就走。"""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            c.request("GET", "/api/events?client=probe")
            r = c.getresponse()
            while line := r.readline():
                if line.startswith(b"data:"):
                    d = json.loads(line[5:])
                    if d["type"] == "hello":
                        return d["engine"]
        finally:
            c.close()

    def state(self):
        return self.engine()["state"]

    def models(self):
        """它開的 llama-server。"""
        try:
            return [p for p in psutil.Process(self.proc.pid).children(recursive=True) if p.name() == "llama-server.exe"]
        except psutil.NoSuchProcess:
            return []

    # ---- 小圖示 ----
    @property
    def tray(self):
        return next((h for h, c, _ in windows(self.proc.pid, visible=False) if c.startswith("graded-reader-")), None)

    def icon(self):
        """圖示在工作列上的位置；不在回傳 None。"""
        i, r = Ident(ctypes.sizeof(Ident), self.tray, 1), w.RECT()
        return (r.left, r.top, r.right, r.bottom) if shell32.Shell_NotifyIconGetRect(ctypes.byref(i), ctypes.byref(r)) == 0 else None

    def menu(self, pick=None, name=""):
        """按右鍵打開選單，回傳 [(文字, 能不能按)]；pick＝要選的那一項。"""
        user32.PostMessageW(self.tray, WM_ICON, 0, WM_RBUTTONUP)
        box = until(lambda: next((h for h, c, _ in windows(self.proc.pid) if c == "#32768"), None))
        if not box:
            return []
        time.sleep(0.3)
        if name:
            shot(name)
        m = user32.SendMessageW(box, MN_GETHMENU, 0, None)
        items = []
        for i in range(user32.GetMenuItemCount(m)):
            b = ctypes.create_unicode_buffer(80)
            user32.GetMenuStringW(m, i, b, 80, 0x400)
            if b.value:
                items.append((b.value, not user32.GetMenuState(m, i, 0x400) & 3))
        if pick:
            for _ in range([t for t, _ in items].index(pick) + 1):
                user32.PostMessageW(box, WM_KEYDOWN, VK_DOWN, 0)
        user32.PostMessageW(box, WM_KEYDOWN, VK_RETURN if pick else VK_ESCAPE, 0)
        until(lambda: not any(c == "#32768" for _, c, _ in windows(self.proc.pid)))
        return items

    def dialog(self, title, seconds=15):
        return until(lambda: next((h for h, c, t in windows(self.proc.pid) if c == "#32770" and title in t), None), seconds)

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(20)


def edit_of(dialog):
    """最下面那個輸入框＝檔名或資料夾。"""
    found = []

    def each(h, _):
        if text_of(h, user32.GetClassNameW) == "Edit" and user32.IsWindowVisible(h):
            b = w.RECT()
            user32.GetWindowRect(h, ctypes.byref(b))
            found.append((b.top, h))
        return True
    user32.EnumChildWindows(dialog, ENUM(each), 0)
    return max(found)[1] if found else None


def same(got, path):
    return bool(got) and bool(got[1].get("path")) and os.path.samefile(got[1]["path"], path)


def ask(x, kind, title, name, answer):
    """網頁按〔選擇…〕→ 小程式開視窗 → 填路徑按確定。answer＝None 是按取消。回傳 (網頁拿到的, 視窗有沒有在最前面)。"""
    box = {}
    t = threading.Thread(target=lambda: box.update(got=x("POST", f"/api/pick/{kind}", {})), daemon=True)
    t.start()
    h = x.dialog(title)
    if not h:
        return None, False
    time.sleep(1)
    b = w.RECT()
    user32.GetWindowRect(h, ctypes.byref(b))
    front = user32.GetAncestor(user32.WindowFromPoint(w.POINT((b.left + b.right) // 2, b.top + 12)), 2) == h
    shot(name)
    if answer:
        user32.SendMessageW(edit_of(h), WM_SETTEXT, 0, ctypes.cast(ctypes.c_wchar_p(str(answer)), ctypes.c_void_p))
        time.sleep(0.3)
    user32.PostMessageW(user32.GetDlgItem(h, 1 if answer else 2), 0xF5, 0, 0)  # 按下那顆按鈕
    t.join(15)
    return box.get("got"), front


def main(exe, fake, tmp):
    opened, ctl = tmp / "opened.txt", tmp / "ctl.json"
    (tmp / "open.cmd").write_text('@echo %1>>"%~dp0opened.txt"\n')
    ctl.write_text(json.dumps({"delay": 0.01, "shrink": True}))
    calibre, library = tmp / "calibre", fx.library(tmp / "Calibre 書庫 #1")
    calibre.mkdir()
    (calibre / "global.py.json").write_text(json.dumps({"library_path": str(library).replace("\\", "/")}), encoding="utf-8")
    model = tmp / "模型 fake.gguf"
    model.write_bytes(b"GGUF" + b"0" * 100)
    env = {"BROWSER": (tmp / "open.cmd").as_posix() + " %s", "CALIBRE_CONFIG_DIRECTORY": str(calibre), "FAKE_CTL": str(ctl)}
    data = tmp / "使用者 資料"
    pages = lambda: opened.read_text().split() if opened.exists() else []

    # ---- 啟動、連接埠 ----
    busy = socket.socket()
    busy.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    busy.bind(("127.0.0.1", DEFAULT_PORT))
    busy.listen()
    begin = time.monotonic()
    x = Exe(exe, data, **env)
    if not x.ready():
        shot("start_failed")
        log = data / "logs/graded-reader.log"
        check("exe 開得起來", False, log.read_text(encoding="utf-8")[-1500:] if log.exists() else windows(x.proc.pid))
        x.kill()
        return
    print(f"啟動 {time.monotonic() - begin:.1f} 秒")
    check("預設的埠被占用就換一個", DEFAULT_PORT < x.port < DEFAULT_PORT + 20, x.port)
    busy.close()
    url = f"http://127.0.0.1:{x.port}/"
    check("啟動後打開瀏覽器", until(lambda: pages() == [url]), pages())
    thief = socket.socket()
    thief.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        thief.bind(("127.0.0.1", x.port))
        check("別的程式不能同時占用我們的埠", False)
    except OSError:
        check("別的程式不能同時占用我們的埠", True)
    thief.close()
    s, d = x("GET", "/api/status")
    check("版本、選檔視窗、詞典都好", d["version"] == __version__ and d["can_pick"] and not d["dictionary_error"], d)
    log = data / "logs/graded-reader.log"
    check("沒有命令列視窗，輸出寫進紀錄檔", f"graded-reader {__version__}" in log.read_text(encoding="utf-8") and not any(c == "ConsoleWindowClass" for _, c, _ in windows(x.proc.pid)))

    # ---- 第一次使用的語言跟 Windows 一樣 ----
    s, d = x("GET", "/api/packs")
    want = "zh-Hant" if ctypes.windll.kernel32.GetUserDefaultUILanguage() in (0x404, 0xC04, 0x1404) else "en"
    check("第一次使用的語言跟 Windows 一樣，沒有就用英文", d["native"] == want, (hex(ctypes.windll.kernel32.GetUserDefaultUILanguage()), d["native"]))
    x("PUT", "/api/settings", {"native": "zh-Hant"})

    # ---- 打包進去的檔案 ----
    s, _ = x("GET", "/")
    check("第一次打開轉到第一次使用", s == 302 and x.head["Location"] == "/setup", s)
    kinds = {}
    for path in ("/setup", "/words", "/read/1", "/web/shelf.js", "/web/vendor/reader.js", "/web/vendor/opencc.js", "/ui/gr-ui.css", "/ui/icon.ico", "/ui/flags/tw.svg", "/web/make-pack.txt"):
        s, raw = x("GET", path)
        kinds[path] = (s, x.head["Content-Type"].split(";")[0], len(raw))
    check("頁面與閱讀器都在、類型正確", all(v[0] == 200 and v[2] > 200 for v in kinds.values()) and kinds["/web/vendor/reader.js"][1] == "text/javascript" and kinds["/web/vendor/reader.js"][2] > 1.4e6 and kinds["/web/vendor/opencc.js"][2] > 1e6, kinds)
    s, d = x("GET", "/api/dict?w=walked")
    check("詞典查得到", s == 200 and "走" in json.dumps(d, ensure_ascii=False), d)
    have = {p.name for p in (exe.parent / "licenses").iterdir()} if (exe.parent / "licenses").is_dir() else set()
    check("授權檔與說明都在", len(have) >= 14 and (exe.parent / "先看這裡.txt").is_file(), have)

    # ---- 書庫 ----
    s, d = x("GET", "/api/calibre/libraries")
    check("自動找到 Calibre 書庫", str(library) in json.dumps(d, ensure_ascii=False).replace("\\\\", "\\"), d)
    x("PUT", "/api/settings", {"library_path": str(library), "setup_done": True, "tips_seen": True, "model_path": str(model), "llama_path": str(fake), "dwell_ms": 100})
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in library.rglob("*") if p.is_file()}
    s, d = x("GET", "/api/calibre/books")
    check("書庫列得出來", s == 200 and "Alice" in json.dumps(d), d)
    s, book = x("POST", "/api/shelf", {"calibre_id": 1})
    check("上架、讀得到書檔", s == 200 and x("GET", f"/api/books/{book['id']}/file.epub")[1][:2] == b"PK", book)
    s, raw = x("GET", f"/api/books/{book['id']}/cover")
    check("封面縮圖", s == 200 and len(raw) > 200, s)
    unc = pathlib.Path(f"\\\\localhost\\{library.drive[0]}$" + str(library)[2:])
    if unc.exists():
        x("PUT", "/api/settings", {"library_path": str(unc)})
        s, d = x("GET", "/api/calibre/books")
        check("NAS 那種網路路徑也讀得到", s == 200 and "Alice" in json.dumps(d), d)
        x("PUT", "/api/settings", {"library_path": str(library)})
    else:
        print("（這台電腦沒有網路路徑可以測）")
    mine = next((data / "books").glob("*.epub"), None) or next(data.rglob("*.epub"))
    source = library / "Jane Austen/Pride and Prejudice (1)/pp.epub"
    old = mine.read_bytes()
    with open(mine, "rb"):  # 別人正在讀：Windows 不讓換
        fx.epub(source, title="Changed", chapters=["A new file for the same book. " * 40])
        s, d = x("POST", f"/api/books/{book['id']}/open", {})
        check("書檔正在被讀、換不掉：先用舊的", s == 200 and mine.read_bytes() == old, (s, d))
    s, d = x("POST", f"/api/books/{book['id']}/open", {})
    check("下次開書就換成新的", s == 200 and mine.read_bytes() == source.read_bytes(), (s, d))
    before.pop(source)
    check("書庫裡的檔案都沒被動到", all((p.stat().st_mtime_ns, p.stat().st_size) == v for p, v in before.items()) and sum(1 for p in library.rglob("*") if p.is_file()) == len(before) + 1)

    # ---- 小圖示 ----
    check("小圖示在工作列上", until(x.icon), windows(x.proc.pid, False))
    items = x.menu(name="menu_no_model")
    check("選單五項，還沒啟動模型時不能暫停", [i[0] for i in items] == ["開啟", "暫停模型", "背景準備（開／關）：開", "開啟紀錄資料夾", "結束"] and not items[1][1], items)
    user32.PostMessageW(x.tray, WM_ICON, 0, WM_LBUTTONUP)
    check("點小圖示：再打開頁面", until(lambda: pages() == [url] * 2), pages())
    x.menu("開啟")
    check("選單〔開啟〕", until(lambda: pages() == [url] * 3), pages())

    # ---- 模型與通知 ----
    x("POST", "/api/engine/start", {})
    check("模型準備好", until(lambda: x.state() == "ready", 30), x.engine())
    time.sleep(3)  # 沒有頁面開著：1.5 秒後跳系統通知
    shot("notice_ready")
    check("系統通知送到 Windows 了", until(lambda: in_notices("模型準備好了"), 15))
    x.menu("暫停模型", name="menu_ready")
    check("選單〔暫停模型〕：模型關掉", until(lambda: x.state() == "paused" and not x.models()), (x.state(), x.models()))
    check("暫停後變成〔啟動模型〕", x.menu()[1][0] == "啟動模型")
    x.menu("啟動模型")
    check("選單〔啟動模型〕", until(lambda: x.state() == "ready", 30), x.state())
    # ---- 背景準備 ----
    ready = lambda: x("GET", "/api/prep")[1]
    ctl.write_text(json.dumps({"delay": 1, "shrink": True}))  # 夠慢才看得到「正在做」的樣子
    x("PUT", f"/api/books/{book['id']}/state", {"level": "C1"})
    check("沒有頁面也在準備整本書", until(lambda: ready()["state"] == "work", 15), ready())
    held = lambda: "graded-reader" in subprocess.run(["powercfg", "/requests"], capture_output=True, text=True, errors="replace").stdout
    check("還在做的時候不讓電腦睡著", until(held, 15), ready())
    ctl.write_text(json.dumps({"delay": 0.01, "shrink": True}))
    check("整個書架做完", until(lambda: ready()["state"] == "done", 90), ready())
    check("做完就讓電腦睡", until(lambda: not held(), 15))
    x.menu("背景準備（開／關）：開")
    check("選單可以關掉背景準備", until(lambda: ready()["state"] == "off") and x.menu()[2][0].endswith("關"), ready())
    x.menu("背景準備（開／關）：關")

    # ---- 其他裝置 ----
    s, lan = x("PUT", "/api/lan", {"on": True})
    check("打開其他裝置：有網址", s == 200 and lan["on"] and lan["urls"], lan)
    s, invite = x("POST", "/api/lan/invite", {})
    check("exe 裡畫得出 QR", s == 200 and invite["qr"][0].startswith("<svg"), str(invite)[:200])
    host, port = lan["urls"][0][7:-1].split(":")
    def near(method, path, body=None, cookie=""):
        con = http.client.HTTPConnection(host, int(port), timeout=10)
        con.request(method, path, None if body is None else json.dumps(body), {"Cookie": cookie} if cookie else {})
        r = con.getresponse()
        out = r.status, r.read(), r.getheader("Set-Cookie")
        con.close()
        return out
    check("從區域網路位址連：沒配對讀不到", near("GET", "/api/words")[0] == 401)
    s, _, cookie = near("POST", "/api/pair", {"code": invite["code"]})
    check("用配對碼配對", s == 200 and cookie, s)
    got = near("GET", "/api/shelf", cookie=(cookie or "").split(";")[0])
    check("配對後看得到書架", got[0] == 200 and b"title" in got[1], got[0])
    check("舊 iPad 用的那一份也在", near("GET", "/old/web/vendor/reader.js")[0] == 200)
    x("PUT", "/api/lan", {"on": False})

    x.menu("開啟紀錄資料夾")
    folder = until(lambda: next((t for t in all_titles() if t.startswith("logs")), None), 15)
    check("選單〔開啟紀錄資料夾〕", folder, all_titles())

    # ---- 選檔視窗 ----
    got, front = ask(x, "model", "選模型檔", "pick_file", model)
    check("選檔案", same(got, model), got)
    check("選檔視窗在最前面", front)
    got, front = ask(x, "library", "選 Calibre 書庫的資料夾", "pick_folder", library)
    check("選資料夾", same(got, library), got)
    got, _ = ask(x, "library", "選 Calibre 書庫的資料夾", "pick_cancel", None)
    check("按取消不出錯", got and got[0] == 200 and not any(got[1].values()), got)

    # ---- 只開一份 ----
    with open(log, "a", encoding="utf-8") as f:
        f.write("x" * (1 << 20) + "\n")  # 紀錄檔滿了、又正被第一份開著
    n = len(pages())
    second = subprocess.Popen([str(exe)], env={**os.environ, "GRADED_READER_DATA": str(data), **env})
    code = until(lambda: second.poll() is not None, 25) and second.returncode
    check("再開一次：叫出現有的就結束", code == 0 and until(lambda: len(pages()) == n + 1) and pages()[-1] == url and x.proc.poll() is None, (code, pages()[n:]))
    info = json.loads(x.info.read_text(encoding="utf-8"))
    second.poll() is None and second.kill()

    # ---- 閱讀頁（Firefox）----
    reader(x, book, ctl)

    # ---- 檔案總管重開 ----
    # 測試的電腦重開檔案總管後工作列不會回來，所以改成：從外面拿掉圖示，再送工作列重開時的那個訊息
    class Gone(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("rest", ctypes.c_byte * 952)]
    shell32.Shell_NotifyIconW(2, ctypes.byref(Gone(976, x.tray, 1)))
    gone = until(lambda: x.icon() is None, 5)
    user32.PostMessageW(x.tray, user32.RegisterWindowMessageW("TaskbarCreated"), 0, 0)
    check("檔案總管重開：小圖示自己回來", gone and until(x.icon), gone)

    # ---- 當掉、關機、結束 ----
    kids = x.models()
    x.kill()
    check("程式當掉：模型跟著關（Job Object）", len(kids) >= 1 and until(lambda: not any(k.is_running() for k in kids), 10), kids)
    lock = data / "running.lock"
    x.info.write_text(json.dumps({**info, "version": "0.0.1"}), encoding="utf-8")
    y = Exe(exe, data, **env)
    check("當掉之後可以再開，先不載入模型", y.ready() and until(lambda: y.state() == "error", 10) and not y.models(), (y.port, y.state()))
    text = y("GET", "/api/journal")[1]["text"]
    check("當機記錄：每一步都有", all(f"完成 {s}" in text for s in ("檢查顯示卡記憶體", "載入模型", "模型暖機")) and "上次沒有正常結束" in text, text[-600:])
    y("POST", "/api/engine/start", {})
    check("按啟動就照常載入", until(lambda: y.state() == "ready", 40), y.state())
    kids = y.models()
    tray = y.tray
    ok = user32.SendMessageW(tray, WM_QUERYENDSESSION, 0, None)
    user32.SendMessageW(tray, WM_ENDSESSION, 1, None)
    check("關機：先把模型關掉", ok == 1 and until(lambda: not any(k.is_running() for k in kids), 8), (ok, kids))
    y.kill()
    z = Exe(exe, data, **env)
    check("關機後資料還在", z.ready() and z("GET", "/api/shelf")[1] and z("GET", "/api/settings")[1], z.port)
    check("關機不算當機，模型自己載入", until(lambda: z.state() == "ready", 40), z.state())
    until(lambda: z.state() == "ready", 40)
    kids = z.models()
    z.menu("結束")
    check("選單〔結束〕：程式、模型、門牌都收掉", until(lambda: z.proc.poll() is not None, 20) and z.proc.returncode == 0 and not z.info.exists() and not any(k.is_running() for k in kids), (z.proc.poll(), kids))
    check("紀錄檔裡沒有錯誤", not [t for t in (data / "logs").glob("graded-reader*.log") for t in t.read_text(encoding="utf-8").splitlines() if "Traceback" in t or "失敗" in t or "Error" in t],
          (data / "logs/graded-reader.log").read_text(encoding="utf-8")[-1500:].replace("x" * 100, ""))

    # ---- 開不起來時要講原因 ----
    import msvcrt
    with open(lock, "a+b") as f:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        server = fake_status()
        (data / "running.json").write_text(json.dumps({"port": server.server_port, "version": "9.9"}), encoding="utf-8")
        v = subprocess.Popen([str(exe)], env={**os.environ, "GRADED_READER_DATA": str(data), **env})
        h = until(lambda: next((h for h, c, t in windows(v.pid) if c == "#32770" and t == "graded-reader"), None), 20)
        said = " ".join(inside(h)) if h else ""
        shot("alert_other_version")
        check("別的版本在執行：跳訊息講清楚", "9.9" in said and "結束" in said, said)
        if h:
            user32.PostMessageW(h, WM_COMMAND, 2, 0)  # 只有一顆〔確定〕的訊息視窗，那顆的代號是 2
        check("按確定就結束", until(lambda: v.poll() is not None) and v.returncode == 1, v.poll())
        v.poll() is None and v.kill()
        server.shutdown()
    (data / "running.json").unlink(missing_ok=True)

    # ---- 沒有指定位置：資料長在程式旁邊，以前的自己搬過來 ----
    program, local = tmp / "D 磁碟/graded reader", tmp / "local"
    shutil.copytree(exe.parent, program)
    shutil.copytree(data, local / "graded-reader", ignore=shutil.ignore_patterns("running.*"))
    count = len(list((data / "books").glob("*.epub")))
    p = Exe(program / exe.name, program / "data", **{**env, "GRADED_READER_DATA": "", "LOCALAPPDATA": str(local)})
    check("資料放在程式資料夾", p.ready() and (program / "data/graded-reader.db").exists(), (p.port, list(program.iterdir())))
    s, got = p("GET", "/api/shelf")
    check("以前的書架自己搬過來、原本的還在", len(got["books"]) == count > 0 and len(list((program / "data/books").glob("*.epub"))) == count and (local / "graded-reader/graded-reader.db").exists(), got)
    s, got = p("GET", "/api/place")
    check("看得到放在哪裡、模型的預設位置", got["beside"] and got["default"] and os.path.samefile(pathlib.Path(got["models"]["folder"]).parent, program) and got["before"], got)
    got, _ = ask(p, "data", "選放書架、單詞本、改寫的資料夾", "pick_data", tmp)
    check("選資料的資料夾", same(got, tmp), got)
    p("POST", "/api/place/move", {"path": str(tmp / "另一個 位置")})
    check("開著的時候換位置", until(lambda: p("GET", "/api/place")[1]["move"]["state"] in ("done", "error"), 60) and p("GET", "/api/place")[1]["data"] == str(tmp / "另一個 位置"), p("GET", "/api/place")[1])
    s, got = p("POST", "/api/place/use", {"path": str(program / "data")})
    check("改用另一份：自己重開，同一個網址", s == 200 and got["restarting"] and until(lambda: (lambda at: at and os.path.samefile(at, program / "data"))(back(p)), 30), got)
    p.menu("結束")
    check("重開後小圖示照樣能結束", until(lambda: p.proc.poll() is not None, 20) and p.proc.returncode == 0, p.proc.poll())
    p.kill()

    # ---- 頁面全關自動結束、真的預設瀏覽器 ----
    env.pop("BROWSER")
    q = Exe(exe, data, **env)
    check("用電腦預設的瀏覽器打開", q.ready() and until(lambda: any(str(q.port) in " ".join(cmd(p)) for p in psutil.process_iter() if p.pid != q.proc.pid), 30), q.port)
    time.sleep(4)
    shot("default_browser")
    q("PUT", "/api/settings", {"idle_quit_min": 1})
    for p in psutil.process_iter():
        if p.name().lower() in ("msedge.exe", "chrome.exe", "firefox.exe"):
            try:
                p.kill()
            except psutil.Error:
                pass
    begin = time.monotonic()
    check("頁面全關 1 分鐘：自己結束", until(lambda: q.proc.poll() is not None, 110) and time.monotonic() - begin > 45 and q.proc.returncode == 0, time.monotonic() - begin)
    q.kill()

    if GGUF:
        real(exe, tmp, env)


def back(x):
    try:
        return x("GET", "/api/place")[1]["data"]
    except (OSError, http.client.HTTPException, KeyError):
        return None


def cmd(p):
    try:
        return p.cmdline()
    except psutil.Error:
        return []


def all_titles():
    out = []
    user32.EnumWindows(ENUM(lambda h, _: (user32.IsWindowVisible(h) and out.append(text_of(h))) or True), 0)
    return [t for t in out if t]


def in_notices(text):
    """Windows 自己的通知紀錄裡有沒有這句（測試的電腦開著勿擾，不會真的跳出來）。"""
    folder = pathlib.Path(os.environ["LOCALAPPDATA"]) / "Microsoft/Windows/Notifications"
    for f in folder.glob("wpndatabase.db*"):
        try:
            raw = f.read_bytes()
        except OSError:
            continue
        if text.encode() in raw or text.encode("utf-16-le") in raw:
            return True
    return False


def fake_status():
    import http.server

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            raw = b'{"version": "9.9"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def reader(x, book, ctl):
    """Firefox 開選書頁與閱讀頁：改寫出現、點字有卡片。流程的細節由 test_flow.py 等測，這裡看打包後整條接得起來。"""
    from playwright.sync_api import sync_playwright
    s, rich = x("POST", "/api/shelf/file", fx.rich_epub(ctl.parent / "rich.epub", unique=True).read_bytes(), **{"X-Filename": "rich.epub"})
    check("自己開啟的檔案", s == 200, rich)
    with sync_playwright() as pw:
        br = pw.firefox.launch()
        pg = br.new_page(viewport={"width": 1100, "height": 800}, locale="zh-TW")
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)) if "ResizeObserver" not in str(e) else None)
        save = lambda n: SHOTS and pg.screenshot(path=str(SHOTS / f"page_{n}.png"))
        pg.goto(f"http://127.0.0.1:{x.port}/")
        pg.get_by_text("Alice").first.wait_for(timeout=10000)
        pg.wait_for_timeout(600)
        save("shelf")
        pg.goto(f"http://127.0.0.1:{x.port}/read/{rich['id']}")
        pg.wait_for_selector("#cwfm-loading", state="detached", timeout=30000)
        pg.wait_for_function("window.__gr?.flow?.ch?.paras", timeout=15000)
        green = "(() => { const s = __gr.flow.state(); return s.green || s.kind === 'done' || __gr.flow.pages[0].some((i) => __gr.flow.shown.get(__gr.flow.ch.els[i])); })()"
        try:
            pg.wait_for_function(green, timeout=20000)
        except Exception:  # noqa: BLE001
            check("改寫送到閱讀頁", False, pg.evaluate("JSON.stringify(__gr.flow.state())"))
        pg.wait_for_timeout(800)
        pg.keyboard.press("Enter")
        try:
            pg.wait_for_function("[...__gr.flow.ch.doc.querySelectorAll('gr-s')].some((s) => s.textContent.startsWith('B1~'))", timeout=8000)
            check("閱讀頁顯示改寫", True)
        except Exception:  # noqa: BLE001
            check("閱讀頁顯示改寫", False, pg.evaluate("JSON.stringify(__gr.flow.state())"))
        pg.wait_for_timeout(400)
        save("read")
        check("閱讀頁沒有錯誤", not errs, errs[:3])
        br.close()


def real(exe, tmp, env):
    """真的下載 llama.cpp（跟使用者第一次使用一樣）、真的小模型跑出改寫。"""
    data = tmp / "real"
    x = Exe(exe, data, BROWSER=(tmp / "open.cmd").as_posix() + " %s", **env)
    check("第二個資料夾開得起來", x.ready())
    x("PUT", "/api/settings", {"native": "zh-Hant", "model_path": GGUF, "setup_done": True, "dwell_ms": 0})
    s, d = x("GET", "/api/download")
    check("只缺 llama.cpp", d["missing"] == ["llama"], d)
    x("POST", "/api/download/start", {})
    check("真的下載 llama.cpp、解壓縮", until(lambda: x("GET", "/api/download")[1]["now"]["state"] in ("done", "error"), 180) and x("GET", "/api/download")[1]["now"]["state"] == "done", x("GET", "/api/download")[1])
    check("真的模型載入、暖機", until(lambda: x.state() in ("ready", "error"), 240) and x.state() == "ready", x.engine())
    kids = x.models()
    check("llama-server 沒有自己的視窗", kids and not windows(kids[0].pid), kids)
    text = fx.ENGLISH[0]
    s, d = x("POST", "/api/ask/sentence", {"text": "The old man looked at the river and smiled."}, timeout=120)
    check("真的模型有回答", s == 200, (s, d))
    x("PUT", "/api/rewrite/plan", {"client": "t", "level": "B1", "paras": [{"text": text}], "pages": [[0]], "now": True})
    done = until(lambda: records(x), 120)
    check("真的模型串流出改寫、記進紀錄", done, x("GET", "/api/rewrite/stats")[1])
    x.kill()
    check("真的 llama-server 也跟著關", until(lambda: not any(k.is_running() for k in kids), 10), kids)


def records(x):
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(x("GET", "/api/export/records.zip")[1])) as z:
        rows = z.read("batches.jsonl").decode("utf-8").splitlines()
    return [r for r in map(json.loads, rows) if any(a.get("raw") for a in (json.loads(r["attempts"]) if isinstance(r["attempts"], str) else r["attempts"]))]


if __name__ == "__main__":
    faulthandler.dump_traceback_later(420, exit=True)  # 卡住時印出卡在哪
    where = pathlib.Path(tempfile.mkdtemp(prefix="gr 測試 "))
    try:
        main(pathlib.Path(sys.argv[1]).resolve(), pathlib.Path(sys.argv[2]).resolve(), where)
    except BaseException:
        shot("stopped")
        print(f"測試中斷；已找到 {BAD}", flush=True)
        for f in where.rglob("graded-reader.log"):
            print(f.read_text(encoding="utf-8", errors="replace")[-3000:].replace("x" * 100, ""))
        raise
    finally:
        for p in psutil.process_iter():
            if p.name().lower() in ("graded-reader.exe", "llama-server.exe"):
                p.kill()
        if SHOTS:
            for f in where.rglob("*.log"):
                if f.stat().st_size < 3 << 20:
                    shutil.copy(f, SHOTS / f"{f.parent.parent.name}_{f.name}")
        shutil.rmtree(where, ignore_errors=True)
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過：{BAD}")
    sys.exit(bool(BAD))
