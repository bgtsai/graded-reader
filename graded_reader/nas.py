"""跑在 NAS 這類沒有螢幕、一直開著的主機上（Docker）。環境變數 GRADED_READER_HOST=1 打開。

跟一台 PC 的差別只有三個：
- 沒有「就在這台電腦上」：只開聽區域網路的那個埠，每台裝置都要配對。原本只有電腦上能做的，改成管理者（第 1 個人）的裝置能做。
- 第一次沒有人可以按出配對碼，所以寫在容器的紀錄裡（Lan.door()）。
- 選檔視窗、自動更新、搬資料、借模型給別台、連到另一台主機用不到，網址整個關掉（OFF）。
模型可以在這台跑（llama.cpp 在映像檔裡，模型檔自己放或按〔下載〕），也可以不跑，讓家裡的電腦來幫忙；兩種可以一起。"""
import os
import pathlib
import re
import urllib.parse

from . import __version__

OFF = re.compile(r"/api/(pick/.+|update(/.+)?|place(/.+)?|carry/.+|hand(/.+)?|host(/.+)?)")
HOME_NAMES = (".local", ".lan", ".home", ".home.arpa", ".internal")   # 外面的網站申請不到的名稱
MOST = 6       # 找到的資料夾最多列幾個


def wanted():
    return os.environ.get("GRADED_READER_HOST", "0") not in ("", "0")


def mounts():
    """NAS 上的資料夾掛在容器的哪裡：(自己的 EPUB, Calibre 書庫)。"""
    return tuple(pathlib.Path(os.environ.get(k) or d) for k, d in (("GRADED_READER_BOOKS", "/books"), ("GRADED_READER_CALIBRE", "/calibre")))


def model_home(data):
    """模型檔放哪裡：有掛 /models 就放那裡，沒有就放資料夾裡（放在容器自己的地方，重建容器就不見了）。"""
    own = os.environ.get("GRADED_READER_MODELS")
    return pathlib.Path(own) if own else pathlib.Path("/models") if os.path.ismount("/models") else pathlib.Path(data) / "models"


def models(home):
    """可以用的模型檔。看圖用的附件、分成好幾個檔的後面幾個不列。"""
    found = [p for f in [home, *_inside(home)] if f.is_dir() for p in sorted(f.glob("*.gguf"))]
    return [str(p) for p in found if not p.name.lower().startswith("mmproj") and not re.search(r"-(?!00001)\d{5}-of-\d{5}\.gguf$", p.name)]


def llama():
    return os.environ.get("GRADED_READER_LLAMA", "")


def cards(exe):
    """llama.cpp 用得到的顯示卡：[{name, total（MB）}]。容器沒有拿到顯示卡、或驅動程式不合，都是空的。"""
    from .engine import _tool, server_exe
    exe = server_exe(exe) if exe else ""
    if not exe or not os.path.isfile(exe):
        return []
    return [{"name": name, "total": int(total)} for name, total in re.findall(r"^\s+(?:Vulkan|CUDA)\d+: (.*?) \((\d+) MiB, \d+ MiB free\)\s*$", _tool(exe, "--list-devices"), re.M) if "llvmpipe" not in name]


def fronts():
    """使用者自己設了反向代理的網址（GRADED_READER_URL，好幾個用逗號隔開）：{主機名稱與埠: 完整網址}"""
    urls = [u.strip().rstrip("/") for u in os.environ.get("GRADED_READER_URL", "").split(",") if u.strip()]
    return {urllib.parse.urlsplit(u).netloc.lower(): u for u in urls}


def origin_of(host, near):
    """瀏覽器用這個位址連進來可不可以：回傳網址，不行是 None。
    容器不知道自己在外面叫什麼，所以不能像 PC 那樣比對。擋的是別人的網站改 DNS 指過來：那種一定是外面申請得到的名稱，家裡的位址和名稱都不是。"""
    host = host.lower()
    if host in fronts():
        return fronts()[host]
    try:
        name = urllib.parse.urlsplit("//" + host).hostname or ""
    except ValueError:
        return None
    ok = near(name) or re.fullmatch(r"[a-z0-9_-]*[a-z_-][a-z0-9_-]*", name) or re.fullmatch(r"[a-z0-9._-]+", name) and name.endswith(HOME_NAMES)
    return f"http://{host}" if ok else None


def announce(code, alone, port):
    """配對碼印在紀錄。看得到紀錄的就是管這台 NAS 的人。還不知道他看得懂哪種語言，所以中英文都印。"""
    zh = "還沒有管理者的裝置。用瀏覽器打開下面的網址，輸入配對碼：" if alone else "要多加一台管理者的裝置，10 分鐘內輸入這組配對碼（不用就不必理會）："
    en = "No administrator yet. Open this address in a browser and enter the pairing code:" if alone else "To pair another administrator device, enter this code within 10 minutes (otherwise ignore it):"
    line = "=" * 64
    print(f"\n{line}\n graded-reader {__version__}\n {zh}\n {en}\n\n     http://<NAS 的位址 / NAS address>:{port}/\n     {code[:3]} {code[3:]}\n{line}\n", flush=True)


def _inside(folder):
    try:
        return sorted((p for p in folder.iterdir() if p.is_dir() and not p.name.startswith((".", "@", "#"))), key=lambda p: p.name.lower())   # @eaDir、#recycle 是 Synology 自己的
    except OSError:
        return []


def folders():
    """掛進來的資料夾：(Calibre 書庫, 一般的資料夾)。書庫放在自己的 EPUB 裡面也找得到；那時外面那一層就不列，不然同一本會出現兩次。"""
    own, other = mounts()
    first = _inside(own)
    calibre = [p for top, some in ((other, _inside(other)), (own, first)) for p in [top, *some, *(q for p in some for q in _inside(p))] if (p / "metadata.db").is_file()]
    mixed = any(p.is_relative_to(own) for p in calibre)
    plain = ([] if mixed or not own.is_dir() else [own]) + ([p for p in first if not any(c.is_relative_to(p) for c in calibre)] if own not in calibre else [])
    return [str(p) for p in calibre[:MOST]], [str(p) for p in plain[:MOST]]
