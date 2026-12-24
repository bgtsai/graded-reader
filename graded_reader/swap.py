"""換成新版：等程式結束、換檔、打開新的；新的開不起來就換回舊的。
由新版自己的 exe（另外解開的一份）在外面跑：graded-reader.exe --replace <工作.json>，因為執行中的檔案換不掉。
只用標準函式庫，不 import 程式的其他部分：新版別的地方壞了，這裡也要能換回去。準備工作在 update.py。"""
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import time

QUIT_S = 120           # 等舊的結束
MOVE_S = 30            # 檔案還被占用（防毒軟體在看）時重試多久
START_S = 600          # 新的多久沒有開好就當作開不起來；升級很大的資料庫要一點時間
TICK_S = 0.2
TAILS = ("", "-wal", "-shm")


class Failed(Exception):
    """args＝(哪一步, 細節)。字由 update.py 說，這裡不知道使用者的語言。"""


def run(path):
    path = pathlib.Path(path)
    job, here = json.loads(path.read_text(encoding="utf-8")), path.parent
    log = open(here / "log.txt", "a", encoding="utf-8", buffering=1)

    def say(text):
        log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
    (here / "alive").touch()  # 舊的看到這個才結束：新版至少開得起來
    say(f"{job['from']} → {job['version']}")
    try:
        if not _gone(job["pid"]):
            _write(here, job, "quit", "")
            return 1
        try:
            _swap(job, here, say)
            say("好了")
            return 0
        except Exception as e:  # noqa: BLE001 — 不管哪裡出錯，都要把程式再打開
            say(f"沒有成功：{e!r}")
            _write(here, job, *(e.args if isinstance(e, Failed) else ("move", str(e))))
            _open(job)
            return 1
    finally:
        (here / "done").touch()
        log.close()


def _swap(job, here, say):
    program, fresh, old, broken = pathlib.Path(job["program"]), pathlib.Path(job["fresh"]), here / "old", here / "broken"
    try:
        kept = _keep(job["databases"], here / "keep")
    except (OSError, sqlite3.Error) as e:
        raise Failed("keep", str(e)) from e
    names, before = job["names"], [n for n in job["names"] if (program / n).exists()]
    out, put = [], []
    try:
        old.mkdir(exist_ok=True)
        for n in before:
            _move(program / n, old / n)
            out.append(n)
        for n in names:
            _move(fresh / n, program / n)
            put.append(n)
    except OSError as e:
        _back(program, old, broken, out, put)
        raise Failed("move", str(e)) from e
    say("換好檔案，打開新的")
    try:
        _wait(_open(job), here, job["version"])
    except (Failed, OSError) as e:
        _back(program, old, broken, out, put)
        _restore(kept, say)
        raise e if isinstance(e, Failed) else Failed("start", str(e)) from e


def _back(program, old, broken, out, put):
    broken.mkdir(exist_ok=True)
    for n in put:
        _move(program / n, broken / n)
    for n in out:
        _move(old / n, program / n)


def _move(a, b):
    end = time.monotonic() + MOVE_S
    while True:
        try:
            return os.rename(a, b)
        except OSError:
            if not a.exists() or time.monotonic() > end:
                raise
            time.sleep(TICK_S)


def _open(job):
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}  # 不然新的會以為自己是這一個的子行程
    more = {}
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)  # PyInstaller 設的，子行程會跟著用這一份的 DLL
        more["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen(job["start"], cwd=job["program"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **more)


def _wait(proc, here, version):
    """新的開好時會寫 started（update.py 的 started()）；開不起來會把原因寫進 why。"""
    end, mark = time.monotonic() + START_S, here / "started"
    while time.monotonic() < end:
        if mark.exists() and mark.read_text(encoding="utf-8") == version:
            return
        if proc.poll() is not None:
            why = here / "why"
            raise Failed("start", why.read_text(encoding="utf-8") if why.exists() else f"exit {proc.returncode}")
        time.sleep(TICK_S)
    proc.kill()
    proc.wait(30)
    raise Failed("slow", "")


# ---- 資料庫：新版可能會升級它，舊版就打不開了 ----
def _keep(databases, folder):
    folder.mkdir(exist_ok=True)
    out = []
    for k, path in enumerate(databases):
        path, copy = pathlib.Path(path), folder / f"{k}.db"
        if not path.exists():
            continue
        for t in TAILS:  # 程式已經結束，直接抄檔案就好；沒有收好的 -wal 也要一起
            if _tail(path, t).exists():
                shutil.copy2(_tail(path, t), _tail(copy, t))
        out.append((path, copy, _version(copy)))
    return out


def _restore(kept, say):
    for path, copy, version in kept:
        if _version(path) == version:
            continue
        say(f"資料庫換回升級前的：{path.name}")
        aside = path.parent / "backups"  # 升級過的那一份也留著，不直接蓋掉
        aside.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for t in TAILS:
            if _tail(path, t).exists():
                _move(_tail(path, t), _tail(aside / f"{path.stem}_undone_{stamp}.db", t))
        for t in TAILS[:2]:
            if _tail(copy, t).exists():
                shutil.copy2(_tail(copy, t), _tail(path, t))


def _tail(path, t):
    return path.with_name(path.name + t)


def _version(path):
    con = sqlite3.connect(path)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def _write(here, job, step, detail):
    (here / "failed.json").write_text(json.dumps({"version": job["version"], "step": step, "detail": detail[:500]}, ensure_ascii=False), encoding="utf-8")


def _gone(pid):
    if os.name == "nt":
        import ctypes
        k = ctypes.WinDLL("kernel32")
        k.OpenProcess.restype = ctypes.c_void_p
        h = ctypes.c_void_p(k.OpenProcess(0x100000, False, pid))  # SYNCHRONIZE
        if not h:
            return True
        try:
            return k.WaitForSingleObject(h, QUIT_S * 1000) == 0
        finally:
            k.CloseHandle(h)
    end = time.monotonic() + QUIT_S
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(TICK_S)
    return False


if __name__ == "__main__":
    sys.exit(run(sys.argv[1]))
