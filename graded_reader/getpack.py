"""安裝別人做的語言包：GitHub 網址或 zip。先看裡面有什麼，使用者按了才裝；只認得 pack.json 與 ui.json，其他檔案一律不拿出來。
裝在程式資料夾的 data/packs/<代碼>/，跟自帶的同一種語言時用裝的這一個。"""
import io
import json
import os
import re
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from . import packs, ranks, segment
from .db import dumps
from .text import tr

ZIP_MAX = 30 << 20       # 整個 repo 下載下來也放得下
PACKS_MAX = 20           # 一次最多認幾個
WAIT_S = 20
KEEP_S = 30 * 86400
HOSTS = ("codeload.github.com",)
URL = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/tree/([^/?#]+)(?:/([^?#]*))?)?/?(?:[?#].*)?")
NAMES = {"pack.json": packs.FILE_MAX, "ui.json": packs.FILE_MAX, ranks.FILE: ranks.FILE_MAX}      # 只收這幾個檔，各最大多少


class BadZip(ValueError):
    pass


class _Stay(urllib.request.HTTPRedirectHandler):
    """只准留在 GitHub。"""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urllib.parse.urlsplit(newurl)
        if u.scheme != "https" or u.hostname not in HOSTS:
            raise BadZip(tr("網址轉到別的網站去了，不下載。"))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def address(url):
    """(要下載的網址, repo 裡的哪個資料夾)"""
    m = URL.fullmatch(url.strip())
    if not m:
        raise BadZip(tr("只能貼 GitHub 的網址，像 https://github.com/名字/repo，也可以是裡面的一個資料夾。"))
    owner, repo, branch, path = m.groups()
    return f"https://codeload.github.com/{owner}/{repo}/zip/{urllib.parse.quote(urllib.parse.unquote(branch or 'HEAD'))}", urllib.parse.unquote(path or "").strip("/")


def fetch(url):
    from .remote import _context
    where, path = address(url)
    open_ = urllib.request.build_opener(_Stay, urllib.request.HTTPSHandler(context=_context()))
    try:
        with open_.open(urllib.request.Request(where, headers={"User-Agent": "graded-reader"}), timeout=WAIT_S) as r:
            raw = r.read(ZIP_MAX + 1)
    except urllib.error.HTTPError as e:
        raise BadZip(tr("GitHub 上找不到這個網址，或它不是公開的。") if e.code == 404 else tr("GitHub 回應 {0}，等一下再試。", e.code)) from e
    except OSError as e:
        raise BadZip(tr("下載不下來：{0}", getattr(e, "reason", e))) from e
    return found(raw, path)


def found(raw, path=""):
    """zip 裡的語言包：[(資料夾, {檔名: 內容})]。只讀認得的檔名，大小先看目錄寫的，再限制真的讀出來的。"""
    if len(raw) > ZIP_MAX:
        raise BadZip(tr("太大了，最多 {0} MB。", ZIP_MAX >> 20))
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as e:
        raise BadZip(tr("這不是 zip 檔，或檔案壞了。")) from e
    out = {}
    with z:
        for i in z.infolist():
            folder, _, name = i.filename.replace("\\", "/").rpartition("/")
            inside = folder.partition("/")[2] if path else folder     # GitHub 的 zip 最外面多包一層「repo-分支」
            if name not in NAMES or path and not (inside == path or inside.startswith(path + "/")):
                continue
            if i.file_size > NAMES[name]:
                raise BadZip(tr("{0} 太大了，最多 {1} KB。", i.filename, NAMES[name] >> 10))
            try:
                with z.open(i) as f:
                    out.setdefault(folder, {})[name] = f.read(NAMES[name] + 1)
            except (RuntimeError, NotImplementedError, zipfile.BadZipFile, OSError, EOFError) as e:
                raise BadZip(tr("這不是 zip 檔，或檔案壞了。")) from e
    out = [(folder, files) for folder, files in sorted(out.items()) if "pack.json" in files]
    if not out:
        raise BadZip(tr("裡面沒有語言包（要有 pack.json）。"))
    if len(out) > PACKS_MAX:
        raise BadZip(tr("裡面有 {0} 個語言包，一次最多 {1} 個。網址可以指到其中一個資料夾。", len(out), PACKS_MAX))
    return out


def about(pack):
    """給人看的：這個包是什麼。"""
    return {"code": pack.code, "name": pack.name, "own": pack.own, "flag": pack.flag, "by": pack.by, "tested": pack.tested, "levels": pack.book.levels if pack.book else [],
            "native": bool(pack.native), "words": len(pack.native.words) if pack.native else 0, "all": len(packs.own("native", "en").words)}


class GetPack:
    def __init__(self, folder, home):
        self.folder, self.old = folder, home / "packs-removed"
        self._lock, self._look = threading.Lock(), {}

    @staticmethod
    def _merged(got):
        """以前的格式一種語言分成兩個資料夾：合成一個。讀不懂的原樣留著，等一下講得出哪裡錯。"""
        out, first = [], {}
        for folder, files in got:
            try:
                d = json.loads(files["pack.json"].decode("utf-8-sig"))
                old = d["format"] == 1 and d["kind"] in ("book", "native") and isinstance(d["code"], str)
            except (ValueError, KeyError, TypeError, RecursionError):
                old = False
            if not old:
                out.append((folder, files))
                continue
            if d["code"] in first and d["kind"] not in first[d["code"]][0]:
                kinds, at = first[d["code"]]
                kinds[d["kind"]] = d
                files = {**out[at][1], **files}
            else:
                kinds, at = {d["kind"]: d}, len(out)
                first.setdefault(d["code"], (kinds, at))
                out.append((folder, files))
            out[at] = (out[at][0], {**files, "pack.json": dumps(packs.upgrade(*kinds.values())).encode()})
        return out

    def look(self, got, source):
        """先看，不裝。回傳每一個是什麼、哪裡寫錯；寫錯的不能裝。"""
        out, good = [], {}
        for folder, files in self._merged(got):
            where = folder.partition("/")[2] or folder or "."
            try:
                p = packs.read(files["pack.json"], files.get("ui.json"), files.get(ranks.FILE))
                if p.book and not p.book.graded:
                    raise packs.BadPack(tr("沒有分級資料：要有 {0}，pack.json 的 book 裡要有 {1}", ranks.FILE, "grade"))
            except packs.BadPack as e:
                out.append({"where": where, "wrong": str(e)})
                continue
            if p.code in good:
                out.append({"where": where, "wrong": tr("跟前面的是同一種語言")})
                continue
            good[p.code] = files
            out.append({"where": where, **about(p), "built": packs.built(p.code), "have": (self.folder / p.code).exists()})
        ticket = secrets.token_urlsafe(9)
        with self._lock:
            self._look = {ticket: (good, source)}      # 只留最後看的那一次
        return {"ticket": ticket, "source": source, "packs": out}

    def install(self, ticket):
        with self._lock:
            good, source = self._look.pop(ticket, (None, ""))
        if not good:
            raise BadZip(tr("過期了，再看一次。"))
        for code, files in good.items():
            to = self.folder / code
            new = to.with_name(f".{code}.new")
            shutil.rmtree(new, ignore_errors=True)
            new.mkdir(parents=True)
            for name, raw in files.items():
                (new / name).write_bytes(raw)
            (new / "from.json").write_text(dumps({"source": source, "at": time.time()}), encoding="utf-8")
            self._away(code)
            os.replace(new, to)
        return list(good)

    def remove(self, code):
        """移到旁邊留 30 天，可以復原。"""
        if not self._away(code):
            raise BadZip(tr("這個語言包不是你裝的。"))

    def restore(self, code):
        old, to = self.old / code, self.folder / code
        if not old.exists():
            raise BadZip(tr("已經沒有可以復原的了。"))
        if to.exists():
            raise BadZip(tr("現在已經裝著同一種語言的語言包。"))
        to.parent.mkdir(parents=True, exist_ok=True)
        os.replace(old, to)

    def _away(self, code):
        self._purge()
        at, old = self.folder / code, self.old / code
        if not at.exists():
            return False
        shutil.rmtree(old, ignore_errors=True)
        old.parent.mkdir(parents=True, exist_ok=True)
        os.replace(at, old)
        os.utime(old)
        return True

    def _purge(self):
        for p in self.old.glob("*"):
            if p.stat().st_mtime < time.time() - KEEP_S:
                shutil.rmtree(p, ignore_errors=True)


def cuts(pack, text):
    """這個包會把這段文字切成哪幾句。給做包的人看。"""
    return [segment.normal(text[a:b]) for a, b in segment.split(text, pack)]
