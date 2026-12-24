"""右下角的小圖示、系統通知、訊息視窗。只有這支直接呼叫 Windows；選單內容與判斷在 desktop.py。"""
import ctypes
import sys
import threading
from ctypes import wintypes as w

NAME = "graded-reader"
WM_DESTROY, WM_CLOSE, WM_QUERYENDSESSION, WM_ENDSESSION, WM_NULL = 0x2, 0x10, 0x11, 0x16, 0x0
WM_LBUTTONUP, WM_RBUTTONUP, WM_USER = 0x202, 0x205, 0x400
WM_ICON = WM_USER + 20
NIN_BALLOONUSERCLICK = WM_USER + 5
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 1, 2, 4, 0x10
NIIF_USER, NIIF_LARGE_ICON, NIIF_RESPECT_QUIET_TIME = 4, 0x20, 0x80
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
SM_CXSMICON, SM_CXICON = 49, 11
MF_STRING, MF_GRAYED, MF_SEPARATOR, MF_DEFAULT = 0, 1, 0x800, 0x1000
TPM_RIGHTBUTTON, TPM_NONOTIFY, TPM_RETURNCMD = 2, 0x80, 0x100
MB_ICONERROR, MB_TOPMOST, MB_SETFOREGROUND = 0x10, 0x40000, 0x10000

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE),
                ("hIcon", w.HANDLE), ("hCursor", w.HANDLE), ("hbrBackground", w.HANDLE), ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR)]


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT), ("uCallbackMessage", w.UINT), ("hIcon", w.HANDLE),
                ("szTip", w.WCHAR * 128), ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256), ("uVersion", w.UINT),
                ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD), ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", w.HANDLE)]


def ui_language():
    """使用者的 Windows 介面是哪種語言（zh_TW、en_US）；不是格式、地區那個設定。"""
    import locale
    return locale.windows_locale.get(kernel32.GetUserDefaultUILanguage(), "")


def _sign(dll, name, result, *args):
    f = getattr(dll, name)
    f.restype, f.argtypes = result, args


