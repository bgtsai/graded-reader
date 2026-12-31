"""關於與自動更新：簽章、更新清單、下載、換檔、換回舊版、頁面。用一份假的「打包好的程式」（sys.frozen 的 Python），從檢查到換好整個真的跑。
python3 tests/test_update.py [chromium firefox webkit] [--mutants]。只能在 Linux、macOS 跑；Windows 上真的 exe 由 test_windows_update.py 測。要 pip install cryptography。"""
import base64
import functools
import hashlib
import http.server
import json
import os
import pathlib
import shutil
import socket
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1])
HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / "build"), str(HERE)]
import caught
import fixtures  # noqa: E402,F401
import release  # noqa: E402
from graded_reader import __version__, swap, update  # noqa: E402

T0 = time.time()
BAD, ONLY = [], os.environ.get("ONLY", "")
NOTES = {"zh-Hant": ["可以自動更新", "修好幾個小問題"], "en": ["Updates itself", "Small fixes"]}
EXE = """#!%s
import sys, pathlib
here = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(here / "_internal"))
sys.dont_write_bytecode = True
sys.frozen, sys._MEIPASS, sys.executable = True, str(here / "_internal"), str(here / "graded-reader.exe")
if sys.argv[1:2] == ["--replace"]:
    from graded_reader.swap import run
    sys.exit(run(sys.argv[2]))
from graded_reader.__main__ import start
start()
"""


def check(name, ok, got=""):
    if not ok:
        BAD.append(name)
        print(f"FAIL {name}  {got!r}"[:700], flush=True)
    elif "-v" in sys.argv:
        print("ok  ", name, round(time.time() - T0), flush=True)


