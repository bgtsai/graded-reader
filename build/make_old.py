"""舊瀏覽器（iOS 16.4 以前）用的一份：把 web/ 與 ui/ 的程式轉成 Safari 15 看得懂的寫法，放到 web-old/（不進 repo）。
python3 build/make_old.py <esbuild 執行檔>。先跑 make_reader.py。

要不要用這一份由 web/boot.js 在瀏覽器裡測；補缺的功能也在那裡，這裡只轉寫法。"""
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "web-old"
SKIP = {"boot.js"}  # 一般 script，本來就用舊寫法


def main(esbuild):
    shutil.rmtree(OUT, ignore_errors=True)
    files = [p for folder in ("web", "ui") for p in sorted((ROOT / folder).rglob("*.js")) if p.name not in SKIP]
    if ROOT / "web/vendor/reader.js" not in files:
        sys.exit("還沒有 web/vendor/reader.js，先跑 make_reader.py")
    # 一個檔對一個檔，不打包：網址結構跟新的那份一樣
    r = subprocess.run([esbuild, *map(str, files), "--target=safari15", "--charset=utf8", f"--outbase={ROOT}", f"--outdir={OUT}", "--log-level=warning"], capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
    if r.returncode or r.stderr.strip():
        sys.exit(f"esbuild：{r.stderr}")
    for p in OUT.rglob("*.js"):
        code = p.read_text(encoding="utf-8")
        m = re.search(r"\(\?<[=!]", code)
        if m:
            sys.exit(f"{p.relative_to(OUT)} 有往回看的正規表示式，舊的 Safari 載不進來：{code[max(0, m.start() - 60):m.end() + 20]!r}")
        m = re.search(r"(?:matches|closest|querySelector(?:All)?)\([^\n)]*:(?:focus-visible|has|modal|open|popover-open|user-invalid)\b", code)
        if m:  # CSS 裡不認得只是少一條樣式，程式裡是丟例外：iPad 上按垃圾桶沒有反應就是這樣來的
            sys.exit(f"{p.relative_to(OUT)} 的程式用了舊的 Safari 不認得的選擇器：{m[0]!r}")
        if re.search(r"^(?:await |(?:const|let|var) [^\n]*= await )", code, re.M):
            sys.exit(f"{p.relative_to(OUT)} 最外層有 await，iOS 15 前期會整頁當掉")
        p.write_text(re.sub(r"""((?:from|import)\s*\(?\s*["'])/(ui|web)/""", r"\1/old/\2/", code), encoding="utf-8", newline="\n")
    print(f"{len(files)} 個檔 → {OUT}（{sum(p.stat().st_size for p in OUT.rglob('*.js')) / 1e6:.1f} MB）")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
