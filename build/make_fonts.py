"""內建字型：下載固定版本的原檔、核對、換成 woff2（只換包裝，字一個都不少）→ web/fonts（不進 repo）。
python3 build/make_fonts.py [已經有原檔的資料夾]。要 fonttools 與 brotli。換版本時網址與 SHA-256 一起換，授權檔在 licenses/。"""
import hashlib
import io
import pathlib
import sys
import urllib.request

from fontTools.ttLib import TTFont

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "web/fonts"
FONTS = [
    ("LXGWWenKaiTC-Regular", "https://raw.githubusercontent.com/lxgw/LxgwWenkaiTC/d9836df812f20b41c40942bf42ded8657e93a517/fonts/TTF/LXGWWenKaiTC-Regular.ttf",
     "6662480a3f95b4a90c80b189c679617a48adce3a505118a6af63ce5a482b83fa"),
]


def main(folder=None):
    OUT.mkdir(parents=True, exist_ok=True)
    for name, url, sha in FONTS:
        if folder:
            raw = (pathlib.Path(folder) / url.rsplit("/", 1)[1]).read_bytes()
        else:
            with urllib.request.urlopen(url, timeout=120) as r:
                raw = r.read()
        if hashlib.sha256(raw).hexdigest() != sha:
            sys.exit(f"{name} 跟記下來的不一樣，不用它")
        font = TTFont(io.BytesIO(raw))
        count = len(font.getBestCmap())
        font.flavor = "woff2"
        font.save(OUT / f"{name}.woff2")
        print(f"{name}  {count} 字  {(OUT / f'{name}.woff2').stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(*sys.argv[1:2])
