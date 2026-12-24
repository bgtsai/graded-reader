"""語言包：英文＋繁體中文從包裡讀之後，跟以前一個字都不差；寫壞的包要擋下來、講得出哪裡錯。
python3 tests/test_packs.py；--mutants 逐條改壞。"""
import copy
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT, HERE = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1]), pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
import fixtures as fx  # noqa: E402
from graded_reader import packs, prompts, quotes, segment  # noqa: E402
from graded_reader.packs import EN, PAIR, ZH_HANT, BadPack  # noqa: E402

fails = []
# 切句最容易走樣的地方：縮寫、人名縮寫、說話的人、點點點、只有標點、引號後面、代理對
HARD = """“Stop!” Mr. Bennet cried. “Is it?” said he. He came at 3 p.m. Then he left. See No. 5, vol. ii. of it. No. That is all.
J. K. Rowling met Dr. Smith on St. James St. in Oct. 1850. Was it I? It was I. He did. “Wait . . . I know,” she said. “Oh! I replied quickly.
He paused… Then, etc. The end. * * * [12] “What?” Old Tom Brown said quietly. ‘’Tis he!’ I cried. (Yes.) “No.” “Yes.” _Really?_ Yes!
😀 Hi there. Bye 👨‍👩‍👧 now. Messrs. Hill & Co. sold it. A. B. C. D. “Go!”—and he went. Capt. Ahab, Lieut. Starbuck. The U.S. Navy. i.e. this. E.g. That.
It cost 3.50 dollars. 4. Then five? 6 more! “He said ‘no.’” Then went. Prof. X. vs. Y. Fig. 3 shows it. The fig. Then a plum. ... Well.... So
Café naïve résumé. “Come,” he said; “now.” ‘I—’ ‘Hush!’ she whispered. “You!” Suddenly he turned. “You!” Mary Ann Lee softly said so.""".split("\n")
WAS = "bc46175294e099fb"  # 還沒有語言包的版本（9e6994a）算出來的


def check(name, ok, got=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"　→ {got}"))
    if not ok:
        fails.append(name)


