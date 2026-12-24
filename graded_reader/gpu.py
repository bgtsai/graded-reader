"""顯示卡現在剩多少記憶體、溫度、耗電，以及誰占用最多。
NVIDIA 用驅動附的 NVML（nvidia-smi 也是讀它），不用另外開程式；別家的顯示卡沒有，回 None。"""
import ctypes
import os
import subprocess

from .text import tr

MB = 1 << 20
SHOW_MB = 150           # 占用不到這麼多的不列
WHO_S = 25
HIDDEN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}

# 本機模型常常是 llama-server 這種名字，看不出是誰開的，所以連上一層程式一起列
WHO = r"""[Console]::OutputEncoding = [Text.Encoding]::UTF8
Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory | Where-Object { $_.DedicatedUsage -gt 1MB } | ForEach-Object {
  $id = [int](($_.Name -split '_')[1]); $p = Get-Process -Id $id -ErrorAction SilentlyContinue
  $up = (Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue).ParentProcessId
  $q = if ($up) { Get-Process -Id $up -ErrorAction SilentlyContinue }
  "$([math]::Round($_.DedicatedUsage / 1MB))|$($p.ProcessName)|$($q.ProcessName)" }"""


class _Memory(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


def _library():
    if os.name != "nt":
        return ctypes.CDLL("libnvidia-ml.so.1")
    # 只從系統資料夾拿，不找目前資料夾或 PATH
    return ctypes.WinDLL(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvml.dll"))


class Gpu:
    def __init__(self, library=None):
        self._n, self._cards, self.driver = None, [], ""
        try:
            n = library or _library()
            if n.nvmlInit_v2():
                return
            count, text = ctypes.c_uint(), ctypes.create_string_buffer(96)
            if n.nvmlDeviceGetCount_v2(ctypes.byref(count)):
                return
            if not n.nvmlSystemGetDriverVersion(text, 96):
                self.driver = text.value.decode("utf-8", "replace")
            for i in range(count.value):
                h = ctypes.c_void_p()
                if not n.nvmlDeviceGetHandleByIndex_v2(i, ctypes.byref(h)):
                    n.nvmlDeviceGetName(h, text, 96)
                    self._cards.append((text.value.decode("utf-8", "replace"), h))
            self._n = n
        except (OSError, AttributeError):
            pass  # 沒有 NVIDIA 顯示卡，或驅動太舊

    def names(self):
        return [name for name, _ in self._cards]

    def read(self, name=""):
        """name＝llama.cpp 說的顯示卡名稱。單位 MB。讀不到是 None。"""
        if not self._cards or name and not any(x in name for x in ("NVIDIA", "GeForce")):
            return None
        h = next((h for n, h in self._cards if n and n in name), self._cards[0][1])
        m, v, n = _Memory(), ctypes.c_uint(), self._n
        if n.nvmlDeviceGetMemoryInfo(h, ctypes.byref(m)):
            return None
        d = {"total": m.total // MB, "free": m.free // MB, "used": m.used // MB}
        for key, call, scale in (("temp", lambda: n.nvmlDeviceGetTemperature(h, 0, ctypes.byref(v)), 1), ("watt", lambda: n.nvmlDeviceGetPowerUsage(h, ctypes.byref(v)), 1000),
                                 ("mhz", lambda: n.nvmlDeviceGetClockInfo(h, 1, ctypes.byref(v)), 1)):
            d[key] = None if call() else round(v.value / scale)
        return d


def parse_who(text):
    total = {}
    for line in text.splitlines():
        size, _, names = line.strip().partition("|")
        name, _, parent = names.partition("|")
        if size.isdigit() and name:
            label = tr("{0} 開的 {1}", parent, name) if name.lower().startswith(("llama", "python")) and parent else name
            total[label] = total.get(label, 0) + int(size)
    return sorted(((n, s) for n, s in total.items() if s >= SHOW_MB), key=lambda x: -x[1])[:3]


def who():
    """占用最多的幾個：[(名稱, MB)]。只有 Windows 查得到，要幾秒。"""
    if os.name != "nt":
        return []
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    try:
        r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", WHO], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=WHO_S, **HIDDEN)
        return parse_who(r.stdout.decode("utf-8", "replace"))
    except (OSError, subprocess.TimeoutExpired):
        return []
