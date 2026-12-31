"""不讓電腦當掉的保護：顯示卡記憶體、斷線就停、當機記錄。沒有顯示卡，用假的。
python3 tests/test_safety.py [--mutants] [--shots 資料夾]"""
import ctypes
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("GR_ROOT") or HERE.parent)
sys.path.insert(0, str(ROOT))
import caught
import fixtures as fx  # noqa: E402 — 作業系統是英文時（Actions 的 Windows），測試照樣從繁體中文開始
WINDOWS = os.name == "nt"
LLAMA = os.environ.get("FAKE_LLAMA") or str(HERE / "fake_llama.py")
BAD = []
CARD = "NVIDIA GeForce GTX 1080 Ti"


def check(name, ok, got=""):
    if not ok:
        BAD.append(name)
        print(f"FAIL {name}  {got!r}"[:700], flush=True)
    elif "-v" in sys.argv:
        print("ok  ", name)


def until(fn, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if r := fn():
            return r
        time.sleep(0.02)
    return False


class Card:
    """假的顯示卡：free 隨時可以改；loaded＝模型開著時少掉多少。"""
    driver, loaded, engine = "fake", 0, None

    def __init__(self, free):
        self.free = free

    def names(self):
        return [CARD]

    def read(self, name=""):
        on = self.engine and self.engine._proc and self.engine.state in ("ready", "warming")
        free = self.free - (self.loaded if on else 0)
        return {"total": 11264, "free": free, "used": 11264 - free, "temp": 50, "watt": 60, "mhz": 1480}


def card_test(tmp):
    from graded_reader import gpu
    if not WINDOWS:
        subprocess.run(["gcc", "-shared", "-fPIC", "-o", tmp / "nvml.so", HERE / "fake_nvml.c"], check=True)
        g = gpu.Gpu(ctypes.CDLL(str(tmp / "nvml.so")))
        check("照名稱找到那張顯示卡", g.read(CARD) == {"total": 11264, "free": 10280, "used": 827, "temp": 50, "watt": 61, "mhz": 1480}, g.read(CARD))
        check("讀不到的欄位是 None", g.read("NVIDIA GeForce GT 710")["watt"] is None and g.driver == "581.57", g.read("NVIDIA GeForce GT 710"))
        check("別家的顯示卡不拿 NVIDIA 的數字", g.read("AMD Radeon RX 580") is None)
    check("沒有 NVIDIA 不會壞", gpu.Gpu(object()).read(CARD) is None)
    got = gpu.parse_who("1200|llama-server|VoiceInputTW\r\n1400|llama-server|VoiceInputTW\r\n206|firefox|explorer\r\n20|x|y\r\n171|dwm|\r\n160|a|b\r\n")
    if WINDOWS:
        # 真的 PowerShell，只換掉打包機沒有的顯示卡計數器；查行程的那一半是真的
        real, me = gpu.WHO, os.getpid()
        gpu.WHO = ("function Get-CimInstance { param($ClassName, $Filter, $ErrorAction) if ($ClassName -like '*GPU*') { [pscustomobject]@{ Name = 'pid_%d_luid_0x0_0x1_phys_0'; DedicatedUsage = 300MB } }"
                   " else { CimCmdlets\\Get-CimInstance $ClassName -Filter $Filter } }\n" % me) + real
        found = gpu.who()
        check("Windows：查得到誰占用", len(found) == 1 and found[0][1] == 300 and " 開的 python" in found[0][0], found)
        gpu.WHO = real
        check("Windows：打包機沒有顯示卡也不會壞", isinstance(gpu.who(), list))
    check("占用最多的：同名加起來、寫出是誰開的", got == [("VoiceInputTW 開的 llama-server", 2600), ("firefox", 206), ("dwm", 171)], got)


KILLED = """
import sys, os, pathlib
sys.path.insert(0, sys.argv[1])
from graded_reader.journal import Journal
j = Journal(pathlib.Path(sys.argv[2]), "head")
with j.step("檢查顯示卡記憶體"): pass
with j.step("載入模型"): pass
s = j.step("模型暖機")
print("ok", flush=True)
sys.stdin.read()
"""


def journal_test(tmp):
    from graded_reader import journal as jn
    folder = tmp / "記錄"
    p = subprocess.Popen([sys.executable, "-c", KILLED, str(ROOT), str(folder)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    p.stdout.readline()
    p.kill()
    p.wait()
    file = next((folder / "logs").glob("run-*.log"))
    with open(file, "ab") as f:
        f.write(b"\0" * 300)
    j = jn.Journal(folder)
    check("突然被關掉：知道停在哪一步", j.last == {"step": "模型暖機", "model": True, "rebooted": False}, j.last)
    synced, real = [], os.fsync
    os.fsync = lambda fd: (synced.append(jn.read(j.files()[-1]).splitlines()[-1]), real(fd))
    try:
        s = j.step("改寫 B1")
        check("開始做之前就寫進硬碟", synced and synced[-1].endswith("開始 改寫 B1"), synced)
        s.end()
        check("做完也寫進硬碟", "完成 改寫 B1" in synced[-1], synced)
        d = {"free": 5000, "used": 1, "temp": 50, "watt": None, "mhz": 1}
        n = len(synced)
        for _ in range(5):
            j.sample(d)
        check("閒著時顯示卡少記一點", len(synced) == n + 1, len(synced) - n)
        j.sample({**d, "free": 4000})
        check("記憶體突然變了馬上記", len(synced) == n + 2 and "剩 4000 MB" in synced[-1], synced[-1])
        with j.step("x"):
            for _ in range(3):
                j.sample(d)
        check("做事時每次都記", len(synced) == n + 7, len(synced) - n)
    finally:
        os.fsync = real
    j.leaving()  # 關機時只來得及寫這行
    k = jn.Journal(folder)
    check("關機來不及收完，不算當機", k.last is None, k.last)
    k.close()
    j._file.close()  # 開著的檔案 Windows 刪不掉
    boot = jn.boot_time()
    check("認得出電腦重開過", jn.look_back(f"\n開機時間 {int(boot) - 5000}\n", boot)["rebooted"] is True)
    for _ in range(12):
        jn.Journal(folder).close()
    check("只留最近 10 次", len(k.files()) == 10, len(k.files()))
    m = jn.Journal(folder, "這是開頭")
    for i in range(3000):
        m.llama(f"很長的一行 {i} " + "x" * 40)
    t = m.text(1)
    check("複製的太長就略過中間", len(t) < 70_000 and "這是開頭" in t and "很長的一行 2999" in t, len(t))
    m._file.close()
    m.note("磁碟壞了")
    check("記錄寫不進去不會讓程式停", True)


def engine_test(tmp):
    from graded_reader import engine as eng, server as srv
    eng.RESTART_WAIT_S, eng.LOOK_S, eng.FREE_WAIT_S = 0.05, 0.05, 0.2
    ctl = tmp / "ctl.json"
    os.environ["FAKE_CTL"] = str(ctl)

    def control(**kw):
        (tmp / "ctl.tmp").write_text(json.dumps(kw))
        fx.swap(tmp / "ctl.tmp", ctl)
    control()

    def starts():
        p = pathlib.Path(str(ctl) + ".log")
        return sum('"start"' in x for x in p.read_text(encoding="utf-8").splitlines()) if p.exists() else 0
    app = srv.App(tmp / "data")
    e = app.engine
    e.gpu = card = Card(10280)
    card.engine = e
    e.who = lambda: [("VoiceInputTW 開的 llama-server", 2560)]
    model = tmp / "m.gguf"
    with open(model, "wb") as f:
        f.truncate(6653 << 20)  # 跟真的模型一樣大，不佔磁碟
    app.settings.update({"prep": False, "model_path": str(model), "llama_path": LLAMA, "dwell_ms": 0, "near_levels": 1})

    # ---- 載入前 ----
    card.free = 7493  # 使用者當機那時剩的
    e.start()
    check("記憶體不夠：不載入", until(lambda: e.state == "error") and starts() == 0, (e.snapshot(), starts()))
    check("說要多少、剩多少、誰占用", "要 8.4 GB，現在剩 7.3 GB" in e.message and "VoiceInputTW 開的 llama-server（2.5 GB）" in e.message, e.message)
    time.sleep(0.3)
    check("不夠時不會自己重試", e.state == "error" and starts() == 0)
    card.free, card.loaded = 10280, 8100  # 使用者關掉語音輸入法之後
    e.start()
    check("夠了就載入", until(lambda: e.state == "ready"), e.snapshot())
    check("記住實際占多少", app.settings.get("vram") == {eng.model_id(str(model)): 8100}, app.settings.get("vram"))
    mid = eng.model_id(str(model))
    check("一頁幾秒：第一次載入先照暖機的速度估（340 ÷ 33）", app.settings.get("pace") == {mid: 10.3}, app.settings.get("pace"))
    e.paced(mid, 39, 1000)
    check("一頁幾秒：字太少的一批不算", e.pace(str(model)) == 10.3, e.pace(str(model)))
    e.paced(mid, 100, 8)
    check("一頁幾秒：真的做過就慢慢修正（10.3 → 往 20 走三成）", e.pace(str(model)) == 13.2, e.pace(str(model)))
    e.paced(mid, 100, 5.4)
    check("一頁幾秒：差不多就不寫", e.pace(str(model)) == 13.2, e.pace(str(model)))
    e.pause()
    card.free = 8100 + eng.KEEP_MB - 1
    e.start()
    check("下次用實際的數字算，差 1 MB 也不載入", until(lambda: e.state == "error") and starts() == 1, (e.snapshot(), starts()))
    card.free += 1
    e.start()
    check("剛好夠就載入", until(lambda: e.state == "ready"), e.snapshot())
    check("一頁幾秒：再載入一次不蓋掉", e.pace(str(model)) == 13.2, e.pace(str(model)))

    # ---- 跑的時候 ----
    proc, look = e._proc, card.read
    reads = []

    def once(name=""):
        reads.append(1)
        return {**look(), "free": 10 if len(reads) == 1 else 700}
    card.read = once
    until(lambda: len(reads) > 6)
    check("只低一下子不關", e.state == "ready", e.snapshot())
    card.read = look
    card.free = 8100 + 100
    check("快用完就先關掉模型", until(lambda: e.state == "error" and proc.poll() is not None) and "快用完了" in e.message, e.snapshot())
    n = starts()
    time.sleep(0.3)
    check("關掉後不會自己重開", starts() == n and e.state == "error")
    card.free = 10280

    text = "Secretword walked quietly along the river and then he sat down for a very long time."

    def go():
        app.rewriter.set_plan({"level": "B1", "paras": [{"text": text}], "pages": [[0]]})
    e.start()
    until(lambda: e.state == "ready")
    n = starts()
    control(say_later="ggml_vulkan: device lost on Vulkan0")
    go()
    check("顯示卡斷線：關掉、不重開、說原因", until(lambda: e.state == "error") and "斷線" in e.message and starts() == n, (e.snapshot(), starts() - n))
    time.sleep(0.4)
    check("斷線後一直停著", e.state == "error" and starts() == n and e._proc is None)
    control(crash_warm=True)
    e.start()
    check("暖機時當掉就停住，不連撞", until(lambda: e.state == "error") and starts() == n + 1 and "暖機" in e.message, (e.snapshot(), starts() - n))
    control(crash=True)
    app.start_engine()
    check("用到一半不明原因當掉，最多重開兩次", until(lambda: e.state == "error", 15) and "一直當掉" in e.message and starts() <= n + 4, (e.snapshot(), starts() - n))
    control(delay=0.05)
    app.start_engine()
    check("之後能正常改寫", until(lambda: (app.rewriter.progress() or {}).get("done") == 1), app.rewriter.progress())

    # ---- 記錄 ----
    until(lambda: re.search("完成 改寫", app.journal.text()))
    t = app.journal.text()
    order = [m[1] for m in re.finditer(r"#\d+ 開始 (檢查顯示卡記憶體|載入模型|模型暖機|改寫 B1)", t)][-4:]
    check("每一步照順序記", order == ["檢查顯示卡記憶體", "載入模型", "模型暖機", "改寫 B1"], order)
    check("記到第幾段、幾句、速度", re.search(r"完成 改寫 B1　書 \S+ 第 1 段起　1 句 16 字　閱讀中（.* 秒）33 token/秒", t), t[-1500:])
    check("失敗的也記", "失敗 模型暖機" in t and "失敗 改寫 B1" in t)
    check("顯示卡與 llama-server 的輸出都在", "顯示卡 | 已用" in t and "llama | ggml_vulkan: device lost" in t)
    check("沒有書的內文", "Secretword" not in t and "river" not in t)
    app.close()
    check("正常結束有記", app.journal.text().rstrip().endswith("== 正常結束") and "== 要結束了" in app.journal.text(), app.journal.text()[-100:])

    # ---- 別家的顯示卡：看 llama.cpp 說剩多少 ----
    app = srv.App(tmp / "data")
    app.engine.gpu = type("None_", (Card,), {"read": lambda self, name="": None})(0)
    app.engine.who = list
    n = starts()
    control(free=5000)
    app.engine.start()
    check("沒有 NVML 就用 llama.cpp 的數字", until(lambda: app.engine.state == "error") and "剩 4.9 GB" in app.engine.message and starts() == n, app.engine.snapshot())
    control(free=9999)
    app.engine.start()
    check("沒有 NVML 也載得進來", until(lambda: app.engine.state == "ready"), app.engine.snapshot())
    app.close()


def program_test(tmp):
    """真的開程式、把它砍掉、再開。"""
    import http.client
    ctl = tmp / "p.json"
    ctl.write_text("{}")
    model = tmp / "small.gguf"
    model.write_bytes(b"GGUF")
    data = tmp / "program"
    env = {**os.environ, "FAKE_CTL": str(ctl), "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}

    def x(method, path, body=None):
        port = json.loads((data / "running.json").read_text())["port"]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
        return json.loads(c.getresponse().read())

    def engine():
        import socket
        port = json.loads((data / "running.json").read_text())["port"]
        s = socket.create_connection(("127.0.0.1", port), 5)
        s.sendall(f"GET /api/events?client=t HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        s.settimeout(3)
        got = b""
        while b"\n\n" not in got.split(b"\r\n\r\n", 1)[-1]:
            got += s.recv(65536)
        s.close()
        for line in got.decode("utf-8", "replace").splitlines():
            if line.startswith("data:") and '"engine"' in line:
                return json.loads(line[5:])["engine"]
        return {}

    def start():
        p = subprocess.Popen([sys.executable, "-m", "graded_reader", "--quiet", "--data", str(data)], env=env, cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        until(lambda: (data / "running.json").exists() and x("GET", "/api/status"), 15)
        return p
    p = start()
    x("PUT", "/api/settings", {"native": "zh-Hant", "model_path": str(model), "llama_path": LLAMA, "prep": True})
    x("POST", "/api/engine/start", {})
    check("程式：載入到好", until(lambda: engine().get("state") == "ready"), engine())
    p.kill()
    p.wait()
    (data / "running.json").unlink()
    p = start()
    time.sleep(0.5)
    e = engine()
    check("上次不正常結束：先不載入，說停在哪", e["state"] == "error" and "上次沒有正常結束" in e["message"] and "當時模型閒著" in e["message"], e)
    check("背景處理先關掉", x("GET", "/api/settings")["values"]["prep"] is False)
    x("POST", "/api/engine/start", {})
    check("使用者按啟動就照常載入", until(lambda: engine().get("state") == "ready"), engine())
    if WINDOWS:  # Windows 送不了 Ctrl+C 給別的行程，正常結束由 test_windows.py 測
        p.kill()
        return p.wait()
    p.send_signal(signal.SIGINT)
    p.wait(15)
    p = start()
    check("正常結束後再開：自動載入", until(lambda: engine().get("state") == "ready"), engine())
    p.send_signal(signal.SIGINT)
    p.wait(15)


def page_test(tmp):
    from playwright.sync_api import sync_playwright
    from graded_reader import server as srv
    shots = pathlib.Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None
    app = srv.App(tmp / "page")
    app.settings.update({"setup_done": True, "tips_seen": True})
    server = srv.make_server(app)
    srv.serve_in_background(server)
    long = "顯示卡記憶體不夠，模型沒有載入：要 8.4 GB，現在剩 7.3 GB。占用最多的是 VoiceInputTW 開的 llama-server（2.5 GB）、firefox（0.2 GB）、CrossPaste（0.2 GB）。關掉其他用顯示卡的程式，再啟動模型。"
    app.engine.hold(long)
    url = f"http://127.0.0.1:{server.server_port}/"
    with sync_playwright() as pw:
        for name in ("firefox",) if WINDOWS else ("chromium", "firefox", "webkit"):
            br = getattr(pw, name).launch()
            for dark in (False, True):
                ctx = br.new_context(viewport={"width": 1100, "height": 1000}, color_scheme="dark" if dark else "light")
                if name == "chromium":
                    ctx.grant_permissions(["clipboard-read", "clipboard-write"])
                pg = ctx.new_page()
                pg.set_default_navigation_timeout(30000)  # Windows 上瀏覽器第一次開網頁可能要十幾秒
                pg.set_default_timeout(15000)  # 好幾支一起跑時，6 秒內可能連一格畫面都還沒畫出來
                pg.goto(url)
                pg.get_by_role("button", name="設定", exact=True).click()
                pg.locator(".gr-sides-item[data-at=model]").click()
                pg.wait_for_selector(".s-engine")
                state = pg.locator(".s-engine").first
                check(f"{name} 整段原因都看得到", long in state.inner_text() and state.evaluate("e=>{const r=e.firstChild.getBoundingClientRect(),b=e.lastChild.getBoundingClientRect();return r.right<=b.left&&e.scrollWidth<=e.clientWidth}"), state.inner_text())
                pg.evaluate("()=>{window.__copied='';navigator.clipboard.writeText=(o=>t=>{window.__copied=t;return Promise.resolve()})()}")
                pg.get_by_role("button", name="複製紀錄").click()
                pg.wait_for_function("window.__copied.includes('開機時間')")
                check(f"{name} 複製後有說", pg.get_by_text("已複製，可以貼上了。").is_visible())
                gap = pg.evaluate("()=>{const r=[...document.querySelectorAll('.s-engine')].map(e=>e.lastChild.getBoundingClientRect());return [r[0].right-r[1].right,r[0].width-r[1].width]}")
                check(f"{name} 兩顆按鈕同寬、右緣對齊", gap == [0, 0], gap)
                if shots and name != "webkit":
                    shots.mkdir(parents=True, exist_ok=True)
                    pg.locator("dialog").screenshot(path=str(shots / f"{name}_{'dark' if dark else 'light'}.png"))
                ctx.close()
            br.close()
    server.shutdown()
    app.close()


MUTANTS = [
    ("engine.py", "LOW_TIMES = 2", "LOW_TIMES = 2  # 沒改", None),  # 對照：什麼都沒壞，要全部通過
    ("engine.py", "if free is None or free >= need or run != self._run:", "if True:", "記憶體不夠：不載入"),
    ("engine.py", " and not self.pace(model):", ":", "一頁幾秒：再載入一次不蓋掉"),
    ("engine.py", "if words < PACE_WORDS or not model:", "if not model:", "一頁幾秒：字太少的一批不算"),
    ("engine.py", "if not old or abs(new - old) > old * 0.05:", "if True:", "一頁幾秒：差不多就不寫"),
    ("engine.py", "need, end = self._need(model) + KEEP_MB,", "need, end = self._need(model),", "下次用實際的數字算，差 1 MB 也不載入"),
    ("engine.py", "low = low + 1 if", "low = 0 if", "快用完就先關掉模型"),
    ("engine.py", 'low + 1 if d["free"] < LOW_MB else 0', '2 if d["free"] < LOW_MB else 0', "只低一下子不關"),
    ("engine.py", "        if LOST.search(text):", "        if False:", "顯示卡斷線：關掉、不重開、說原因"),
    ("engine.py", "threading.Timer(1, proc.kill).start()", "pass", "顯示卡斷線：關掉、不重開、說原因"),
    ("engine.py", 'if stage != "ready":', "if False:", "暖機時當掉就停住，不連撞"),
    ("engine.py", "        self._learn(model, free)", "        pass", "記住實際占多少"),
    ("gpu.py", "next((h for n, h in self._cards if n and n in name), self._cards[0][1])", "self._cards[0][1]", "照名稱找到那張顯示卡"),
    ("journal.py", "                os.fsync(f.fileno())", "                pass", "開始做之前就寫進硬碟"),
    ("journal.py", "for p in old[:-(KEEP - 1)]:", "for p in []:", "只留最近 10 次"),
    ("server.py", 'if not last or not last["model"] or self.engine.outside:', "if True:", "上次不正常結束：先不載入，說停在哪"),
    ("server.py", "        self.journal.leaving()\n", "", "正常結束有記"),
    ("server.py", "            self.set_prep(False)", "            pass", "背景處理先關掉"),
]


def mutants():
    from concurrent.futures import ThreadPoolExecutor

    def one(m):
        file, old, new, want = m
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            for d in ("graded_reader", "packs", "ui", "model-test"):
                shutil.copytree(ROOT / d, root / d, ignore=shutil.ignore_patterns("__pycache__"))
            (root / "build").mkdir()
            os.symlink(ROOT / "build/out", root / "build/out")
            p = root / "graded_reader" / file
            s = p.read_text(encoding="utf-8")
            assert s.count(old) == 1, (file, old, s.count(old))
            p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, __file__, "--no-page"], env={**os.environ, "GR_ROOT": t}, capture_output=True, text=True, timeout=300)
            fails = [x[5:].split("  ")[0] for x in r.stdout.splitlines() if x.startswith("FAIL ")]
            return (not fails and not r.returncode) if want is None else want in fails, want or "對照", fails, r.stderr[-300:]
    with ThreadPoolExecutor(2) as ex:
        out = list(ex.map(caught.marking(one), caught.left(MUTANTS)))
    for ok, want, fails, err in out:
        if not ok:
            print("沒抓到", want, fails[:4], err)
    print(f"反證 {sum(o[0] for o in out)}/{len(out)}")
    return all(o[0] for o in out)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        t = pathlib.Path(t)
        try:
            card_test(t)
            journal_test(t)
            engine_test(t)
            program_test(t)
            if "--no-page" not in sys.argv:
                page_test(t)
        except BaseException:
            print(f"測試中斷；已找到 {BAD}", flush=True)
            raise
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    if BAD:
        sys.exit(1)
    if "--mutants" in sys.argv:
        sys.exit(not mutants())
