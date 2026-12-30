"""管理 llama-server：啟動、暖機、當掉重開、暫停（釋放顯示卡）、跟著小程式一起結束。
顯示卡記憶體不夠時 Windows 不會說不夠，會把塞不下的搬到電腦記憶體，慢到驅動被重置，嚴重時整台當掉。
所以：載入前先看夠不夠，不夠就不載入；跑的時候一直看，快用完就先關掉模型；顯示卡斷線就停住，不自己重開。"""
import collections
import hashlib
import http.client
import os
import pathlib
import re
import secrets
import socket
import subprocess
import sys
import threading
import time

from . import gpu
from .journal import LOADED
from .llm import Call, ModelError
from .prompts import WARM_UP
from .text import mark, tr

ARGS = ["-ngl", "99", "-c", "8192", "-np", "1", "--reasoning", "off",
        "--cache-ram", "0"]  # 不設的話會用掉最多 8 GB 的電腦記憶體記舊的提示詞；我們每次都重讀，用不到
LOAD_LIMIT_S = 900
WARM_LIMIT_S = 600
CRASHES_MAX = 2           # CRASH_WINDOW_S 之內當掉超過這麼多次就不再自動重開
CRASH_WINDOW_S = 600
RESTART_WAIT_S = 2

# 顯示卡記憶體，單位 MB
FIRST_EXTRA_MB = 1200     # 第一次載入時，估模型檔以外還要多少（對話空間、運算空間）；載入過就用實際量到的
PAGE_WORDS = 250          # 一頁大約幾個英文字（平裝小說）；選模型時講「一頁大約等幾秒」用
PAGE_TOKENS = 340         # 改寫這樣一頁大約要寫幾個 token
PACE_WORDS = 40           # 比這個少的一批不拿來算快慢，零頭會差很多
EASY_MB = 2048            # 剩這麼多以上才算寬裕；比這個少還是可以用，先跟使用者說很吃緊、讓他決定
KEEP_MB = 700             # 留給桌面與瀏覽器，載入後至少要剩這麼多
LOW_MB = 200              # 跑的時候剩不到這麼多，連續 LOW_TIMES 次就先關掉模型
LOW_TIMES = 2
LOOK_S = 2
FREE_WAIT_S = 4           # 剛關掉的程式要一下子才會真的放開
TAIL = 200

LOST = re.compile(r"device ?lost|ErrorDeviceLost", re.I)


class NoRoom(RuntimeError):
    pass

MESSAGES = {
    "none": mark("還沒選模型。"),
    "loading": mark("模型載入中"),
    "warming": mark("模型暖機中"),
    "ready": mark("模型準備好了"),
    "paused": mark("模型已暫停"),
    "stopped": mark("模型沒有啟動"),
}


def server_exe(path):
    """使用者可能指到執行檔，也可能指到 llama.cpp 的資料夾。"""
    p = pathlib.Path(path)
    if p.is_dir():
        for name in ("llama-server.exe", "llama-server"):
            if (p / name).is_file():
                return p / name
    return p


def model_id(path):
    """檔名＋大小，馬上就算得出來；完整雜湊在背景算，另外記。"""
    return f"{os.path.basename(path)}:{os.path.getsize(path)}"


