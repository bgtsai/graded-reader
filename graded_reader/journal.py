"""當機記錄：每一步開始前、做完後各寫一行，馬上寫進硬碟。
藍屏或程式突然不見時，最後一個「開始」沒有配到「完成」的就是當在那一步。
只記書號、段落編號、字數，不記書的內文。每次執行一個檔，留最近 KEEP 份。"""
import datetime
import os
import pathlib
import re
import threading
import time

KEEP = 10
IDLE_SAMPLE_S = 30      # 沒在做事時，顯示卡多久記一次
MOVED_MB = 200          # 顯示卡記憶體變了這麼多就馬上記
COPY_MAX = 60_000       # 複製給人看時，每次執行最多留最後這麼多字
SAME_BOOT_S = 60        # 開機時間算出來會有一點誤差

LOADED = "載入模型"
LEAVING, CLOSED = "== 要結束了", "== 正常結束"
BEGIN = re.compile(r"^(\S+ \S+) #(\d+) 開始 (.*)$")
END = re.compile(r"^\S+ \S+ #(\d+) (?:完成|中斷|失敗)")
BOOT = re.compile(r"^開機時間 (\d+)$", re.M)


def boot_time():
    if os.name == "nt":
        import ctypes
        tick = ctypes.WinDLL("kernel32").GetTickCount64
        tick.restype = ctypes.c_uint64
        return time.time() - tick() / 1000
    try:
        return time.time() - float(pathlib.Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError):
        return 0.0


def read(path):
    """藍屏時檔案尾巴可能是一串 0。"""
    return path.read_bytes().replace(b"\0", b"").decode("utf-8", "replace")


def look_back(text, boot):
    """上一次的記錄 → None＝正常結束，不然是 {step, model, rebooted}。"""
    if f"{LEAVING}\n" in text:
        return None
    left = {}
    for line in text.splitlines():
        if m := BEGIN.match(line):
            left[m[2]] = m[3]
        elif m := END.match(line):
            left.pop(m[1], None)
    was = BOOT.search(text)
    return {"step": list(left.values())[-1] if left else "", "model": f"開始 {LOADED}" in text,
            "rebooted": bool(was) and abs(boot - int(was[1])) > SAME_BOOT_S}


class Step:
    def __init__(self, journal, number, name):
        self.journal, self.number, self.name = journal, number, name
        self.begin, self.over = time.monotonic(), False

    def end(self, how="完成", more=""):
        if not self.over:
            self.over = True
            self.journal._end(self, how, more)

    def __enter__(self):
        return self

    def __exit__(self, kind, e, _):
        self.end("失敗" if kind else "完成", f"{kind.__name__}: {e}" if kind else "")


class Journal:
    def __init__(self, folder, head=""):
        self.folder = folder / "logs"
        self.folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._number, self._open, self._sampled, self._free = 0, set(), 0.0, None
        old, boot = self.files(), boot_time()
        self.last = None        # 上次不正常結束的話，停在哪裡
        if old:
            try:
                self.last = look_back(read(old[-1]), boot)
            except OSError:
                pass
        for p in old[:-(KEEP - 1)]:
            try:
                p.unlink()
            except OSError:
                pass
        name = f"run-{time.strftime('%Y%m%d-%H%M%S')}"
        number = max([int(p.stem.rsplit("-", 1)[1]) for p in old if p.stem.startswith(name)], default=0) + 1
        self._file = open(self.folder / f"{name}-{number:03d}.log", "a", encoding="utf-8", newline="\n")
        self._write(f"{head}\n開機時間 {int(boot)}\n", True)

    def files(self):
        return sorted(self.folder.glob("run-*-*-[0-9][0-9][0-9].log"))

    # ---- 寫 ----
    def _write(self, text, sure):
        """sure＝寫到硬碟才回來。沒有 sure 的會跟著下一次一起進去，最多差一次取樣的時間。
        記錄寫不進去（磁碟滿了）不能讓程式跟著停。"""
        f = self._file
        if not f:
            return
        try:
            f.write(text)
            f.flush()
            if sure:
                os.fsync(f.fileno())
        except (OSError, ValueError):
            pass

    def _line(self, text, sure=True):
        now = datetime.datetime.now()
        self._write(f"{now:%Y-%m-%d %H:%M:%S}.{now.microsecond // 1000:03d} {text}\n", sure)

    def note(self, text):
        with self._lock:
            self._line(text)

    def llama(self, line):
        with self._lock:
            self._line(f"  llama | {line}", False)

    def step(self, name):
        with self._lock:
            self._number += 1
            s = Step(self, self._number, name)
            self._open.add(s)
            self._line(f"#{s.number} 開始 {name}")
        return s

    def _end(self, s, how, more):
        with self._lock:
            self._open.discard(s)
            self._line(f"#{s.number} {how} {s.name}（{time.monotonic() - s.begin:.1f} 秒）{more}")

    def sample(self, d):
        """顯示卡現在的樣子。做事時每次都記，閒著時少記一點。"""
        with self._lock:
            now, moved = time.monotonic(), self._free is None or abs(d["free"] - self._free) >= MOVED_MB
            if self._open or moved or now - self._sampled >= IDLE_SAMPLE_S:
                self._sampled, self._free = now, d["free"]
                self._line("  顯示卡 | " + "　".join(f"{label} {d[k]}{unit}" for k, label, unit in
                           (("used", "已用", " MB"), ("free", "剩", " MB"), ("temp", "溫度", "°C"), ("watt", "耗電", " W"), ("mhz", "時脈", " MHz")) if d.get(k) is not None))

    def leaving(self):
        """要結束了。關機時不一定來得及做完，所以先寫這行，下次就不會當成當機。"""
        with self._lock:
            self._write(f"{LEAVING}\n", True)

    def close(self):
        with self._lock:
            self._write(f"{CLOSED}\n", True)
            f, self._file = self._file, None
            if f:
                f.close()

    # ---- 讀 ----
    def text(self, runs=3):
        """最近幾次的記錄，給人複製。"""
        out = []
        for p in self.files()[-runs:]:
            t = read(p)
            if len(t) > COPY_MAX:
                head = "\n".join(t[:2000].splitlines()[:4])
                t = f"{head}\n（中間略）\n{t[-COPY_MAX:].split(chr(10), 1)[1]}"
            out.append(f"===== {p.name}\n{t}")
        return "\n".join(out)
