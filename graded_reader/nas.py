"""跑在 NAS 這類沒有螢幕、一直開著的主機上（Docker）。環境變數 GRADED_READER_HOST=1 打開。

跟一台 PC 的差別只有三個：
- 沒有「就在這台電腦上」：只開聽區域網路的那個埠，每台裝置都要配對。原本只有電腦上能做的，改成管理者（第 1 個人）的裝置能做。
- 第一次沒有人可以按出配對碼，所以寫在容器的紀錄裡（Lan.door()）。
- 選檔視窗、自動更新、搬資料、下載模型、借模型給別台用不到，網址整個關掉（OFF）。"""
import os
import pathlib
import re
import urllib.parse

from . import __version__

OFF = re.compile(r"/api/(pick/.+|update(/.+)?|place(/.+)?|carry/.+|download(/.+)?|hand(/.+)?)")
HOME_NAMES = (".local", ".lan", ".home", ".home.arpa", ".internal")   # 外面的網站申請不到的名稱
MOST = 6       # 找到的資料夾最多列幾個


def wanted():
    return os.environ.get("GRADED_READER_HOST", "0") not in ("", "0")


def mount():
    """NAS 上放書的資料夾掛在容器的哪裡。"""
    return pathlib.Path(os.environ.get("GRADED_READER_BOOKS") or "/books")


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
    """掛進來的資料夾：(Calibre 書庫, 一般的資料夾)。"""
    top = mount()
    if not top.is_dir():
        return [], []
    first = _inside(top)
    calibre = [p for p in [top, *first, *(q for p in first for q in _inside(p))] if (p / "metadata.db").is_file()]
    plain = [] if top in calibre else [top, *(p for p in first if p not in calibre)]
    return [str(p) for p in calibre[:MOST]], [str(p) for p in plain[:MOST]]