# 64 位元的代號比 int 長，沒寫型別會被切掉一半
_sign(user32, "DefWindowProcW", LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_sign(user32, "RegisterClassW", w.ATOM, ctypes.POINTER(WNDCLASS))
_sign(user32, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
_sign(user32, "DestroyWindow", w.BOOL, w.HWND)
_sign(user32, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_sign(user32, "GetMessageW", ctypes.c_int, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
_sign(user32, "TranslateMessage", w.BOOL, ctypes.POINTER(w.MSG))
_sign(user32, "DispatchMessageW", LRESULT, ctypes.POINTER(w.MSG))
_sign(user32, "LoadImageW", w.HANDLE, w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT)
_sign(user32, "CreatePopupMenu", w.HMENU)
_sign(user32, "AppendMenuW", w.BOOL, w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR)
_sign(user32, "TrackPopupMenu", ctypes.c_int, w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.LPVOID)
_sign(user32, "DestroyMenu", w.BOOL, w.HMENU)
_sign(user32, "SetForegroundWindow", w.BOOL, w.HWND)
_sign(user32, "MessageBoxW", ctypes.c_int, w.HWND, w.LPCWSTR, w.LPCWSTR, w.UINT)
_sign(shell32, "Shell_NotifyIconW", w.BOOL, w.DWORD, ctypes.POINTER(NOTIFYICONDATA))
_sign(kernel32, "SetThreadExecutionState", w.DWORD, w.DWORD)
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 1
_sign(kernel32, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)


def alert(text):
    user32.MessageBoxW(None, text, NAME, MB_ICONERROR | MB_TOPMOST | MB_SETFOREGROUND)


_awake = False


def keep_awake(on):
    """不讓電腦因為沒人碰就睡著（螢幕照樣會關）。要一直由同一條執行緒呼叫，執行緒結束就失效。"""
    global _awake
    if on != _awake:
        _awake = on
        kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))


def sharp():
    """螢幕放大時，選檔視窗與選單照原本的解析度畫，不要糊掉。"""
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(1)
    except OSError:
        pass


class Tray:
    """run() 要在建立它的那條執行緒上跑，直到 close()。menu()、tip() 每次用到都重新問。"""
    def __init__(self, icon, menu, tip, on_open, on_end_session):
        self.menu, self.tip, self.on_open, self.on_end_session = menu, tip, on_open, on_end_session
        self._proc = WNDPROC(self._message)  # 要留著，不然被回收後 Windows 會叫到不存在的函式
        self._class = f"{NAME}-{id(self)}"
        self._taskbar = user32.RegisterWindowMessageW("TaskbarCreated")  # 要在建視窗之前：建立的時候就會收到訊息
        here = kernel32.GetModuleHandleW(None)
        c = WNDCLASS(lpfnWndProc=self._proc, hInstance=here, lpszClassName=self._class)
        if not user32.RegisterClassW(ctypes.byref(c)):
            raise ctypes.WinError(ctypes.get_last_error())
        # 一般的隱藏視窗，不用 message-only：那種收不到「工作列重開了」與「要關機了」
        self.hwnd = user32.CreateWindowExW(0, self._class, NAME, 0, 0, 0, 0, 0, None, None, here, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        size = user32.GetSystemMetrics
        self.icon, self.big = (user32.LoadImageW(None, str(icon), IMAGE_ICON, n, n, LR_LOADFROMFILE) for n in (size(SM_CXSMICON), size(SM_CXICON)))
        self.shown = self._add()

    def _data(self, flags=0, **kw):
        return NOTIFYICONDATA(cbSize=ctypes.sizeof(NOTIFYICONDATA), hWnd=self.hwnd, uID=1, uFlags=flags, **kw)

    def _add(self):
        d = self._data(NIF_MESSAGE | NIF_ICON | NIF_TIP, uCallbackMessage=WM_ICON, hIcon=self.icon, szTip=self.tip())
        return bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(d)))

    def refresh(self):
        return bool(shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._data(NIF_TIP, szTip=self.tip()))))

    def popup(self, text):
        d = self._data(NIF_INFO, szInfo=text[:255], szInfoTitle=NAME, dwInfoFlags=NIIF_USER | NIIF_LARGE_ICON | NIIF_RESPECT_QUIET_TIME, hBalloonIcon=self.big)
        return bool(shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(d)))

    def run(self):
        m = w.MSG()
        while user32.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(m))
            user32.DispatchMessageW(ctypes.byref(m))

    def close(self):
        user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)  # 視窗只能由建立它的執行緒關

    def _message(self, hwnd, msg, wp, lp):
        if msg == WM_ICON:
            if lp in (WM_LBUTTONUP, NIN_BALLOONUSERCLICK):
                _later(self.on_open)
            elif lp == WM_RBUTTONUP:
                self._open_menu()
            return 0
        if msg == self._taskbar:
            self.shown = self._add()  # 檔案總管重開過，圖示要自己放回去
            return 0
        if msg == WM_QUERYENDSESSION:
            return 1
        if msg == WM_ENDSESSION:
            if wp:
                self.on_end_session()
            return 0
        if msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._data()))
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    def _open_menu(self):
        items, h, at = self.menu(), user32.CreatePopupMenu(), w.POINT()
        for n, item in enumerate(items, 1):
            if item is None:
                user32.AppendMenuW(h, MF_SEPARATOR, 0, None)
            else:
                user32.AppendMenuW(h, MF_STRING | (0 if item[1] else MF_GRAYED) | (MF_DEFAULT if n == 1 else 0), n, item[0])
        user32.GetCursorPos(ctypes.byref(at))
        user32.SetForegroundWindow(self.hwnd)  # 沒有這行，點別的地方選單不會收起來
        got = user32.TrackPopupMenu(h, TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD, at.x, at.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(h)
        if got:
            _later(items[got - 1][2])


def _later(fn):
    """在別的執行緒做，圖示才不會卡住。"""
    def work():
        try:
            fn()
        except Exception as e:  # noqa: BLE001 — 選單的動作失敗不能讓小圖示不見
            print(f"小圖示的動作失敗：{type(e).__name__}: {e}", file=sys.stderr)
    threading.Thread(target=work, daemon=True).start()
