"""API 金鑰怎麼存：用 Windows 的 DPAPI 加密，只有這台電腦的這個 Windows 帳號解得開，資料庫被拿走也沒用。
別的系統沒有這個，就只放在記憶體裡，不寫進硬碟；小程式重開要再填一次。
沒有螢幕的主機（nas.py）例外：關機重開沒有人在旁邊再填，所以用另外一個檔案裡的鑰匙加密。只拿到資料庫或它的備份解不開；整個 data 資料夾都拿走就解得開，畫面上要講。"""
import base64
import hashlib
import hmac
import os
import pathlib

SALT = b"graded-reader api key"  # 同一個帳號的別的程式不知道這串就解不開


class Locked(Exception):
    """解不開：換了電腦或 Windows 帳號。"""


can_keep = os.name == "nt"
_file = None   # 鑰匙放在哪個檔案；None＝用 Windows 的


def keep_in(path):
    global _file, can_keep
    _file, can_keep = pathlib.Path(path), True


def _key():
    try:
        return _file.read_bytes()
    except FileNotFoundError:
        fd = os.open(_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with open(fd, "wb") as f:
            f.write(os.urandom(32))
        return _file.read_bytes()


def _mix(key, nonce, data):
    """HMAC 當成亂數，跟內容逐位元組混在一起；做兩次就還原。"""
    pad = b"".join(hmac.digest(key, b"pad" + nonce + n.to_bytes(4, "big"), "sha256") for n in range(len(data) // 32 + 1))
    return bytes(a ^ b for a, b in zip(data, pad))


def _wrap(data):
    key, nonce = _key(), os.urandom(16)
    body = nonce + _mix(key, nonce, data)
    return hmac.digest(key, b"tag" + body, hashlib.sha256) + body


def _unwrap(raw):
    key, tag, body = _key(), raw[:32], raw[32:]
    if not hmac.compare_digest(tag, hmac.digest(key, b"tag" + body, hashlib.sha256)):
        raise Locked("鑰匙不對")
    return _mix(key, body[:16], body[16:])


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
    return base64.b64encode(_wrap(text.encode()) if _file else _dpapi("CryptProtectData", text.encode())).decode() if text and can_keep else ""


def unseal(sealed):
    try:
        raw = base64.b64decode(sealed)
        return (_unwrap(raw) if _file else _dpapi("CryptUnprotectData", raw)).decode()
    except (ValueError, OSError) as e:
        raise Locked(str(e)) from e
