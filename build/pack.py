"""打包成資料夾版 exe（只能在 Windows 跑）：python build/pack.py [輸出的資料夾，預設 dist]
先跑 make_dict.py 與 make_reader.py。輸出的 <資料夾>/graded-reader 整個給使用者。"""
import importlib.metadata
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from graded_reader import __version__  # noqa: E402

NAME = "graded-reader"
DATA = [("web", "web"), ("packs", "packs"), ("changes.json", "."), ("levels", "levels"), ("web-old", "web-old"), ("ui/gr-ui.css", "ui"), ("ui/gr-ui.js", "ui"), ("ui/gr-form.js", "ui"), ("ui/text.js", "ui"), ("ui/icon.ico", "ui"), ("ui/touch.png", "ui"), ("ui/flags", "ui/flags"), ("build/out/dict.db", "build/out")]
NEEDED = ["web/vendor/reader.js", "web/vendor/opencc.js", "web/fonts/LXGWWenKaiTC-Regular.woff2", *(f"web/fonts/{f}-{k}.woff2" for f in ("TeXGyreSchola", "SourceSerif4") for k in ("Regular", "Italic", "Bold", "BoldItalic")), *(f"web/fonts/JetBrainsMapleMono-{k}.woff2" for k in ("Regular", "Bold", "Italic-Latin", "BoldItalic-Latin")), "web-old/web/vendor/reader.js", "web-old/web/vendor/opencc.js", "build/out/dict.db", "levels/en/cefrj-vocabulary-profile-1.5.csv", "levels/en/octanove-vocabulary-profile-c1c2-1.0.csv"]
README = """graded-reader {version}

雙擊 graded-reader.exe。瀏覽器會自己打開，右下角會多一個小圖示（沒看到的話，按一下「^」就在裡面）。
要結束程式，在小圖示上按右鍵選〔結束〕。

第一次執行，Windows 可能會說「Windows 已保護您的電腦」，因為這個程式沒有買簽章。
按〔其他資訊〕，再按〔仍要執行〕。

要用平板、手機讀：在書架按〔其他裝置〕。Windows 問要不要允許時，選〔允許〕（私人網路）。

要更新：書架的〔設定〕→「關於」→〔檢查更新〕。
自己更新也可以：先結束程式，把新的解壓縮到同一個資料夾，直接覆蓋，不要先刪。
書架、單詞本、改寫、設定都在這個資料夾的 data 裡，下載的模型在 models 裡，刪掉就沒有了。
在〔設定〕的「資料放在哪裡」可以換位置。

「licenses」資料夾是用到的套件的授權。
"""


def version_file(path):
    n = (*map(int, re.findall(r"\d+", __version__)[:3]), 0)
    path.write_text(f"""VSVersionInfo(ffi=FixedFileInfo(filevers={n}, prodvers={n}, mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040404B0', [StringStruct('FileDescription', '{NAME}'), StringStruct('FileVersion', '{__version__}'),
    StringStruct('ProductName', '{NAME}'), StringStruct('ProductVersion', '{__version__}'), StringStruct('OriginalFilename', '{NAME}.exe')])]),
    VarFileInfo([VarStruct('Translation', [0x0404, 1200])])])
""", encoding="utf-8")


def package_license(name, target):
    """從裝好的套件拿授權檔，版本才會跟打包進去的一樣。"""
    found = [f for f in importlib.metadata.files(name) or [] if re.search(r"(?i)dist-info/(.*/)?(licen[sc]e|copying)[^/]*$", f.as_posix())]
    if not found:
        sys.exit(f"{name} 沒有附授權檔")
    target.write_bytes(b"\n\n".join(f.locate().read_bytes() for f in found))


def licenses(folder):
    shutil.copytree(ROOT / "licenses", folder)
    shutil.copy(ROOT / "LICENSE", folder / "graded-reader.txt")
    shutil.copy(ROOT / "THIRD_PARTY.md", folder / "THIRD_PARTY.md")
    package_license("pillow", folder / "Pillow.txt")
    package_license("certifi", folder / "certifi.txt")
    package_license("segno", folder / "segno.txt")
    package_license("pyinstaller", folder / "PyInstaller.txt")
    base = pathlib.Path(sys.base_prefix)
    shutil.copy(base / "LICENSE.txt", folder / "Python.txt")
    tk = next(iter(sorted((base / "tcl").glob("tk8*/license.terms"))), None)
    if not tk:
        sys.exit("找不到 Tcl/Tk 的授權檔")
    shutil.copy(tk, folder / "Tcl-Tk.txt")
    # 表裡寫到的每一個授權檔都要在
    listed = set(re.findall(r"`licenses/([^`]+)`", (ROOT / "THIRD_PARTY.md").read_text(encoding="utf-8")))
    have = {p.name for p in folder.iterdir()} - {"THIRD_PARTY.md"}
    if listed != have:
        sys.exit(f"THIRD_PARTY.md 與授權檔對不上：只在表裡 {listed - have}、只有檔案 {have - listed}")


def main(out):
    for f in NEEDED:
        if not (ROOT / f).is_file():
            sys.exit(f"還沒有 {f}")
    work = ROOT / "build/out/pack"
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(out / NAME, ignore_errors=True)
    work.mkdir(parents=True)
    version_file(work / "version.txt")
    subprocess.run([sys.executable, "-m", "PyInstaller", str(ROOT / "build/launch.py"), "--name", NAME, "--onedir", "--windowed", "--noconfirm", "--clean", "--noupx",
                    "--icon", str(ROOT / "ui/icon.ico"), "--version-file", str(work / "version.txt"), "--paths", str(ROOT),
                    "--distpath", str(out), "--workpath", str(work / "work"), "--specpath", str(work),
                    *[x for a, b in DATA for x in ("--add-data", f"{ROOT / a};{b}")],
                    *[x for m in ("numpy", "opencc", "cryptography", "playwright", "psutil", "setuptools") for x in ("--exclude-module", m)]], check=True)
    folder = out / NAME
    licenses(folder / "licenses")
    (folder / "先看這裡.txt").write_text(README.format(version=__version__), encoding="utf-8-sig", newline="\r\n")
    size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
    print(f"{folder}  {size / 1e6:.0f} MB")


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "dist").resolve())