class Engine:
    def __init__(self, settings, journal, on_change=lambda: None, card=None, none=""):
        self.settings, self.journal, self.on_change = settings, journal, on_change
        self.none = none or tr(MESSAGES["none"])   # 還沒有模型時說什麼
        self.gpu, self.who = card or gpu.Gpu(), gpu.who
        self._tail, self._pump = collections.deque(maxlen=TAIL), None  # llama-server 最近印的字
        self._lock = threading.RLock()
        self._run = 0           # 每次啟動／停止加一；舊的執行緒看到號碼變了就自己結束
        self._proc = None
        self.state, self.message = "stopped", tr(MESSAGES["stopped"])
        self.port = self.key = None
        self.model = self.version = ""
        self.since = time.monotonic()
        self._crashes = []
        self._device = self._card = None  # llama.cpp 給的代號、名稱
        self._job = _Job() if os.name == "nt" else None

    outside = False  # 外部 API（remote.py）才是 True

    # ---- 給外面看的 ----
    def call(self, messages, max_tokens, note=None):
        return Call(self.port, self.key, messages, max_tokens, (note or {}).get("temperature", 0.3))

    def snapshot(self):
        with self._lock:
            out = {"state": self.state, "message": self.message, "model": self.model, "source": 0}
            if self.state in ("loading", "warming"):
                out["eta_s"] = max(1, round(self.settings.get("load_s") - (time.monotonic() - self.since)))
            return out

    @property
    def ready(self):
        return self.state == "ready"

    # ---- 控制 ----
    def start(self):
        with self._lock:
            self._end()
            self._crashes = []
            run = self._run
            self.since = time.monotonic()
            model, exe = self.settings.get("model_path"), self.settings.get("llama_path")
            if not model or not exe:
                return self._set("none", self.none)
            exe = server_exe(exe)
            for label, p in ((tr("模型檔"), model), (" llama-server", exe)):
                if not os.path.isfile(p):
                    return self._set("error", tr("找不到{0}：{1}", label, p))
            self.model = model_id(model)
            self._set("loading", tr(MESSAGES["loading"]))
        threading.Thread(target=self._watch, args=(run, str(exe), model), daemon=True).start()
        return None

    def say_none(self, message=""):
        """還沒有模型的時候，把正在下載的進度講給頁面聽。"""
        message = message or self.none
        with self._lock:
            if self.state == "none" and self.message != message:
                self._set("none", message)

    def pause(self):
        with self._lock:
            self._end()
            self._set("paused", tr(MESSAGES["paused"]))

    def stop(self):
        with self._lock:
            self._end()
            self._set("stopped", tr(MESSAGES["stopped"]))

    def hold(self, message, state="error"):
        """先不載入，等使用者自己按啟動。"""
        with self._lock:
            self._end()
            self._set(state, message)

    def hung(self):
        """改寫那邊發現模型當住了：關掉，_watch 會當成當機重開。"""
        with self._lock:
            if self._proc:
                self._proc.kill()

    def _end(self):
        self._run += 1
        p, self._proc = self._proc, None
        if p and p.poll() is None:
            p.kill()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                pass

    def _set(self, state, message):
        if state != self.state or state == "error":
            self.journal.note(f"模型狀態：{state}　{message}")
        self.state, self.message = state, message
        self.on_change()

    # ---- 背景 ----
    def _watch(self, run, exe, model):
        while True:
            try:
                self._session(run, exe, model)
                why = tr("llama-server 自己結束了")
            except NoRoom as e:
                with self._lock:
                    return None if run != self._run else self._set("error", str(e))
            except (OSError, ModelError, RuntimeError) as e:
                why = str(e)
            if self._pump and self._pump.is_alive():   # 關掉的那一刻可能還沒開始跑
                self._pump.join(2)  # 最後幾行才看得出原因
            with self._lock:
                if run != self._run:
                    return
                p, self._proc = self._proc, None
                if p and p.poll() is None:
                    p.kill()
                stage = self.state
                now = time.monotonic()
                self._crashes = [t for t in self._crashes if now - t < CRASH_WINDOW_S] + [now]
                hint = self._explain()
                if len(self._crashes) > CRASHES_MAX or hint:
                    return self._set("error", hint or tr("模型一直當掉：{0}", why))
                if stage != "ready":  # 還沒用到就當掉，再試也一樣，只會讓顯示卡一直重來
                    return self._set("error", tr("{0}，先停住：{1}", tr("模型暖機時當掉了") if stage == 'warming' else tr("模型載入時當掉了"), why))
                self.since = time.monotonic()
                self._set("loading", tr("模型當掉了，重新載入中"))
            time.sleep(RESTART_WAIT_S)

    def _session(self, run, exe, model):
        self._room(run, exe, model)
        free = (self.gpu.read(self._card) or {}).get("free")
        if not self.version:
            self.version = _version(exe)
        port, key = _free_port(), secrets.token_hex(16)
        args = [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port), *ARGS]
        if self._device:
            args += ["-dev", self._device]
        with self.journal.step(LOADED) as step:
            with self._lock:
                if run != self._run:
                    return step.end("中斷")
                # 金鑰走環境變數，不放在命令列（別的程式看得到命令列）
                proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={**os.environ, "LLAMA_API_KEY": key}, **_hidden())
                if self._job:
                    self._job.add(proc)
                self._proc = proc
                self._tail.clear()
                self._pump = threading.Thread(target=self._listen, args=(proc,), daemon=True)
                self._pump.start()
            threading.Thread(target=self._guard, args=(run, proc), daemon=True).start()
            begin = time.monotonic()
            while not _healthy(port):
                if run != self._run:
                    return step.end("中斷")
                if proc.poll() is not None:
                    raise RuntimeError(tr("llama-server 結束了（代碼 {0}）", proc.returncode))
                if time.monotonic() - begin > LOAD_LIMIT_S:
                    raise RuntimeError(tr("模型載入太久"))
                time.sleep(0.25)
        with self._lock:
            if run != self._run:
                return
            self._set("warming", tr(MESSAGES["warming"]))
        with self.journal.step("模型暖機"):
            warm = Call(port, key, WARM_UP, 40, quiet_s=WARM_LIMIT_S)
            warm.text()
        self._learn(model, free)
        self._first_pace(model, warm.timings)
        with self._lock:
            if run != self._run:
                return
            self.port, self.key = port, key
            self.settings.update({"load_s": min(3600, max(1, round(time.monotonic() - self.since)))})
            self._set("ready", tr(MESSAGES["ready"]))
        proc.wait()

    def _explain(self):
        """從 llama-server 印的字認出重開也沒用的原因。"""
        text = "\n".join(self._tail)
        if LOST.search(text):
            return tr("顯示卡斷線了，模型先停住，不會自己重開。先關掉其他用顯示卡的程式再啟動；又發生就到〔設定〕按〔複製紀錄〕。")
        if re.search(r"OutOfDeviceMemory|out of (device )?memory|failed to allocate|unable to allocate", text, re.I):
            return tr("顯示卡記憶體不夠。關掉其他用顯示卡的程式再試一次。")
        if re.search(r"invalid magic|failed to load model|error loading model|unknown model architecture", text, re.I):
            return tr("模型檔讀不起來，可能沒下載完整，或這個 llama.cpp 太舊。")
        return ""


    # ---- 顯示卡記憶體 ----
    def _need(self, model):
        """這個模型要占多少 MB。載入過就用量到的。"""
        return self.settings.get("vram").get(model_id(model)) or os.path.getsize(model) // gpu.MB + FIRST_EXTRA_MB

    def wants(self, model="", size=0):
        """選之前、下載之前給頁面看的：模型自己要多少 MB。"""
        return self._need(model) if model else size // gpu.MB + FIRST_EXTRA_MB

    def _free(self, exe):
        """剩多少 MB；查不到是 None。別家的顯示卡只有 llama.cpp 說得出來。"""
        d = self.gpu.read(self._card)
        return d["free"] if d else _devices(exe).get(self._device, ("", None))[1]

    def _room(self, run, exe, model):
        """不夠就不載入，並說還差多少、誰占用最多。"""
        with self.journal.step("檢查顯示卡記憶體") as step:
            if self._device is None:
                self._device, self._card = _pick_device(_devices(exe))
            need, end = self._need(model) + KEEP_MB, time.monotonic() + FREE_WAIT_S
            while (free := self._free(exe)) is not None and free < need and time.monotonic() < end and run == self._run:
                time.sleep(0.5)
            step.end(more=f"{self._card or '沒有顯示卡'}　要 {need} MB（留 {KEEP_MB} 給桌面）　剩 {'查不到' if free is None else f'{free} MB'}")
        if free is None or free >= need or run != self._run:
            return
        who = self.who()
        self.journal.note(f"占用最多：{who}")
        most = tr("占用最多的是 {0}。", tr("、").join(tr("{0}（{1}）", n, _gb(m)) for n, m in who)) if who else ""
        raise NoRoom(tr("顯示卡記憶體不夠，模型沒有載入：要 {0}，現在剩 {1}。{2}關掉其他用顯示卡的程式，再啟動模型。", _gb(need), _gb(free), most))

    def _learn(self, model, before):
        """記住實際占了多少，下次就不用估。別的程式同時開關會讓數字不對，差太多的不記。"""
        after = (self.gpu.read(self._card) or {}).get("free")
        size = os.path.getsize(model) // gpu.MB
        if before and after is not None and size <= before - after <= size + 2 * FIRST_EXTRA_MB:
            self.settings.update({"vram": {**self.settings.get("vram"), model_id(model): before - after}})

    # ---- 一頁大約等幾秒 ----
    def pace(self, model):
        """這個模型檔改寫一頁大約幾秒；沒跑過是 None。"""
        return self.settings.get("pace").get(model_id(model)) if model else None

    def _first_pace(self, model, timings):
        """第一次載入：先用暖機寫字的速度估，真的改寫過就用 paced() 量到的。"""
        speed = timings.get("predicted_per_second")
        if speed and timings.get("predicted_n", 0) >= 8 and not self.pace(model):
            self.settings.update({"pace": {**self.settings.get("pace"), model_id(model): round(PAGE_TOKENS / speed, 1)}})

    def paced(self, model, words, seconds):
        """做完一批英文：慢慢修正。變化很小就不寫，不用每一批都存檔。"""
        if words < PACE_WORDS or not model:
            return
        old, new = self.settings.get("pace").get(model), seconds / words * PAGE_WORDS
        new = round(old * 0.7 + new * 0.3 if old else new, 1)
        if not old or abs(new - old) > old * 0.05:
            self.settings.update({"pace": {**self.settings.get("pace"), model: new}})

    def _guard(self, run, proc):
        """模型開著的時候一直看顯示卡：寫進記錄，快用完就先關掉模型，不要等到整台當掉。"""
        low = 0
        while proc.poll() is None and run == self._run:
            d = self.gpu.read(self._card)
            if d is None:
                return
            self.journal.sample(d)
            low = low + 1 if d["free"] < LOW_MB else 0
            if low >= LOW_TIMES:
                with self._lock:
                    if run == self._run:
                        self.hold(tr("顯示卡記憶體快用完了（剩 {0} MB），先把模型關掉，免得電腦當掉。關掉其他用顯示卡的程式，再啟動模型。", d['free']))
                return
            time.sleep(LOOK_S)

    def _listen(self, proc):
        """收 llama-server 印的字。一定要一直收，不收它會卡住。"""
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip()
            if line:
                if proc is self._proc:
                    self._tail.append(line)
                self.journal.llama(line)
                if LOST.search(line):  # 它不一定會自己結束；留一秒把後面的說明收完
                    threading.Timer(1, proc.kill).start()
        proc.stdout.close()


