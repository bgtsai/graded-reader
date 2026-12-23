"""資料與程式檔放哪裡。平常全部在程式資料夾裡（data、models），那裡不能寫才退回使用者資料夾。
書與改寫可以另外選位置，那一段在 place.py；設定固定跟著程式。"""
import functools
import os
import pathlib
import sys
import tempfile

DB = "graded-reader.db"


def program_dir():
    """打包後 exe 所在的資料夾。開發時、或用環境變數指定了位置時是 None。"""
    if getattr(sys, "frozen", False) and not os.environ.get("GRADED_READER_DATA"):
        return pathlib.Path(sys.executable).resolve().parent
    return None


def user_dir():
    """以前放資料的地方；現在是程式資料夾不能寫時的退路，也記著上次用的是哪一份（place.remember）。"""
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return pathlib.Path(local) / "graded-reader"
    return pathlib.Path.home() / ".local" / "share" / "graded-reader"


def data_dir():
    env = os.environ.get("GRADED_READER_DATA")
    if env:
        return pathlib.Path(env)
    program = program_dir()
    return program / "data" if program and usable(program / "data") else user_dir()


@functools.lru_cache
def usable(folder):
    """能不能把資料放這裡。已經有資料的一律算能：一時寫不進去要講出來，不能換去別的地方、看起來像全部不見。"""
    if (folder / DB).exists():
        return True
    if on_network(folder):
        return False
    try:
        folder.mkdir(exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def on_network(path):
    """NAS、網路磁碟。資料庫放在那裡，連線斷掉時會壞。"""
    full = os.path.realpath(path)  # 對應成 Z: 的網路磁碟也會變回 \\ 開頭
    if any(p.startswith(("\\\\", "//")) and not p.startswith("\\\\?\\") for p in (str(path), full)):
        return True
    if os.name != "nt":
        return False
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(os.path.splitdrive(full)[0] + "\\") == 4


def resource_dir():
    """打包後是 _internal，開發時是 repo 根目錄。"""
    return pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).resolve().parents[1]))


def dict_path():
    env = os.environ.get("GRADED_READER_DICT")
    if env:
        return pathlib.Path(env)
    return resource_dir() / "build" / "out" / "dict.db"
