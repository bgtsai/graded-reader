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
CTAN = "https://mirrors.ctan.org/fonts/tex-gyre/opentype/"
ADOBE = "https://raw.githubusercontent.com/adobe-fonts/source-serif/2823e993c53fca27c5c8749f529b56a5a7c77b6b/OTF/"
FONTS = [
    ("LXGWWenKaiTC-Regular", "https://raw.githubusercontent.com/lxgw/LxgwWenkaiTC/d9836df812f20b41c40942bf42ded8657e93a517/fonts/TTF/LXGWWenKaiTC-Regular.ttf",
     "6662480a3f95b4a90c80b189c679617a48adce3a505118a6af63ce5a482b83fa"),
    # 2.005 版。CTAN 的網址不帶版本，出新版時 SHA-256 對不上會停下來；固定版本的壓縮檔在 https://www.gust.org.pl/projects/e-foundry/tex-gyre/schola/qcs2.005otf.zip
    ("TeXGyreSchola-Regular", CTAN + "texgyreschola-regular.otf", "935b82e25f56b1d1276ca82793205e8ce254fbb37ebd38bedf7388cef21fbf44"),
    ("TeXGyreSchola-Italic", CTAN + "texgyreschola-italic.otf", "2f45b8c394037951aaec73d947f0b0c3af715950f8f207c9f4290ba37a53a4d2"),
    ("TeXGyreSchola-Bold", CTAN + "texgyreschola-bold.otf", "988c7b2a0ff0eae77d1df3338751b3c47a5e759117734a375b8e7f9de80e698b"),
    ("TeXGyreSchola-BoldItalic", CTAN + "texgyreschola-bolditalic.otf", "95f085da44c04817771f2a3a754b6eeb442b9a79e79f51dc3b0612e3cc0d75cc"),
    ("SourceSerif4-Regular", ADOBE + "SourceSerif4-Regular.otf", "edf160d0d584deee8a3bb2c3371b2a7624ca63580fbe02c57c1f4c91e84d8787"),
    ("SourceSerif4-Italic", ADOBE + "SourceSerif4-It.otf", "f8062257f4693e438a8e317c9fe2b4393f0d4eed84d897edcbfd733c30a1c1a1"),
    ("SourceSerif4-Bold", ADOBE + "SourceSerif4-Bold.otf", "f5fb9a7b1611353fdfebcf8b1e46c7d9108470f25999b841816d8b643b1856ff"),
    ("SourceSerif4-BoldItalic", ADOBE + "SourceSerif4-BoldIt.otf", "ebb5394e1e11e09480619c9bb10f020aded9530833edcbdb735a4702ae6fa09e"),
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
