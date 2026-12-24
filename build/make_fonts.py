"""內建字型：下載固定版本的原檔、核對、換成 woff2（只換包裝，字一個都不少；名稱是 -Latin 的只留西文）→ web/fonts（不進 repo）。
python3 build/make_fonts.py [已經有原檔的資料夾]。要 fonttools 與 brotli。換版本時網址與 SHA-256 一起換，授權檔在 licenses/。"""
import hashlib
import io
import pathlib
import re
import sys
import urllib.request
import zipfile

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "web/fonts"
GUST = "https://www.gust.org.pl/projects/e-foundry/tex-gyre/schola/qcs2.005otf.zip"
CTAN = "https://mirrors.ctan.org/fonts/tex-gyre/opentype/"
ADOBE = "https://raw.githubusercontent.com/adobe-fonts/source-serif/2823e993c53fca27c5c8749f529b56a5a7c77b6b/OTF/"
# NR＝中文不加寬、NL＝不連字、HT＝低解析度螢幕筆畫比較均勻（iPad 不理會這個）；沒有要 NF（程式用的圖示）
MAPLE = "https://github.com/SpaceTimee/Fusion-JetBrainsMapleMono/releases/download/1.2304.79/JetBrainsMapleMono-XX-NR-NL-HT.zip"
CJK = 0x2E80  # 從這裡開始是中日文，web/reader/type.js 的 MAPLE 也切在這裡
FONTS = [
    ("LXGWWenKaiTC-Regular", "https://raw.githubusercontent.com/lxgw/LxgwWenkaiTC/d9836df812f20b41c40942bf42ded8657e93a517/fonts/TTF/LXGWWenKaiTC-Regular.ttf",
     "6662480a3f95b4a90c80b189c679617a48adce3a505118a6af63ce5a482b83fa"),
    # 先拿作者官網固定版本的壓縮檔；CTAN 每次轉到不同的鏡像站，有的憑證不完整，所以只當備用、多試幾次
    ("TeXGyreSchola-Regular", (f"{GUST}!texgyreschola-regular.otf", *[CTAN + "texgyreschola-regular.otf"] * 4), "935b82e25f56b1d1276ca82793205e8ce254fbb37ebd38bedf7388cef21fbf44"),
    ("TeXGyreSchola-Italic", (f"{GUST}!texgyreschola-italic.otf", *[CTAN + "texgyreschola-italic.otf"] * 4), "2f45b8c394037951aaec73d947f0b0c3af715950f8f207c9f4290ba37a53a4d2"),
    ("TeXGyreSchola-Bold", (f"{GUST}!texgyreschola-bold.otf", *[CTAN + "texgyreschola-bold.otf"] * 4), "988c7b2a0ff0eae77d1df3338751b3c47a5e759117734a375b8e7f9de80e698b"),
    ("TeXGyreSchola-BoldItalic", (f"{GUST}!texgyreschola-bolditalic.otf", *[CTAN + "texgyreschola-bolditalic.otf"] * 4), "95f085da44c04817771f2a3a754b6eeb442b9a79e79f51dc3b0612e3cc0d75cc"),
    ("SourceSerif4-Regular", ADOBE + "SourceSerif4-Regular.otf", "edf160d0d584deee8a3bb2c3371b2a7624ca63580fbe02c57c1f4c91e84d8787"),
    ("SourceSerif4-Italic", ADOBE + "SourceSerif4-It.otf", "f8062257f4693e438a8e317c9fe2b4393f0d4eed84d897edcbfd733c30a1c1a1"),
    ("SourceSerif4-Bold", ADOBE + "SourceSerif4-Bold.otf", "f5fb9a7b1611353fdfebcf8b1e46c7d9108470f25999b841816d8b643b1856ff"),
    ("SourceSerif4-BoldItalic", ADOBE + "SourceSerif4-BoldIt.otf", "ebb5394e1e11e09480619c9bb10f020aded9530833edcbdb735a4702ae6fa09e"),
    ("JetBrainsMapleMono-Regular", MAPLE + "!JetBrainsMapleMono-Regular.ttf", "e035f84fff9df46125c1a94639ada3d4f70256f909863cc0502532efc8fc5c2f"),
    ("JetBrainsMapleMono-Italic-Latin", MAPLE + "!JetBrainsMapleMono-Italic.ttf", "fcc289c733d601548d8df96f8c73e183515d93fb41c96018ca12434f0afde136"),
    ("JetBrainsMapleMono-Bold", MAPLE + "!JetBrainsMapleMono-Bold.ttf", "e014bf29c0809a4f52c6bcff9d95fd3ebdc2d6658753c93c8542f55f2f5dcf6e"),
    ("JetBrainsMapleMono-BoldItalic-Latin", MAPLE + "!JetBrainsMapleMono-BoldItalic.ttf", "0e871bb1f7da7373655a5c2d86812457823de5c2e6e7cdb029e9aa62eb42e880"),
]


def fetch(urls, sha, cache={}):  # noqa: B006 — 同一個壓縮檔只下載一次
    """照順序試，內容對得上才用。網址後面的 !名稱＝壓縮檔裡的那一個。"""
    wrong = []
    for url in [urls] if isinstance(urls, str) else urls:
        url, _, member = url.partition("!")
        try:
            if url not in cache:
                with urllib.request.urlopen(url, timeout=60) as r:
                    raw = r.read()
                if member:
                    cache[url] = raw
            else:
                raw = cache[url]
            raw = zipfile.ZipFile(io.BytesIO(raw)).read(member) if member else raw
        except (OSError, KeyError, zipfile.BadZipFile) as e:
            wrong.append(f"{url}：{e}")
            continue
        if hashlib.sha256(raw).hexdigest() == sha:
            return raw
        wrong.append(f"{url}：跟記下來的不一樣，不用它")
    sys.exit("\n".join(wrong))


def main(folder=None):
    OUT.mkdir(parents=True, exist_ok=True)
    for name, urls, sha in FONTS:
        if folder:
            last = urls if isinstance(urls, str) else urls[-1]
            urls = (pathlib.Path(folder).resolve() / re.split("[/!]", last)[-1]).as_uri()
        raw = fetch(urls, sha)
        font = TTFont(io.BytesIO(raw))
        if name.endswith("-Latin"):  # 中文不用斜體：斜體檔裡的中文有 17 MB，用不到
            cut = subset.Subsetter(subset.Options(layout_features=["*"], name_IDs=["*"], hinting=True, notdef_outline=True))
            cut.populate(unicodes=[c for c in font.getBestCmap() if c < CJK])
            cut.subset(font)
        count = len(font.getBestCmap())
        font.flavor = "woff2"
        font.save(OUT / f"{name}.woff2")
        print(f"{name}  {count} 字  {(OUT / f'{name}.woff2').stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(*sys.argv[1:2])