def until(fn, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        try:
            got = fn()
        except (OSError, ValueError, KeyError):
            got = None
        if got:
            return got
        time.sleep(0.05)
    return None


def new_key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    return rsa.generate_private_key(65537, 3072).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()


def refuses(fn):
    try:
        fn()
        return ""
    except update.BadUpdate as e:
        return str(e)


# ---- 簽章與清單 ----
def signatures(tmp, pem):
    sign, public = release.signer(pem)
    data, good = b"abc", sign(b"abc")
    check("簽章對：通過", update.signed(data, good, public))
    check("內容改一個字：不過", not update.signed(b"abd", good, public))
    n = int.from_bytes(good, "big")
    check("簽章改一個位元：不過", not update.signed(data, (n ^ 1).to_bytes(384, "big"), public) and not update.signed(data, good[1:], public))
    check("程式裡的指紋跟 repo 的一樣", update.KEY == (ROOT / "build/release_key.sha256").read_text().split()[0])
    folder = tmp / "small"
    (folder / "_internal").mkdir(parents=True)
    (folder / "graded-reader.exe").write_text("x")
    (folder / "_internal/a").write_text("y")
    path, feed = release.make(folder, tmp / "out", pem, "2.0.0", "2027-01-01", NOTES)
    raw = feed.read_bytes()
    check("別人的金鑰簽的：不用", "簽章" in refuses(lambda: update.read_feed(raw)))
    real, update.KEY = update.KEY, hashlib.sha256(public).hexdigest()
    try:
        m = update.read_feed(raw)
        check("清單讀得出來", m["version"] == "2.0.0" and m["notes"] == NOTES and m["size"] == path.stat().st_size, m)
        d = json.loads(raw)
        inside = json.loads(base64.b64decode(d["manifest"]))
        evil = base64.b64encode(json.dumps({**inside, "sha256": "0" * 64}).encode()).decode()
        check("清單改過：不用", "簽章" in refuses(lambda: update.read_feed(json.dumps({**d, "manifest": evil}).encode())))
        for bad in ({"file": "../a.zip"}, {"app": "other"}, {"version": "2"}, {"size": "9"}, {"sha256": "x"}):
            text = json.dumps({**inside, **bad}).encode()
            check(f"簽過但內容不合：{bad}", refuses(lambda: update.read_feed(json.dumps({"key": d["key"], "manifest": base64.b64encode(text).decode(), "signature": base64.b64encode(sign(text)).decode()}).encode())))
        check("亂七八糟的回應", all(refuses(lambda: update.read_feed(x)) for x in (b"", b"[]", b"<html>", b'{"key":"a"}')))
    finally:
        update.KEY = real
    check("版本照數字比", update.number("1.10.0") > update.number("1.9.9"))
    check("說明照母語，沒有就用英文", update.changes("", "zh-Hant", NOTES) == NOTES["zh-Hant"] and update.changes("", "ja", NOTES) == NOTES["en"])
    names = update.unpack(path, tmp / "x1")
    check("解開", names == ["_internal", "graded-reader.exe"], names)
    import zipfile
    for bad in ("graded-reader/data/a", "other/a", "graded-reader/../a", "graded-reader/Models/a"):
        shutil.copy(path, tmp / "bad.zip")
        with zipfile.ZipFile(tmp / "bad.zip", "a") as z:
            z.writestr(bad, "z")
        check("不該有的路徑不解開", refuses(lambda: update.unpack(tmp / "bad.zip", tmp / "x2")), bad)
    real = release.notes, release.__version__
    try:
        release.__version__ = "1.2.0"
        release.notes = lambda version="": NOTES
        check("版本大、有說明才發", (release.due(""), release.due("v1.1.9"), release.due("v1.2.0"), release.due("v1.10.0")) == ("publish", "publish", "skip", "skip"))
        release.notes = lambda version="": None
        check("沒寫說明就不發", release.due("v1.0.0") == "skip")
    finally:
        release.notes, release.__version__ = real


# ---- 整個換一次 ----
class Site(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def build(folder, version, pin, site, broken="", migrate=False):
    """一份假的「打包好的程式」。broken＝開不起來的方式。"""
    inner = folder / "_internal"
    inner.mkdir(parents=True)
    for name in ("graded_reader", "packs", "ui", "web"):
        shutil.copytree(ROOT / name, inner / name, ignore=shutil.ignore_patterns("__pycache__", "fonts"))
    (inner / "changes.json").write_text(json.dumps({version: {"zh-Hant": [f"這是 {version}"], "en": [f"This is {version}"]}}), encoding="utf-8")
    p = inner / "graded_reader"
    edit = lambda f, a, b: (p / f).write_text((p / f).read_text(encoding="utf-8").replace(a, b), encoding="utf-8")
    edit("__init__.py", f'"{__version__}"', f'"{version}"')
    edit("update.py", update.KEY, pin)
    edit("update.py", 'FEED = f"{REPO}/releases/latest/download/update.json"', f'FEED = "{site}/latest/update.json"')
    edit("update.py", '"url": f"{REPO}/releases/download/v', f'"url": f"{site}/v')
    if migrate:
        edit("db.py", "\nMIGRATIONS = [", "\nLATER = 'CREATE TABLE later(x)'\nMIGRATIONS = [")
        edit("db.py", "\nSETTING_MIGRATIONS = [", "\nMIGRATIONS.append(LATER)\nSETTING_MIGRATIONS = [")
    if broken == "crash":
        edit("server.py", "        self.words = Words(", "        raise RuntimeError('壞掉了')\n        self.words = Words(")
    if broken == "swap":
        edit("swap.py", "def run(path):\n", "def run(path):\n    return 3\n")
    (folder / "先看這裡.txt").write_text(version, encoding="utf-8")
    exe = folder / "graded-reader.exe"
    exe.write_text(EXE % sys.executable, encoding="utf-8")
    exe.chmod(0o755)


class Machine:
    """使用者的電腦：一份程式、一個發布的地方。"""
    def __init__(self, tmp, pem, old="1.0.0"):
        self.tmp, self.pem = tmp, pem
        self.pin = hashlib.sha256(release.signer(pem)[1]).hexdigest()
        self.web = tmp / "site"
        self.web.mkdir(parents=True)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Site, directory=str(self.web)))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.site = f"http://127.0.0.1:{self.server.server_port}"
        self.folder = tmp / "程式 資料夾"
        build(self.folder, old, self.pin, self.site)
        (self.folder / "我的筆記.txt").write_text("別動我")
        self.opened, self.port = tmp / "opened", None
        with socket.socket() as free:  # 不用平常的埠：更新後沒照原本的埠開，才看得出來
            free.bind(("127.0.0.1", 0))
            self.first = free.getsockname()[1]
        (tmp / "browser").write_text(f"#!/bin/sh\necho \"$1\" >> '{self.opened}'\n")
        (tmp / "browser").chmod(0o755)
        self.env = {**os.environ, "BROWSER": str(tmp / "browser"), "HOME": str(tmp / "home"), "CALIBRE_CONFIG_DIRECTORY": os.devnull}
        self.env.pop("LOCALAPPDATA", None)

    def publish(self, version, **how):
        made = self.tmp / f"made-{version}"
        build(made, version, self.pin, self.site, **how)
        path, feed = release.make(made, self.tmp / f"out-{version}", self.pem, version, "2027-01-01", NOTES)
        (self.web / f"v{version}").mkdir()
        (self.web / "latest").mkdir(exist_ok=True)
        shutil.move(path, self.web / f"v{version}" / path.name)
        shutil.move(feed, self.web / "latest" / "update.json")

    def open(self):
        self.proc = subprocess.Popen([str(self.folder / "graded-reader.exe"), "--port", str(self.first)], env=self.env, cwd=self.tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.port = until(self.door)
        return self.port

    def door(self):
        return json.loads((self.folder / "data/running.json").read_text())["port"]

    def __call__(self, method, path, body=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(r, timeout=20) as a:
            return json.loads(a.read())

    def state(self):
        return self("GET", "/api/update")

    def version(self):
        return self("GET", "/api/status")["version"]

    def db(self, sql, *args):
        c = sqlite3.connect(self.folder / "data/graded-reader.db")
        try:
            return c.execute(sql, args).fetchall()
        finally:
            c.close()

    def log(self):
        return "".join(p.read_text(encoding="utf-8", errors="replace")[-1500:] for p in (self.folder / "update/log.txt", self.folder / "data/logs/graded-reader.log") if p.exists())

    def close(self):
        self.server.shutdown()
        me = str(self.tmp)
        for p in pathlib.Path("/proc").glob("[0-9]*"):
            try:
                if me in (p / "cmdline").read_text() and int(p.name) != os.getpid():
                    os.kill(int(p.name), signal.SIGKILL)
            except (OSError, ValueError):
                pass


def whole(tmp, pem, names):
    m = Machine(tmp, pem)
    try:
        check("開得起來", m.open(), m.log())
        m("PUT", "/api/settings", {"native": "zh-Hant", "setup_done": True, "idle_quit_min": 0})
        s = m.state()
        check("這一版改了什麼", s["version"] == "1.0.0" and s["changes"] == ["這是 1.0.0"] and s["state"] == "idle" and not s["why"], s)
        m("POST", "/api/update/check", {})
        check("還沒有發布過：已經是最新的", until(lambda: m.state()["state"] == "latest"), m.state())
        try:
            m("POST", "/api/update/start", {})
            check("沒有新版不能按更新", False)
        except urllib.error.HTTPError as e:
            check("沒有新版不能按更新", e.code == 409)
        m.publish("1.0.0")
        m("POST", "/api/update/check", {})
        check("一樣的版本：已經是最新的", until(lambda: m.state()["state"] == "latest"), m.state())

        # 換檔的那一份開不起來：什麼都不動
        m.publish("1.1.0", broken="swap")
        m("POST", "/api/update/check", {})
        found = until(lambda: m.state() if m.state()["state"] == "found" else None)
        check("有新版", found and found["new"]["version"] == "1.1.0" and found["new"]["changes"] == NOTES["zh-Hant"], found)
        m("POST", "/api/update/start", {})
        s = until(lambda: m.state() if m.state()["state"] == "error" else None)
        check("新版打不開：不換、照常用", s and "打不開" in s["message"] and m.version() == "1.0.0" and m.proc.poll() is None, (s, m.log()))

        # 下載到的跟清單不一樣
        m.publish("1.2.0")
        z = m.web / "v1.2.0/graded-reader-1.2.0.zip"
        good = z.read_bytes()
        z.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
        m("POST", "/api/update/check", {})
        until(lambda: m.state()["state"] == "found")
        m("POST", "/api/update/start", {})
        s = until(lambda: m.state() if m.state()["state"] == "error" else None)
        check("下載到的內容不對：不換", s and "內容不對" in s["message"] and m.version() == "1.0.0", s)
        z.write_bytes(good)

        # 新版開到一半壞掉，資料庫已經升級了：整個換回來
        m.publish("1.3.0", broken="crash", migrate=True)
        before = m.db("PRAGMA user_version")[0][0]
        pid = m.proc.pid
        m("POST", "/api/update/check", {})
        until(lambda: m.state()["state"] == "found")
        opened = len(m.opened.read_text().split())
        m("POST", "/api/update/start", {})
        check("舊的結束了", until(lambda: m.proc.poll() is not None, 60))
        s = until(lambda: m.state() if m.door() == m.port and m.state()["state"] == "error" else None, 60)
        check("新版開不起來：換回舊版，講原因", s and "1.3.0" in s["message"] and "壞掉了" in s["message"] and m.version() == "1.0.0", (s, m.log()))
        check("資料庫換回升級前的", m.db("PRAGMA user_version")[0][0] == before and not m.db("SELECT 1 FROM sqlite_master WHERE name='later'"), m.db("PRAGMA user_version"))
        check("升級過的那一份也留著", list((m.folder / "data/backups").glob("graded-reader_undone_*.db")))
        check("設定還在", m("GET", "/api/settings")["values"]["idle_quit_min"] == 0)
        check("換回來之後不另外開瀏覽器", len(m.opened.read_text().split()) == opened, m.opened.read_text())
        check("更新用的檔案清掉了", until(lambda: not {p.name for p in (m.folder / "update").iterdir()} - {"failed.json", "log.txt"} - {p.name for p in (m.folder / "update").glob("*.zip")}, 30), list((m.folder / "update").iterdir()))

        # 真的換成新版，從頁面按
        m.publish("1.4.0", migrate=True)
        for k, name in enumerate(names):
            page(m, name, last=k == len(names) - 1)
        check("最外層是新的", (m.folder / "先看這裡.txt").read_text(encoding="utf-8") == "1.4.0")
        check("別的檔案沒有動", (m.folder / "我的筆記.txt").read_text() == "別動我")
        check("資料庫升級了", m.db("PRAGMA user_version")[0][0] == before + 1)
        check("設定跟著", m("GET", "/api/settings")["values"]["idle_quit_min"] == 0)
        check("更新完，用過的檔案都清掉", until(lambda: {p.name for p in (m.folder / "update").iterdir()} <= {"log.txt"}, 30), list((m.folder / "update").iterdir()))
        check("只有一份在執行", pid and m.version() == "1.4.0")
    finally:
        m.close()


def page(m, name, last):
    """〔設定〕的「關於」：檢查、更新、頁面自己接回來。最後一種瀏覽器才真的換。"""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        br = getattr(pw, name).launch()
        pg = br.new_page(viewport={"width": 1100, "height": 800}, locale="zh-TW")
        pg.set_default_timeout(8000)
        errs = []
        pg.on("pageerror", lambda e: "ResizeObserver loop" in str(e) or errs.append(str(e)))
        pg.goto(f"http://127.0.0.1:{m.port}/#set=about")
        ok = lambda label, *a: check(f"{name} {label}", *a)
        room = pg.locator(".gr-sides-room")
        room.get_by_text("graded-reader 1.0.0").wait_for()
        if m.state()["state"] == "error":  # 前一種瀏覽器已經按過檢查的話就沒有了
            text = until(lambda: room.inner_text() if "沒有成功" in room.inner_text() else None, 5)
            ok("上次沒換成的原因看得到", text and "這是 1.0.0" in text, room.inner_text())
        room.get_by_role("button", name="檢查更新").click()
        room.get_by_text("有新版 1.4.0").wait_for()
        text = room.inner_text()
        ok("新版改了什麼", "可以自動更新" in text and "沒有成功" not in text, text)
        if os.environ.get("SHOTS"):
            pg.screenshot(path=f"{os.environ['SHOTS']}/update_{name}.png")
        if last:
            other = br.new_page()
            other.goto(f"http://127.0.0.1:{m.port}/words")
            was = [x.evaluate("performance.timeOrigin") for x in (pg, other)]
            room.get_by_role("button", name="更新", exact=True).click()
            back = until(lambda: m.door() == m.port and m.version() == "1.4.0", 60)
            ok("換成新版，網址不變", back, m.log())
            ok("開著的頁面自己重新載入", until(lambda: all(again(x, t) for x, t in zip((pg, other), was)), 30), errs)
            pg.goto("about:blank")
            pg.goto(f"http://127.0.0.1:{m.port}/#set=about")
            room.get_by_text("graded-reader 1.4.0").wait_for()
            ok("新版的說明", until(lambda: "這是 1.4.0" in room.inner_text(), 5), room.inner_text())
        ok("沒有錯誤", not errs, errs[:3])
        br.close()


def again(pg, was):
    """這一頁重新載入過、而且載好了。"""
    try:
        return pg.evaluate("(was) => performance.timeOrigin !== was && document.readyState === 'complete'", was)
    except Exception:  # noqa: BLE001 — 正在重新載入
        return False


# ---- 換檔的細節：檔案被占用、舊的不結束 ----
def pieces(tmp, pem):
    base = tmp / "p"
    program, here = base / "program", base / "program/update"
    fresh = here / "fresh/graded-reader"
    fresh.mkdir(parents=True)
    for n in ("a", "b"):
        (program / n).write_text("old")
        (fresh / n).write_text("new")
    con = sqlite3.connect(base / "x.db")
    con.executescript("CREATE TABLE t(v); INSERT INTO t VALUES(1); PRAGMA user_version=3;")
    con.close()
    job = {"from": "1", "version": "2", "pid": 2 ** 22 - 7, "program": str(program), "fresh": str(fresh), "names": ["a", "b", "c"], "databases": [str(base / "x.db")], "start": [sys.executable, "-c", "open('ran','a').write('x')"]}
    path = here / "job.json"
    path.write_text(json.dumps(job))
    move, swap.MOVE_S = swap.MOVE_S, 0.3
    try:
        code = swap.run(path)  # c 不存在，換到一半失敗
        got = [(program / n).read_text() for n in ("a", "b")]
        check("換到一半換不掉：全部放回去，再打開舊的", code == 1 and got == ["old", "old"] and until(lambda: (program / "ran").read_text() == "x"), (code, got))
        d = json.loads((here / "failed.json").read_text())
        check("記下是換檔失敗", d["step"] == "move" and (here / "done").exists(), d)
    finally:
        swap.MOVE_S = move
    quit_, swap.QUIT_S = swap.QUIT_S, 0.5
    try:
        (program / "ran").unlink()
        path.write_text(json.dumps({**job, "pid": os.getpid()}))
        code = swap.run(path)
        check("舊的一直不結束：不換", code == 1 and json.loads((here / "failed.json").read_text())["step"] == "quit" and not (program / "ran").exists())
    finally:
        swap.QUIT_S = quit_


MUTANTS = [
    ("update.py", "hashlib.sha256(key).hexdigest() != KEY or ", "", "別人的金鑰簽的：不用"),
    ("update.py", " or not signed(text, signature, key):", ":", "清單改過：不用"),
    ("update.py", 'if number(m["version"]) <= number(__version__):', "if False:", "一樣的版本：已經是最新的"),
    ("update.py", 'parts[0] != APP or ".." in parts', 'parts[0] != APP', "不該有的路徑不解開"),
    ("update.py", "OURS & {n.lower() for n in names} or ", "", "不該有的路徑不解開"),
    ("swap.py", "        _restore(kept, say)\n", "", "資料庫換回升級前的"),
    ("swap.py", "        _back(program, old, broken, out, put)\n        raise Failed(\"move\"", "        raise Failed(\"move\"", "換到一半換不掉：全部放回去，再打開舊的"),
    ("update.py", '"--port", str(self.port), ', "", "換回舊版，講原因"),  # 換了埠，先走到的是這一條
    ("__main__.py", "again = program is not None or args.again", "again = program is not None", "換回來之後不另外開瀏覽器"),
]


def mutants():
    def one(m):
        file, old, new, want = m
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            for d in ("graded_reader", "packs", "ui", "web", "build", "model-test"):
                shutil.copytree(ROOT / d, root / d, ignore=shutil.ignore_patterns("__pycache__", "fonts", "out"))
            shutil.copy(ROOT / "changes.json", root)
            p = root / "graded_reader" / file
            s = p.read_text(encoding="utf-8")
            assert s.count(old) == 1, (file, old, s.count(old))
            p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, __file__, "chromium"], env={**os.environ, "GR_ROOT": t}, capture_output=True, text=True, timeout=500)
            fails = [x[5:].split("  ")[0] for x in r.stdout.splitlines() if x.startswith("FAIL ")]
            return any(want in f for f in fails), want, fails, r.stderr[-300:]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as ex:
        out = list(ex.map(caught.marking(one), caught.left([m for m in MUTANTS if not ONLY or any(x in m[3] for x in ONLY.split("|"))])))
    for ok, want, fails, err in out:
        if not ok:
            print("沒抓到", want, fails[:4], err)
    print(f"反證 {sum(o[0] for o in out)}/{len(out)} 抓到")
    return all(o[0] for o in out)


if __name__ == "__main__":
    os.environ["CALIBRE_CONFIG_DIRECTORY"] = os.devnull
    pem = new_key()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        try:
            signatures(pathlib.Path(t), pem)
            pieces(pathlib.Path(t), pem)
            whole(pathlib.Path(t) / "whole", pem, [a for a in sys.argv[1:] if not a.startswith("-")] or ["chromium"])
        except BaseException:
            print(f"測試中斷；已找到 {BAD}")
            raise
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    if BAD:
        sys.exit(1)
    if "--mutants" in sys.argv:
        sys.exit(not mutants())