def _gb(mb):
    return f"{mb / 1024:.1f} GB"


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def _hidden():
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def _tool(exe, arg):
    try:
        r = subprocess.run([exe, arg], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60, **_hidden())
        return r.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _version(exe):
    m = re.search(r"version:\s*(.+)", _tool(exe, "--version"))
    return m[1].strip() if m else "?"


def _devices(exe):
    """{代號: (名稱, 剩多少 MB)}"""
    found = re.findall(r"^\s+(Vulkan\d+|CUDA\d+): (.*?)(?: \(\d+ MiB, (\d+) MiB free\))?\s*$", _tool(exe, "--list-devices"), re.M)
    return {d: (name, int(free) if free else None) for d, name, free in found if "llvmpipe" not in name}   # llvmpipe：用處理器假裝的顯示卡，比直接用處理器還慢


def _pick_device(found):
    """只用一張顯示卡，NVIDIA 優先：有內顯時 llama-server 預設會把模型分到兩張，慢很多。"""
    best = [d for d, (name, _) in found.items() if re.search("NVIDIA|GeForce", name)] or list(found)
    return (best[0], found[best[0]][0]) if best else ("", "")


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _healthy(port):
    con = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        con.request("GET", "/health")
        return con.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        con.close()


class _Job:
    """Windows：把 llama-server 綁在小程式上，小程式不管怎麼結束（含當掉），系統都會把它一起關掉。"""
    def __init__(self):
        import ctypes
        from ctypes import wintypes as w

        class Basic(ctypes.Structure):
            _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", w.DWORD), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t),
                        ("e", w.DWORD), ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("i", ctypes.c_size_t), ("j", ctypes.c_size_t), ("k", ctypes.c_size_t), ("l", ctypes.c_size_t)]
        self._k = k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = w.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
        k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
        k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        self._job = k.CreateJobObjectW(None, None)
        info = Extended()
        info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        self.ok = bool(self._job and k.SetInformationJobObject(self._job, 9, ctypes.byref(info), ctypes.sizeof(info)))

    def add(self, proc):
        if not (self.ok and self._k.AssignProcessToJobObject(self._job, int(proc._handle))):
            print("沒辦法把 llama-server 綁在小程式上；小程式當掉時要自己關它。", file=sys.stderr)
