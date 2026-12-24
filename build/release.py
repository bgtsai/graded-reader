"""發布：把打包好的程式壓成 zip、做出簽過的更新清單（graded_reader/update.py 會核對）。只在 Actions 用，私鑰在環境變數 RELEASE_SIGNING_KEY。
python build/release.py key                      私鑰對不對：公鑰的指紋要跟 build/release_key.sha256 一樣
python build/release.py due <最新的 tag，沒有就空的>    這一版要不要發：publish／skip
python build/release.py make <graded-reader 資料夾> <輸出的資料夾>
python build/release.py notes                    Release 頁面的說明（中英對照）
要發新的一版：改 graded_reader/__init__.py 的版本與日期，changes.json 加那一版的說明（zh-Hant、en 都要有）。沒有說明就不會發。"""
import base64
import hashlib
import json
import os
import pathlib
import re
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from graded_reader import __released__, __version__, update  # noqa: E402

LANGS = ("zh-Hant", "en")


def signer(pem=None):
    """(簽一段資料的函式, 公鑰的 DER)"""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    key = serialization.load_pem_private_key((pem or os.environ["RELEASE_SIGNING_KEY"]).encode(), None)
    public = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return lambda data: key.sign(data, padding.PKCS1v15(), hashes.SHA256()), public


def check_key():
    pin = (ROOT / "build/release_key.sha256").read_text().split()[0]
    got = hashlib.sha256(signer()[1]).hexdigest()
    if not got == pin == update.KEY:
        sys.exit(f"RELEASE_SIGNING_KEY 的公鑰指紋不對：{got}，要 {pin}（程式裡的是 {update.KEY}）")
    print("金鑰對得上")


def notes(version=__version__):
    return json.loads((ROOT / "changes.json").read_text(encoding="utf-8")).get(version)


def due(latest):
    """版本比最新的大、而且寫了說明才發。"""
    if latest and update.number(__version__) <= update.number(latest.lstrip("v")):
        return "skip"
    got = notes()
    if not got:
        return "skip"
    if any(not got.get(k) for k in LANGS):
        sys.exit(f"changes.json 的 {__version__} 要有 {'、'.join(LANGS)}")
    return "publish"


def make(folder, out, pem=None, version=__version__, released=__released__, changes=None):
    """zip 與 update.json。回傳兩個檔的路徑。"""
    out.mkdir(parents=True, exist_ok=True)
    path, unpacked = out / f"{update.APP}-{version}.zip", 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                z.write(p, f"{update.APP}/{p.relative_to(folder).as_posix()}")
                unpacked += p.stat().st_size
    raw = path.read_bytes()
    text = json.dumps({"app": update.APP, "version": version, "released": released, "notes": changes or notes(version) or {}, "file": path.name, "size": len(raw), "unpacked": unpacked,
                       "sha256": hashlib.sha256(raw).hexdigest()}, ensure_ascii=False).encode()
    sign, public = signer(pem)
    b64 = lambda b: base64.b64encode(b).decode()
    feed = out / "update.json"
    feed.write_text(json.dumps({"key": b64(public), "signature": b64(sign(text)), "manifest": b64(text)}, indent=1), encoding="utf-8")
    return path, feed


def page():
    got = notes()
    lines = lambda k: "\n".join(f"- {x}" for x in got[k])
    return f"""{lines("zh-Hant")}

**第一次安裝**：下載 `{update.APP}-{__version__}.zip`，解壓縮後雙擊 `{update.EXE}`。
**已經在用**：到〔設定〕的「關於」按〔檢查更新〕。

---

{lines("en")}

**First install**: download `{update.APP}-{__version__}.zip`, unzip it and double-click `{update.EXE}`.
**Already using it**: open “Settings”, “About”, and press “Check”.
"""


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    what, args = sys.argv[1], sys.argv[2:]
    if what == "key":
        check_key()
    elif what == "due":
        print(due(args[0] if args and re.match(r"v?\d", args[0]) else ""))
    elif what == "make":
        check_key()
        path, feed = make(pathlib.Path(args[0]), pathlib.Path(args[1]))
        update.read_feed(feed.read_bytes())  # 用程式自己的核對再看一次
        print(path, path.stat().st_size)
    elif what == "notes":
        print(page())
