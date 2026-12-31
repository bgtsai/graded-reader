"""桌面程式的判斷邏輯：只開一份、自動結束、通知、下載。不需要 Windows。
python3 tests/test_desktop.py [--mutants]"""
import hashlib
import http.server
import io
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

ROOT = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1])
sys.path.insert(0, str(ROOT))
import caught
import fixtures  # noqa: E402,F401 — 作業系統是英文時（Actions 的 Windows），測試照樣從繁體中文開始
WINDOWS = os.name == "nt"
BAD, ONLY = [], os.environ.get("ONLY", "")  # ONLY="檢查名稱|…" 只跑幾條反證


def check(name, ok, got=""):
    if not ok:
        BAD.append(name)
        print(f"FAIL {name}  {got!r}"[:400], flush=True)
    elif "-v" in sys.argv:
        print("ok  ", name)


def until(fn, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.02)
    return False


class Fake:
    """設定與頁面數的替身。"""
    def __init__(self, **values):
        self.values, self.pages, self.last_page = values, 0, 0.0

    def get(self, key):
        return self.values[key]

    def count(self):
        return self.pages


def idle(desktop):
    f, clock, busy = Fake(idle_quit_min=10), [1000.0], [False]
    q = desktop.IdleQuit(f, f, lambda: busy[0], lambda: clock[0])

    def later(seconds):
        """每 5 秒問一次，回傳第幾秒說要結束。"""
        for n in range(5, seconds + 1, 5):
            clock[0] += 5
            if q.due():
                return n
        return None
    check("頁面全關 10 分鐘才結束", later(1200) == 600)
    f.pages = 1
    check("有頁面就不結束", later(3600) is None)
    f.pages = 0
    check("最後一頁關掉才開始算", later(595) is None and later(5) == 5)
    q.alone = 0
    later(500)
    f.last_page = 1.0
    check("兩次之間開過又關掉，重新算", later(500) is None)
    q.alone = 0
    busy[0] = True
    check("下載中不結束", later(3600) is None)
    busy[0] = False
    later(300)
    clock[0] += 8 * 3600
    check("睡眠醒來不會馬上結束", not q.due() and later(595) is None and later(5) == 5)
    q.alone, f.values["idle_quit_min"] = 0, 0
    check("設 0 不自動結束", later(36000) is None)


def notices(mod):
    sent = []

    class Hub:
        def send(self, kind, **d):
            sent.append((kind, d))
            if looking[0]:
                n.seen(d["id"])
    looking, pops = [False], []
    f = Fake(notify_ready=True)
    mod.SEEN_WAIT_S = 0.1
    n = mod.Notice(Hub(), f)
    n.popup = pops.append

    def start(*states):
        n.engine_started()
        for s in states:
            n.engine(s, s)
        time.sleep(0.25)
        out = list(pops)
        pops.clear()
        return out
    check("沒在看：準備好跳一次通知", len(start("loading", "warming", "ready", "ready")) == 1)
    check("頁面也收到同一句", sent and sent[-1][0] == "notice" and "準備好" in sent[-1][1]["text"], sent)
    n.engine("loading", "")
    n.engine("ready", "")
    time.sleep(0.25)
    check("當掉自己重開好的不講", pops == [], pops)
    check("載入失敗也通知，講原因", start("loading", "error") == ["error"])
    looking[0] = True
    sent.clear()
    check("正在看頁面：不跳系統通知", start("loading", "ready") == [] and len(sent) == 1, sent)
    looking[0], f.values["notify_ready"] = False, False
    sent.clear()
    check("關掉就都不講", start("loading", "ready") == [] and not sent)


class Files(http.server.BaseHTTPRequestHandler):
    data, cut, ranges, plain, gate = {}, [], [], [False], threading.Event()

    def log_message(self, *a):
        pass

    def do_GET(self):
        raw, asked = self.data[self.path], self.headers.get("Range")
        self.ranges.append(asked)
        begin = int(asked[6:-1]) if asked and not self.plain[0] else 0
        self.send_response(206 if begin else 200)
        self.send_header("Content-Length", str(len(raw) - begin))
        self.end_headers()
        body = raw[begin:]
        if self.cut:
            body = body[:self.cut.pop(0)]
        for i in range(0, len(body), 1 << 16):
            try:
                self.wfile.write(body[i:i + (1 << 16)])
            except OSError:
                return
            self.gate.wait(10)


