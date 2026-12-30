"""檢查一個語言包寫得對不對，不用裝小程式，只要有 Python 3.10 以上。
Check a language pack without installing the program (Python 3.10+).

python3 tools/pack_check.py <資料夾 folder> [一段那種語言的文字 a passage]

資料夾裡要有 pack.json（可以再加 ui.json）。有 book 的會把那段文字切成句子印出來，看切得對不對。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from graded_reader import packs, segment, text  # noqa: E402


def main(args):
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    folder = pathlib.Path(args[0])
    if not (folder / "pack.json").exists():
        print(f"✗ {folder / 'pack.json'} ?")
        return 1
    try:
        p = packs.load(folder)
    except packs.BadPack as e:
        print("✗", e)
        text.use(packs.own("native", "en").words)      # 做包的人不一定看得懂中文，英文再講一次
        try:
            packs.load(folder)
        except packs.BadPack as again:
            print("✗", again)
        return 1
    print(f"✓ {p.own}（{p.name}、{p.code}）")
    if p.book:
        print("  book  levels:", " < ".join(p.book.levels), "　default:", p.book.level)
        if p.book.graded and p.book.freq:
            print(f"  common.txt: {len(p.book.freq.at)}")
        elif not p.book.graded:
            print("  ✗ 沒有分級資料，裝不進去：要有 common.txt，book 裡要有 grade　no level data: common.txt and book.grade are needed")
        for s in args[1:]:
            print(f"  words: {segment.words(s, p.book)}　rewritten: {segment.analyse(s, p.book)['rewrite']}")
            for n, (a, b) in enumerate(segment.split(s, p.book), 1):
                print(f"  [{n}] {segment.normal(s[a:b])}")
    else:
        print("  – 沒有 book：不能改寫這種語言的書　no book part")
    if p.native and p.code == "zh-Hant":
        print("  native  程式裡寫的就是繁體中文，不用 ui.json　the program itself is written in it")
    elif p.native:
        want, have = packs.own("native", "en").words, p.native.words
        missing, more = [k for k in want if k not in have], [k for k in have if k not in want]
        print(f"  native  ui.json: {len(want) - len(missing)} / {len(want)}")
        for k in missing[:10]:
            print("  – 還沒翻 missing:", k[:60].replace("\n", " "))
        for k in more[:10]:
            print("  – 用不到（原句改過了）unused:", k[:60].replace("\n", " "))
    else:
        print("  – 沒有 native：沒有介面和翻譯　no native part")
    if folder.resolve().name != p.code:
        print(f"  ! 資料夾名稱請用代碼 folder name should be: {p.code}")
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
