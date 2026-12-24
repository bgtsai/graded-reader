"""開 Windows 的選檔視窗。網頁拿不到檔案的完整路徑，所以由小程式開。"""
import os
import sys
import threading

from .text import mark, tr

KINDS = {  # 種類 → (標題, 檔案類型；None＝選資料夾)
    "library": (mark("選 Calibre 書庫的資料夾"), None),
    "folder": (mark("選放 EPUB 的資料夾"), None),
    "model": (mark("選模型檔"), [(mark("模型檔"), "*.gguf"), (mark("全部檔案"), "*.*")]),
    "llama": (mark("選 llama.cpp 的資料夾"), None),
    "download": (mark("選下載要放的資料夾"), None),
    "data": (mark("選放書架、單詞本、改寫的資料夾"), None),
}
_one = threading.Lock()


class CannotPick(Exception):
    pass


def available():
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        return False
    try:
        import tkinter  # noqa: F401
    except ImportError:
        return False
    return True


def pick(kind, start=""):
    """回傳選到的路徑，取消回傳空字串。視窗關掉之前不會回來。"""
    title, types = KINDS[kind]
    title, types = tr(title), types and [(tr(name), what) for name, what in types]
    if not _one.acquire(blocking=False):
        raise CannotPick(tr("選檔視窗已經開著，可能被瀏覽器蓋住了。"))
    try:
        import tkinter
        from tkinter import filedialog
        root = tkinter.Tk()
        try:
            root.withdraw()
            root.attributes("-topmost", True)  # 不然會開在瀏覽器後面
            folder = start if os.path.isdir(start) else os.path.dirname(start)
            more = {"title": title, "parent": root, **({"initialdir": folder} if os.path.isdir(folder) else {})}
            path = filedialog.askopenfilename(filetypes=types, **more) if types else filedialog.askdirectory(mustexist=True, **more)
        finally:
            root.destroy()
        return os.path.normpath(path) if path else ""
    except Exception as e:  # noqa: BLE001 — 開不起來的原因很多種，都改用貼上路徑
        print(f"選檔視窗打不開：{type(e).__name__}: {e}", file=sys.stderr)
        raise CannotPick(tr("選檔視窗打不開，請把路徑貼進來。")) from e
    finally:
        _one.release()