def downloads(mod, tmp):
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("inner/llama-server.exe", b"exe")
        f.writestr("inner/ggml.dll", b"dll")
    files = {"/l.zip": z.getvalue(), "/m.gguf": os.urandom(3 << 20)}
    Files.data = files
    Files.gate.set()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Files)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    mod.ITEMS[:] = [{"id": i, "label": i, "file": p[1:], "size": len(files[p]), "url": f"http://127.0.0.1:{srv.server_port}{p}", "sha256": hashlib.sha256(files[p]).hexdigest()} for i, p in (("llama", "/l.zip"), ("model", "/m.gguf"))]
    mod.RETRY_S, mod.EVERY_S, mod.CHUNK = 0.05, 0, 1 << 16
    done, states = [], []
    d = mod.Downloader(tmp / "models", lambda: states.append(dict(d.snapshot())), done.append)
    both = ["llama", "model"]
    end = lambda: until(lambda: not d.busy)

    def go(folder, ids=both):
        done.clear()
        states.clear()
        Files.ranges.clear()
        d.start(str(folder), ids)
        end()
        return d.state

    a = tmp / "還沒建立" / "models"
    room = d.look(str(a), both)
    check("還沒下載：要下載多少、資料夾還沒建立也看得到剩餘空間", room["left"] == sum(map(len, files.values())) and room["free"] > 0 and room["fits"], room)
    Files.cut[:] = [None, 1000, 500_000]  # 模型斷兩次
    check("下載兩樣，斷線會接著下載", go(a) == "done" and Files.ranges[2:] == ["bytes=1000-", "bytes=501000-"], (d.message, Files.ranges))
    check("路徑可以直接用", done and pathlib.Path(done[0]["llama_path"], "llama-server.exe").is_file() and pathlib.Path(done[0]["model_path"]).read_bytes() == files["/m.gguf"], done)
    check("zip 與半成品都清掉", sorted(p.name for p in a.iterdir()) == [mod.LLAMA_DIR, "m.gguf"], list(a.iterdir()))
    seen = [s["done"] for s in states]
    check("進度走到底、不超過", max(seen) == states[-1]["total"] and seen[-1] == states[-1]["total"], states[-1])
    check("已經有的檢查過就用，不重新下載", go(a) == "done" and not Files.ranges and d.look(str(a), both)["left"] == 0, Files.ranges)
    (a / "m.gguf").write_bytes(b"x" * len(files["/m.gguf"]))
    check("現有的檔壞了就重新下載", go(a, ["model"]) == "done" and (a / "m.gguf").read_bytes() == files["/m.gguf"])

    b = tmp / "b"
    b.mkdir()
    (b / "m.gguf.part").write_bytes(files["/m.gguf"][:5000])
    Files.plain[0] = True
    check("伺服器不接受續傳就從頭", go(b, ["model"]) == "done" and (b / "m.gguf").read_bytes() == files["/m.gguf"] and len(Files.ranges) == 1, Files.ranges)
    Files.plain[0] = False
    good, files["/m.gguf"] = files["/m.gguf"], b"y" * len(files["/m.gguf"])
    c = tmp / "c"
    check("內容不對：不使用、刪掉", go(c, ["model"]) == "error" and not list(c.iterdir()) and not done, d.message)
    files["/m.gguf"] = good

    Files.gate.clear()
    done.clear()
    d.start(str(c), ["model"])
    until(lambda: d.done > 0)
    threading.Timer(0.2, Files.gate.set).start()
    d.stop()
    part = c / "m.gguf.part"
    check("停止：半成品留著", end() and d.state == "idle" and part.exists() and not done, d.state)
    size = part.stat().st_size
    check("再按下載會接著", go(c, ["model"]) == "done" and Files.ranges == [f"bytes={size}-"], Files.ranges)

    spare, mod.SPARE = mod.SPARE, 1 << 60
    try:
        d.start(str(tmp / "d"), ["model"])
        check("空間不夠：先擋", False)
    except mod.DownloadError as e:
        check("空間不夠：先擋", "空間不夠" in str(e) and not (tmp / "d").exists(), e)
    mod.SPARE = spare
    srv.shutdown()
    srv.server_close()
    d.start(str(tmp / "e"), ["model"])
    check("連不上：試幾次就放棄、講原因", until(lambda: not d.busy, 40) and d.state == "error" and "下載不下來" in d.message, d.message)
    try:
        d.where("models")
        check("要完整路徑", False)
    except mod.DownloadError:
        check("要完整路徑", True)