def digest(split, fix):
    h = hashlib.sha256()
    for t in [*HARD, *fx.ENGLISH, *(s for p in fx.ENGLISH for s in p.split(". "))]:
        for v in (t, t.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")):
            got = split(v)
            h.update(json.dumps(got, ensure_ascii=False).encode())
            for a, b in got["sentences"]:
                for w in ("“{}”", "‘{}", '{}"', '"{}"', "{}”", "“'{}'\" "):
                    h.update(str(fix("B1", v[a:b], w.format(v[a:b]))).encode())
                h.update(str(fix("ZH", v[a:b], "「他說『好』。」" + v[a:a + 3])).encode())
    return h.hexdigest()[:16]


def wrong(d, where, change):
    """改壞一處，要講得出是哪裡。"""
    d = copy.deepcopy(d)
    change(d)
    try:
        packs.parse(json.dumps(d).encode())
    except BadPack as e:
        return where in str(e) or str(e)
    return "收下來了"


def run():
    got = digest(lambda t: segment.analyse(t, EN), lambda lv, s, o: quotes.fix(lv, s, o, EN, ZH_HANT))
    check("英文的切句、算字、引號跟以前一模一樣", got == WAS, got)
    check("種類與順序", prompts.kinds(PAIR) == ["A2", "B1", "B2", "C1", "ZH", "SENSE", "SENTENCE"] and PAIR.work == ["A2", "B1", "B2", "C1", "ZH"])
    check("翻譯的提示詞填上書的語言", all("{" not in prompts.default(k, PAIR) + prompts.locked(k, PAIR) and "English" in prompts.default(k, PAIR) for k in ("ZH", "SENSE", "SENTENCE")))
    check("書就是母語寫的：只有改寫", packs.Pair(EN, type("N", (), {"code": "en", "tag": "T-en"})()).work == EN.levels)

    for f in sorted((ROOT / "packs").glob("*/*")):
        try:
            p = packs.load(f)
            check(f"自帶的 {f.parent.name}/{f.name} 讀得進來，代碼跟資料夾一樣", p.code == f.name and isinstance(p, packs.Book if f.parent.name == "book" else packs.Native), p)
        except BadPack as e:
            check(f"自帶的 {f.parent.name}/{f.name} 讀得進來", False, e)

    book, native = (json.loads((ROOT / "packs" / p / "pack.json").read_text(encoding="utf-8")) for p in ("book/en", "native/zh-Hant"))
    for label, d, where, change in (
            ("多出來的欄位", book, "script", lambda d: d.update(script="alert(1)")),
            ("級數太多", book, "levels", lambda d: d.update(levels=d["levels"] * 3)),
            ("級數重複", book, "第 2 級", lambda d: d["levels"][1].update(id="A2")),
            ("級數名稱撞到程式在用的", book, "第 1 級", lambda d: d["levels"][0].update(id="ZH")),
            ("級數名稱是保留的", book, "第 1 級", lambda d: d["levels"][0].update(id="SENSE")),
            ("級數名稱有怪字", book, "第 1 級", lambda d: d["levels"][0].update(id="A2<b>")),
            ("預設的級數不在裡面", book, "level", lambda d: d.update(level="D1")),
            ("提示詞少了 {RULES}", book, "{RULES}", lambda d: d.update(rewrite="Rewrite at {LEVEL}.")),
            ("提示詞太長", book, "rewrite", lambda d: d.update(rewrite="{LEVEL}{RULES}" + "x" * 3000)),
            ("沒有句尾符號", book, "end", lambda d: d["split"].update(end="")),
            ("清單太長", book, "abbr", lambda d: d["split"].update(abbr=["x"] * 2001)),
            ("引號不是一對", book, "pairs", lambda d: d["quotes"].update(pairs=[["“"]])),
            ("分級的界線沒有由小到大", book, "edges", lambda d: d["grade"].update(edges=[1.7, .4, 2.4])),
            ("分級的界線跟級數對不上", book, "edges", lambda d: d["grade"].update(edges=[.4, 1.7])),
            ("格式是新版的", book, "新版", lambda d: d.update(format=2)),
            ("代碼想跑到別的資料夾", book, "code", lambda d: d.update(code="../en")),
            ("翻譯沒有 {BOOK}", native, "{BOOK}", lambda d: d.update(translate="Translate English.")),
            ("沒有這種處理", native, "post", lambda d: d.update(post="os.system")),
            ("想用別人的存檔代碼", native, "tag", lambda d: d.update(code="fr")),
            ("繁中換了存檔代碼", native, "tag", lambda d: d.update(tag="T-zh"))):
        got = wrong(d, where, change)
        check(f"擋下來：{label}", got is True, got)
    for label, raw, word in (("不是 JSON", b'{\n"a": 1\n"b": 2}', "第 3 行"), ("不是 UTF-8", "{\"a\": \"中\"}".encode("big5"), "UTF-8"), ("太大", b" " * (packs.FILE_MAX + 1), "太大"), ("疊太多層", b"[" * 100_000, "格式不對"), ("最外層不是物件", b"[]", "物件")):
        try:
            packs.parse(raw)
            check(f"擋下來：{label}", False, "收下來了")
        except BadPack as e:
            check(f"擋下來：{label}", word in str(e), e)

    # 包裡的字當成普通的字：看起來像正規表示式也不會變成規則，更不會卡住
    d = copy.deepcopy(book)
    d["split"].update(end=".^]-", abbr=["(a+)+$"], close="])")
    d["split"]["said"]["verbs"] = ["(\\w+\\s?)+$"]
    d["quotes"] = {"pairs": [["]", "["], ["^", "$"]], "straight": ["-"], "elided": ["(x+x+)+y"]}
    odd, begin = packs.parse(json.dumps(d).encode()), time.monotonic()
    segment.split(("a" * 5000 + ". ") * 20 + "x" * 5000, odd)
    quotes.tidy("]a[ " + "x" * 5000, "]b[ " + "'x" * 2000, odd.quotes)
    check("像正規表示式的字不會變成規則、不會卡住", time.monotonic() - begin < 2, time.monotonic() - begin)

    # 沒有空格的語言
    d = copy.deepcopy(book)
    d.update(code="ja", split={"end": "。！？", "close": "」』）", "open": "「『（", "space": False}, words={"letters": "char"}, quotes={"pairs": [["「", "」"], ["『", "』"]]})
    ja, text = packs.parse(json.dumps(d).encode()), "「行くぞ！」彼は言った。雨だった。本当に？「ああ。」"
    check("沒有空格也切得開", segment.sentences(text, ja) == ["「行くぞ！」", "彼は言った。", "雨だった。", "本当に？", "「ああ。」"], segment.sentences(text, ja))
    check("兩個字算一個字", segment.words("雨だった。", ja) == 2 and segment.words("雨だ。", ja) == 1)


# (檔案, 原文, 改壞, 應該抓到的檢查)；第一條沒有改壞
MUTANTS = [
    ("segment.py", "import hashlib\n", "import hashlib  # 對照\n", None),
    ("segment.py", "rest.lstrip(rules.open)", "rest", "跟以前一模一樣"),
    ("segment.py", "and word[1] not in rules.alone", "", "跟以前一模一樣"),
    ("segment.py", "if w not in rules.soft or", "if", "跟以前一模一樣"),
    ("segment.py", '"[" + "".join(map(re.escape, chars)) + "]"', '"[" + chars[0] + "".join(chars[1:]) + "]"', "正規表示式"),
    ("segment.py", "if not rules.space or _is_end", "if _is_end", "沒有空格也切得開"),
    ("quotes.py", "or before in quotes.openers", "", "跟以前一模一樣"),
    ("packs.py", '    _need(not more, where + "、".join(more), "不認得這個欄位")', "    pass", "多出來的欄位"),
    ("packs.py", "name not in RESERVED and ", "", "保留的"),
    ("packs.py", "and stops == sorted(set(stops))", "", "由小到大"),
    ("packs.py", '    _need(isinstance(v, str) and CODE.fullmatch(v), "code"', '    _need(isinstance(v, str), "code"', "別的資料夾"),
]


def mutate():
    missed = 0
    for file, old, new, label in MUTANTS:
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            for part in ("graded_reader", "packs"):
                shutil.copytree(ROOT / part, home / part, ignore=shutil.ignore_patterns("__pycache__"))
            p = home / "graded_reader" / file
            s = p.read_text(encoding="utf-8")
            assert old in s, (file, old)
            p.write_text(s.replace(old, new), encoding="utf-8")
            out = subprocess.run([sys.executable, __file__], env={**os.environ, "GR_ROOT": str(home), "PYTHONIOENCODING": "utf-8"}, capture_output=True, text=True, encoding="utf-8", timeout=60)
            text = out.stdout + out.stderr
            good = out.returncode == 0 if label is None else any(label in line for line in text.splitlines() if line.startswith("FAIL")) or label == "正規表示式" and out.returncode
            missed += not good
            print(("抓到 " if label and good else "ok   " if good else "沒抓到 ") + (label or "什麼都沒改壞") + "　" + old.strip()[:50])
            if label is None and not good:
                print(text[-1500:])
                return 1
    return missed


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        sys.exit(bool(mutate()))
    run()
    print("全部通過" if not fails else f"沒過 {len(fails)} 項")
    sys.exit(bool(fails))
