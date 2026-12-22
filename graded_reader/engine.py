"""管理 llama-server：啟動、暖機、當掉重開、暫停（釋放顯示卡）、跟著小程式一起結束。"""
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

from .llm import Call, ModelError
from .prompts import WARM_UP

ARGS = ["-ngl", "99", "-c", "8192", "-np", "1", "--reasoning", "off"]
LOAD_LIMIT_S = 900
WARM_LIMIT_S = 600
CRASHES_MAX = 2           # CRASH_WINDOW_S 之內當掉超過這麼多次就不再自動重開
CRASH_WINDOW_S = 600
RESTART_WAIT_S = 2

MESSAGES = {
    "none": "還沒選模型。",
    "loading": "模型載入中",
    "warming": "模型暖機中",
    "ready": "模型準備好了",
    "paused": "模型已暫停",
    "stopped": "模型沒有啟動",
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
    def __init__(self, settings, folder, on_change=lambda: None):
        self.settings, self.logs, self.on_change = settings, folder / "logs", on_change
        self._lock = threading.RLock()
        self._run = 0           # 每次啟動／停止加一；舊的執行緒看到號碼變了就自己結束
        self._proc = None
        self.state, self.message = "stopped", MESSAGES["stopped"]
        self.port = self.key = None
        self.model = self.version = ""
        self.since = time.monotonic()
        self._crashes = []
        self._device = None
        self._job = _Job() if os.name == "nt" else None

    # ---- 給外面看的 ----
    def snapshot(self):
        with self._lock:
            out = {"state": self.state, "message": self.message, "model": self.model}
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
                return self._set("none", MESSAGES["none"])
            exe = server_exe(exe)
            for label, p in (("模型檔", model), ("llama-server", exe)):
                if not os.path.isfile(p):
                    return self._set("error", f"找不到{label}：{p}")
            self.model = model_id(model)
            self._set("loading", MESSAGES["loading"])
        threading.Thread(target=self._watch, args=(run, str(exe), model), daemon=True).start()
        return None

    def say_none(self, message=MESSAGES["none"]):
        """還沒有模型的時候，把正在下載的進度講給頁面聽。"""
        with self._lock:
            if self.state == "none" and self.message != message:
                self._set("none", message)

    def pause(self):
        with self._lock:
            self._end()
            self._set("paused", MESSAGES["paused"])

    def stop(self):
        with self._lock:
            self._end()
            self._set("stopped", MESSAGES["stopped"])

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
        self.state, self.message = state, message
        self.on_change()

    # ---- 背景 ----
    def _watch(self, run, exe, model):
        while True:
            try:
                self._session(run, exe, model)
                why = "llama-server 自己結束了"
            except (OSError, ModelError, RuntimeError) as e:
                why = str(e)
            with self._lock:
                if run != self._run:
                    return
                p, self._proc = self._proc, None
                if p and p.poll() is None:
                    p.kill()
                now = time.monotonic()
                self._crashes = [t for t in self._crashes if now - t < CRASH_WINDOW_S] + [now]
                hint = self._explain()
                if len(self._crashes) > CRASHES_MAX or hint:
                    return self._set("error", hint or f"模型一直當掉：{why}")
                self.since = time.monotonic()
                self._set("loading", "模型當掉了，重新載入中")
            time.sleep(RESTART_WAIT_S)

    def _session(self, run, exe, model):
        if self._device is None:
            self._device = _pick_device(exe)
        if not self.version:
            self.version = _version(exe)
        port, key = _free_port(), secrets.token_hex(16)
        args = [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port), *ARGS]
        if self._device:
            args += ["-dev", self._device]
        self.logs.mkdir(parents=True, exist_ok=True)
        log = self.logs / "llama-server.log"
        if log.exists():
            os.replace(log, self.logs / "llama-server.old.log")
        with self._lock:
            if run != self._run:
                return
            with open(log, "wb") as f:
                # 金鑰走環境變數，不放在命令列（別的程式看得到命令列）
                proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, env={**os.environ, "LLAMA_API_KEY": key}, **_hidden())
            if self._job:
                self._job.add(proc)
            self._proc = proc
        begin = time.monotonic()
        while not _healthy(port):
            if proc.poll() is not None:
                raise RuntimeError(f"llama-server 結束了（代碼 {proc.returncode}）")
            if time.monotonic() - begin > LOAD_LIMIT_S:
                raise RuntimeError("模型載入太久")
            time.sleep(0.25)
        with self._lock:
            if run != self._run:
                return
            self._set("warming", MESSAGES["warming"])
        Call(port, key, WARM_UP, 40, quiet_s=WARM_LIMIT_S).text()
        with self._lock:
            if run != self._run:
                return
            self.port, self.key = port, key
            self.settings.update({"load_s": min(3600, max(1, round(time.monotonic() - self.since)))})
            self._set("ready", MESSAGES["ready"])
        proc.wait()

    def _explain(self):
        """從紀錄認出重開也沒用的原因。"""
        try:
            text = (self.logs / "llama-server.log").read_bytes()[-20000:].decode("utf-8", "replace")
        except OSError:
            return ""
        if re.search(r"OutOfDeviceMemory|out of (device )?memory|failed to allocate|unable to allocate", text, re.I):
            return "顯示卡記憶體不夠。關掉其他用顯示卡的程式再試一次。"
        if re.search(r"invalid magic|failed to load model|error loading model|unknown model architecture", text, re.I):
            return "模型檔讀不起來，可能沒下載完整，或這個 llama.cpp 太舊。"
        return ""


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


def _pick_device(exe):
    """只用一張顯示卡，NVIDIA 優先：有內顯時 llama-server 預設會把模型分到兩張，慢很多。"""
    found = re.findall(r"^\s+(Vulkan\d+|CUDA\d+): (.*)$", _tool(exe, "--list-devices"), re.M)
    best = [d for d, name in found if re.search("NVIDIA|GeForce", name)] or [d for d, _ in found]
    return best[0] if best else ""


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