def process(desktop, tmp):
    """真的開兩份：第二份叫出第一份；第一份當掉後，鎖自己放開。"""
    data, home = tmp / "one", tmp / "bin"
    home.mkdir()
    opened = tmp / "opened.txt"
    if WINDOWS:
        (home / "browser.cmd").write_text(f'@echo %1>>"{opened}"\n', encoding="mbcs")
        browser = (home / "browser.cmd").as_posix() + " %s"
    else:
        (home / "browser").write_text(f"#!/bin/sh\necho \"$1\" >> '{opened}'\n")
        (home / "browser").chmod(0o755)
        browser = str(home / "browser")
    env = {**os.environ, "BROWSER": browser, "PYTHONPATH": str(ROOT)}
    cmd = [sys.executable, "-m", "graded_reader", "--data", str(data), "--port", "0"]
    pages = lambda: opened.read_text().split() if opened.exists() else []
    first = subprocess.Popen(cmd, env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        check("啟動後開瀏覽器", until(lambda: len(pages()) == 1, 15), pages())
        info = json.loads((data / "running.json").read_text())
        check("打開的是自己的網址", pages() == [desktop.url(info["port"])], pages())
        second = subprocess.Popen(cmd, env=env, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ended = until(lambda: second.poll() is not None, 15)
        second.kill()
        check("再開一次：叫出現有的就結束", ended and second.wait() == 0 and until(lambda: len(pages()) == 2) and len(set(pages())) == 1 and first.poll() is None, pages())
        (data / "running.json").write_text(json.dumps({**info, "version": "old"}))
        real = desktop.__version__
        desktop.__version__ = "9.9"
        try:
            desktop.Instance(data).take(lambda u: None)
            check("別的版本在執行：講清楚", False)
        except desktop.Another as e:
            check("別的版本在執行：講清楚", real in str(e) and "結束" in str(e), e)
        desktop.__version__ = real
        first.kill()
        first.wait()
        again = desktop.Instance(data)
        check("當掉之後可以再開", again.take(lambda u: check("不要打開已經不在的網址", False, u)) is True)
        desktop.TAKE_LIMIT_S = 0.5
        try:
            desktop.Instance(data).take(lambda u: None)
            check("占著卻沒回應：講清楚", False)
        except desktop.Another as e:
            check("占著卻沒回應：講清楚", "沒有回應" in str(e), e)
        again.release()
        third = subprocess.Popen(cmd, env=env, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        until(lambda: len(pages()) == 3, 15)
        if WINDOWS:  # 沒有 Ctrl+C 可以送；正常結束由 test_windows.py 按小圖示的〔結束〕測
            third.kill()
            third.wait()
            return
        third.send_signal(signal.SIGINT)
        check("正常結束：門牌拿掉", third.wait(15) == 0 and not (data / "running.json").exists())
    finally:
        for p in (first,):
            if p.poll() is None:
                p.kill()


def program(tmp):
    """選單、自動結束接起來、關機。"""
    from graded_reader import __main__ as main, desktop
    p = main.Program(tmp / "two", 0)
    items = lambda: {i[0]: i for i in desktop.menu(p.app, p.port, p.quit, p.logs) if i}
    p.app.start_engine()
    check("選單：沒選模型時不能按暫停", list(items()) == ["開啟", "暫停模型", "背景處理（開／關）：開", "開啟紀錄資料夾", "結束"] and items()["暫停模型"][1] is False, list(items()))
    p.app.engine.state = "paused"
    check("選單：暫停時變成啟動", items().get("啟動模型", (0, 0))[1] is True)
    p.app.settings.update({"idle_quit_min": 1})
    tick, desktop.TICK_S = desktop.TICK_S, 0.05
    make = desktop.IdleQuit
    clock = iter(range(0, 10**6, 20))
    desktop.IdleQuit = lambda *a: make(*a, now=lambda: next(clock))
    t = threading.Thread(target=p.run, args=(lambda port: None,), daemon=True)
    t.start()
    t.join(8)
    check("時間到真的會結束", not t.is_alive())
    desktop.TICK_S, desktop.IdleQuit = tick, make
    p.end_session()
    p.close()
    check("關機時先收過，再收一次也沒事", True)


def run(tmp):
    from graded_reader import desktop, download, notice
    idle(desktop)
    notices(notice)
    downloads(download, tmp)
    process(desktop, tmp)
    program(tmp)


MUTANTS = [
    ("desktop.py", "if self.hub.count() or been or", "if been or", "有頁面就不結束"),
    ("desktop.py", "or been or", "or", "兩次之間開過又關掉，重新算"),
    ("desktop.py", "or self.busy() or", "or", "下載中不結束"),
    ("desktop.py", " or step > SLEPT_S:", ":", "睡眠醒來不會馬上結束"),
    ("desktop.py", "return bool(limit) and", "return", "設 0 不自動結束"),
    ("desktop.py", "fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)", "pass", "再開一次：叫出現有的就結束"),
    ("desktop.py", "if other[\"version\"] != __version__:", "if False:", "別的版本在執行：講清楚"),
    ("desktop.py", "        self._info.unlink(missing_ok=True)", "        pass", "正常結束：門牌拿掉"),
    ("notice.py", 'if state == "ready" and self._fresh:', 'if state == "ready":', "當掉自己重開好的不講"),
    ("notice.py", "if not seen.wait(SEEN_WAIT_S) and self.popup:", "if self.popup:", "正在看頁面：不跳系統通知"),
    ("notice.py", 'if always or self.settings.get("notify_ready"):', "if True:", "關掉就都不講"),
    ("notice.py", 'elif state == "error":', "elif False:", "載入失敗也通知，講原因"),
    ("download.py", '**({"Range": f"bytes={have}-"} if have else {})', "", "下載兩樣，斷線會接著下載"),
    ("download.py", "if have and r.status != 206:", "if False:", "伺服器不接受續傳就從頭"),
    ("download.py", 'return h.hexdigest() == item["sha256"]', "return True", "內容不對：不使用、刪掉"),
    ("download.py", 'if not room["fits"]:', "if False:", "空間不夠：先擋"),
    ("download.py", "        archive.unlink()\n", "", "zip 與半成品都清掉"),
    ("__main__.py", "            if idle.due():", "            if False:", "時間到真的會結束"),
]


def mutants():
    def one(m):
        file, old, new, want = m
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            shutil.copytree(ROOT / "graded_reader", root / "graded_reader", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "packs", root / "packs")
            p = root / "graded_reader" / file
            s = p.read_text(encoding="utf-8")
            assert s.count(old) == 1, (file, old, s.count(old))
            p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, __file__], env={**os.environ, "GR_ROOT": t}, capture_output=True, text=True, timeout=300)
            fails = [x[5:].split("  ")[0] for x in r.stdout.splitlines() if x.startswith("FAIL ")]
            return want in fails, want, fails, r.stderr[-300:]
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
    with tempfile.TemporaryDirectory() as t:
        try:
            run(pathlib.Path(t))
        except BaseException:
            print(f"測試中斷；已找到 {BAD}")
            raise
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    if BAD:
        sys.exit(1)
    if "--mutants" in sys.argv:
        sys.exit(not mutants())
