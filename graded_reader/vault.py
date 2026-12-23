"""API 金鑰怎麼存：用 Windows 的 DPAPI 加密，只有這台電腦的這個 Windows 帳號解得開，資料庫被拿走也沒用。
別的系統沒有這個，就只放在記憶體裡，不寫進硬碟；小程式重開要再填一次。"""
import base64
import os

SALT = b"graded-reader api key"  # 同一個帳號的別的程式不知道這串就解不開


class Locked(Exception):
    """解不開：換了電腦或 Windows 帳號。"""


can_keep = os.name == "nt"


def _dpapi(name, data):
    import ctypes
    from ctypes import wintypes as w

    class Blob(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("data", ctypes.c_void_p)]

    def blob(raw, keep):
        buf = ctypes.create_string_buffer(raw, len(raw))
        keep.append(buf)
        return Blob(len(raw), ctypes.cast(buf, ctypes.c_void_p))
    fn = getattr(ctypes.WinDLL("crypt32", use_last_error=True), name)
    fn.restype = w.BOOL
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, w.DWORD, ctypes.POINTER(Blob)]
    keep, out = [], Blob()
    # 1＝CRYPTPROTECT_UI_FORBIDDEN：不能跳視窗出來問
    if not fn(ctypes.byref(blob(data, keep)), None, ctypes.byref(blob(SALT, keep)), None, None, 1, ctypes.byref(out)):
        raise Locked(f"{name} 失敗（{ctypes.get_last_error()}）")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(out.data)


def seal(text):
    """加密成可以存的文字；這個系統不能加密就回傳空的。"""
    return base64.b64encode(_dpapi("CryptProtectData", text.encode())).decode() if text and can_keep else ""


def unseal(sealed):
    try:
        return _dpapi("CryptUnprotectData", base64.b64decode(sealed)).decode()
    except (ValueError, OSError) as e:
        raise Locked(str(e)) from e
