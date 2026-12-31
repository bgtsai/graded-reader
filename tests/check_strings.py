"""介面文字有沒有都包起來（ui/text.js 的 tr、graded_reader/text.py 的 tr()），只看程式碼，1 秒；再用一個假的母語開起來，看頁面、對照表、錯誤訊息都換了。
python3 tests/check_strings.py [--mutants]。句子從哪裡找出來的：build/make_strings.py。"""
import ast
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "build")]
import make_strings as ms  # noqa: E402

# 紀錄檔、當機記錄、主控台：拿來查問題的，每種語言都要一樣
LOGS = re.compile(r"(^|\.)(console\.\w+|print|journal\.\w+|step\.end|_interrupt|_make_room|_change|_begin|_line|_write|Journal)$")
FILES = {
    "graded_reader/journal.py": "當機記錄",
    "graded_reader/swap.py": "換檔時的紀錄；要給使用者看的由 update.py 說",
}
# (檔案, 句子裡有這個, 為什麼不翻)
ALLOW = [
    ("graded_reader/mix.py", '[)）', "拆詞典、拆模型回答用的標點"),
    ("graded_reader/mix.py", '的地', "拆詞典、拆模型回答用的標點"),
    ("graded_reader/mix.py", '[,，', "拆詞典、拆模型回答用的標點"),
    ("graded_reader/mix.py", '[;；', "拆詞典、拆模型回答用的標點"),
    ("graded_reader/mix.py", '「」', "拆詞典、拆模型回答用的標點"),
    ("graded_reader/__main__.py", "跑在 NAS", "命令列的說明"),
    ("graded_reader/nas.py", "還沒有管理者的裝置", "寫在容器紀錄裡，中英文一起印"),
    ("graded_reader/nas.py", "要多加一台管理者的裝置", "同上"),
    ("graded_reader/vault.py", "鑰匙不對", "只進紀錄"),
    ("web/boot.js", "壓縮的內容", "補舊 iPad 缺的功能用的，只進主控台"),
    ("web/boot.js", "只會解 deflate-raw", "同上"),
    ("web/reader/bridge.js", "換改寫", "給閱讀器看的代號"),
    ("web/reader/compare.js", "國", "拿來量字寬的"),
    ("web/reader/compare.js", "Aa中", "拿來載入字型的"),
    ("web/reader/measure.js", "Aa中", "拿來載入字型的"),
    ("web/reader/flow.js", "下一章", "段落的代號，不顯示"),
    ("web/reader/panel.js", "設定面板找不到", "寫程式的人才看得到"),
    ("web/reader/type.js", "霞鶩文楷", "字型的名字"),
    ("web/letters.js", "綠色的門", "中日韓文字的範例，不跟著母語換"),
    ("ui/text.js", "、", "作者之間的分隔"),
    ("ui/text.js", "中文", "母語是繁體中文時的短名稱"),
    ("graded_reader/__main__.py", "不開瀏覽器", "--help 的說明"),
    ("graded_reader/__main__.py", "不另外開瀏覽器", "--help 的說明"),
    ("graded_reader/calibre.py", "、", "作者之間的分隔"),
    ("graded_reader/epub.py", "、", "作者之間的分隔"),
    ("graded_reader/folder.py", "、", "作者之間的分隔"),
    ("graded_reader/epub.py", "㐀-鿿", "規則"),
    ("graded_reader/db.py", "CREATE TABLE", "資料庫的結構"),
    ("graded_reader/db.py", "ALTER TABLE", "資料庫的結構"),
    ("graded_reader/doubt.py", "", "對數字、對詞典意思用的字"),
    ("graded_reader/dictionary.py", "男子名|女子名", "詞典裡的字"),
    ("graded_reader/dictionary.py", "的(過去|現在", "詞典裡的字"),
    ("graded_reader/newbook.py", "{0}＋{1}", "兩邊各自翻過了"),
    ("graded_reader/names.py", '"“‘', "開頭的引號"),
    ("graded_reader/names.py", '”‘’', "名字前後要去掉的標點"),
    ("graded_reader/story.py", '"“”「」『』', "標題前後要去掉的標點"),
    ("graded_reader/story.py", "標題)", "模型的回答裡要拿掉的字"),
    ("graded_reader/packs.py", "<", "主控台印出來的"),
    ("graded_reader/wordlist.py", "\u3400-", "看單字表的規則"),
    ("graded_reader/wordlist.py", ";:=|，；：＝", "同上：分隔的符號"),
    ("graded_reader/wordlist.py", "\\d{1,5}[.)、", "同上：行首的編號"),
    ("graded_reader/wordlist.py", "單字", "別人的單字表第一行的欄位名稱"),
    ("graded_reader/wordlist.py", "单词", "同上"),
    ("graded_reader/wordlist.py", "英文", "同上"),
    ("graded_reader/wordlist.py", "meaning|definition", "同上"),
    ("graded_reader/wordlist.py", "；", "附的意思有好幾欄時接起來"),
    ("graded_reader/place.py", "換掉的 ", "資料夾的名字，要認得出以前建的"),
    ("graded_reader/rewrite.py", "{0}\u3000書 {1} 第 {2} 段起", "寫進當機記錄的"),
    ("graded_reader/heading.py", ".。”」", "句子結尾的標點"),
    ("graded_reader/rewrite.py", "翻譯", "同上"),
    ("graded_reader/rewrite.py", "改寫 {0}", "同上"),
    ("graded_reader/rewrite.py", "背景處理", "同上"),
    ("graded_reader/rewrite.py", "閱讀中", "同上"),
    ("graded_reader/server.py", "\\s*[:：(（]", "規則"),
    ("web/reader/sets.js", "桃樂絲", "範例是那種文字本身，不跟著母語換"),
    ("graded_reader/vault.py", "失敗（", "Windows 的錯誤代碼，只進紀錄檔"),
    ("graded_reader/words.py", "。，、；：！？", "單字頭尾要去掉的標點"),
]
BAD = []


def check(name, ok, got=""):
    if not ok:
        BAD.append(name)
        print("FAIL", name, got)


def early(src):
    """Python 最外層（載入時就跑、還不知道母語）直接用了 tr() 的行號；要用 mark()。"""
    out = []

    def go(n, inside):
        if isinstance(n, ast.Call) and ast.unparse(n.func) == "tr" and not inside:
            out.append(n.lineno)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            for d in [*n.args.defaults, *n.args.kw_defaults, *getattr(n, "decorator_list", [])]:
                if d:
                    go(d, inside)
            for b in n.body if isinstance(n.body, list) else [n.body]:
                go(b, True)
            return
        for c in ast.iter_child_nodes(n):
            go(c, inside)
    go(ast.parse(src), False)
    return out


def code(root):
    found = ms.scan(root)
    used = set()
    for f in found:
        if f.ok or f.file in FILES or any(LOGS.search(c) for c in f.calls):
            continue
        hit = next((k for k, (file, part, _) in enumerate(ALLOW) if file == f.file and part in f.key), None)
        used.add(hit)
        check("沒有包 tr", hit is not None, f"{f.file}:{f.line} {f.key[:60]!r}")
    for k, row in enumerate(ALLOW):
        check("例外已經用不到，刪掉", k in used, row)
    check("掃得到句子", len(ms.keys(found)) > 900, len(ms.keys(found)))
    for f in sorted((root / "graded_reader").glob("*.py")):
        for line in early(f.read_text(encoding="utf-8")):
            check("最外層用了 tr()，那時候還不知道母語", False, f"{f.name}:{line}")
    for f in sorted([*(root / "web").rglob("*.js"), *(root / "ui").glob("*.js")]):  # tr 忘了 import，跑到那一句才會壞
        if "vendor" in f.parts or f.name == "text.js":
            continue
        s = f.read_text(encoding="utf-8")
        named = {w.strip() for m in re.finditer(r"import \{([^}]*)\} from '[^']*text\.js'", s) for w in m[1].split(",")}
        if re.search(r"(?<![\w$.])tr`", s):
            check("用了 tr 沒有 import", "tr" in named, f.name)
    return found


# (原句, 換成, 值, 要變成)：頁面與小程式兩邊都要一樣
SAME = [
    ("做好 {0}%", "{0}% done", [40], "40% done"),
    ("{0} 的 {1}", "{1} of {0}", ["書", "頁"], "頁 of 書"),
    ("{0} 本", "{0} {0|book|books}", [1], "1 book"),
    ("{0} 本", "{0} {0|book|books}", [2], "2 books"),
    ("{0} 本", "{0} {0|book|books}", [0], "0 books"),
    ("{0} 和 {1}", "{0} and {1}", ["{1}", "$&"], "{1} and $&"),
    ("沒有翻的 {0}", None, ["x"], "沒有翻的 x"),
]


def both(root):
    from graded_reader import text
    node = shutil.which("node")
    for key, to, args, want in SAME:
        words = {key: to} if to else {}
        text.use(words)
        check("小程式填出來的不對", text.tr(key, *args) == want, text.tr(key, *args))
        if node:
            js = (f"globalThis.grText={json.dumps({'words': words})};const {{tr}}=await import({json.dumps((root / 'ui/text.js').as_uri())});"
                  f"const p={json.dumps(re.split(r'[{][0-9][}]', key))};process.stdout.write(tr(p,...{json.dumps(args)}))")
            r = subprocess.run([node, "--input-type=module", "-e", js], capture_output=True, text=True, encoding="utf-8")
            check("頁面填出來的不對", r.stdout == want, r.stdout or r.stderr[:300])
    text.use({})


def pretend(key):
    """假的翻譯：中日韓的字、標點都換掉，{0} 與標籤用的符號留著。"""
    return ms.HAN.sub("x", key)


LETTERS = "vorto longa sed klara kaj facila teksto por provi la larĝon de ĉiu butono ".replace(" ", "")


def longer(key):
    """比中文寬四成的假翻譯：一個中文字換成約 2.7 個字母，有空格可以換行。看版面放不放得下（check_pages.py --lang long）。"""
    def words(m):
        n, out, at = round(len(m[0]) * 2.7) + 1, [], (at0 + sum(map(ord, m[0]))) % len(LETTERS)
        while n > 0:
            size = min(n, 4 + (at + len(out) * 3) % 6)
            size = n if n - size < 2 else size
            out.append((LETTERS * 2)[at:at + size])
            at, n = (at + size) % len(LETTERS), n - size
        return " ".join(out)
    at0 = sum(map(ord, key))
    return ms.HAN.sub(". ", re.sub(r"[\u3400-\u9fff]+", words, key))


def widest():
    """每一句拿自帶的語言裡最寬的那一種，組成一份（check_pages.py --lang widest）：每次推送看這一份，就等於每種語言最擠的地方都看過。
    只用字母的語言；日文的版面跟中文一樣，發布前單獨看。以後多一種語言自動算進來。"""
    wide = {json.loads(p.read_text(encoding="utf-8"))["code"]: json.loads((p.parent / "ui.json").read_text(encoding="utf-8"))
            for p in (ROOT / "packs").glob("*/pack.json") if '"wide": true' in p.read_text(encoding="utf-8")}
    size = lambda s: sum(1.85 if c >= "\u2e80" else 0.6 if c in "iljtfrI.,:;’' " else 1.5 if c in "mwMW" else 1.25 if c.isupper() else 1 for c in s)
    return lambda key: max((d[key] for d in wide.values() if key in d), key=size)


def pretend_pack(folder, how=longer, code="eo"):
    """假的母語包。"""
    import fixtures as fx
    d = fx.part("zh-Hant", "native")
    d.update(code=code, name="Testish", self="Testiŝ", short="Testio", levels={}, wide=True)
    d.pop("tag")
    folder.mkdir(parents=True)
    (folder / "pack.json").write_text(json.dumps(fx.whole(native=d)), encoding="utf-8")
    out, used = {}, set()
    for k in ms.keys(ms.scan()):
        out[k] = how(k)
        for c in "naeosdkrtlubvcgpfh" if how is longer and out[k] in used else "":   # 測試照名稱找按鈕，兩句剛好一樣就按錯。換最後一個字母，不要一直加長：那不是真的會有的長度
            if (new := out[k][:-1] + c if out[k][-1].isalpha() else out[k] + c) not in used:
                out[k] = new
                break
        used.add(out[k])
    (folder / "ui.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


def opened(found, tmp):
    from graded_reader import server as srv, text
    from graded_reader.packs import early
    pretend_pack(tmp / "data/packs/eo", pretend)
    app = srv.App(tmp / "data")
    server = srv.make_server(app, 0)
    srv.serve_in_background(server)
    base = f"http://127.0.0.1:{server.server_port}"

    def get(path):
        try:
            with urllib.request.urlopen(base + path, timeout=10) as r:
                return r.read().decode()
        except urllib.error.HTTPError as e:
            return e.read().decode()
    try:
        check("假的語言包讀得進來", "eo" in app.packs.natives, app.packs.wrong)
        app.settings.update({"setup_done": True})
        raw = (ROOT / "web/index.html").read_text(encoding="utf-8")
        check("母語是繁體中文：頁面檔只多載入 /text.js，字不換", get("/") == raw.replace("<script ", '<script src="/text.js"></script>\n<script ', 1) and "/text.js" not in raw)
        names = json.loads(get("/text.js").split("=", 1)[1].strip().rstrip(";"))["tongues"]
        check("語言的名稱用語言包自己寫的", {k: names.get(k) for k in ("en", "fr", "ja", "zh-Hant", "eo")} == {"en": "English", "fr": "Français", "ja": "日本語", "zh-Hant": "繁體中文", "eo": "Testiŝ"}, names)
        app.settings.update({"native": "eo"})
        text.use(app.packs.words)
        for path in ("/", "/words", "/review", "/setup"):
            page = re.sub(r"<!--.*?-->", "", get(path), flags=re.S)
            shown = re.findall(r">([^<>]*)<", re.sub(r"<(script|style)\b.*?</\1>", "", page, flags=re.S))
            check("頁面檔裡的字沒有換", not [t for t in shown if ms.HAN.search(t)], (path, [t for t in shown if ms.HAN.search(t)][:3]))
            check("頁面的語言、對照表", '<html lang="eo" data-wide>' in page and 0 < page.find("/text.js") < page.find("/web/boot.js"), (path, page[:200]))
        given = json.loads(get("/text.js").split("=", 1)[1].rstrip().rstrip(";"))
        check("對照表", given["lang"] == "eo" and given["native"] == "Testio" and len(given["words"]) == len(ms.keys(found)), (given["lang"], len(given["words"])))
        check("小程式還沒建好就讀得到母語", early(tmp / "data") == app.packs.words and early(tmp / "沒有") == {}, len(early(tmp / "data")))
        wrong = json.loads(get("/api/books/999/state"))
        check("錯誤訊息沒有換", wrong.get("message") and not ms.HAN.search(wrong["message"]), wrong)
    finally:
        text.use({})
        server.shutdown()
        app.close()


LEFT = re.compile("[這說會還沒們對關點讀寫擇顯檔單從]|〔")   # 日文不用的字與括號：漏翻的中文
SLOT = re.compile(r"\{(\w+)(?:\|[^}]*)?\}")


def translated(found):
    """自帶的英文、法文、日文：一句都不能漏，也不能留著已經沒有的。"""
    for code, name in (("en", "英文"), ("fr", "法文"), ("ja", "日文")):
        have = json.loads((ROOT / f"packs/{code}/ui.json").read_text(encoding="utf-8"))
        missing, more = ms.compare(ms.keys(found), have)
        check(f"{name}漏了句子（build/make_strings.py --missing {code}）", not missing, missing[:5])
        check(f"{name}有用不到的句子", not more, more[:5])
        left = [k for k, v in have.items() if (LEFT.search(v) if code == "ja" else ms.HAN.search(v.replace("\u3000", "")))]
        check(f"{name}裡還有中文", not left, left[:5])
        slots = [k for k, v in have.items() if set(SLOT.findall(k)) != set(SLOT.findall(v))]
        check(f"{name}的格子跟原句一樣", not slots, slots[:5])


def run(root=ROOT):
    found = code(root)
    translated(found)
    both(root)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        opened(found, pathlib.Path(t))


# (改哪一檔, 原本, 換成, 應該抓到哪一條)
MUTANTS = [
    ("web/shelf.js", "tr`圖片書`", "tr`圖片書`  /* 對照 */", None),
    ("graded_reader/server.py", "{p.code: p.own for p", "{p.code: p.name for p", "語言的名稱用語言包自己寫的"),
    ("web/shelf.js", "tr`圖片書`", "'圖片書'", "沒有包 tr"),
    ("web/shelf.js", "'aria-description', tr`讀到 ${", "'aria-description', `讀到 ${", "沒有包 tr"),
    ("graded_reader/server.py", 'BadSetting(tr("沒有這種母語。"))', 'BadSetting("沒有這種母語。")', "沒有包 tr"),
    ("graded_reader/text.py", "_words = {}\n", '_words = {}\n\ndef x(a=tr("甲")):\n    pass\n', "最外層用了 tr()"),
    ("web/tips.js", "import { tr } from", "import { tr as other } from", "用了 tr 沒有 import"),
    ("ui/text.js", "=== '1' ? one : many", "=== '1' ? many : one", "頁面填出來的不對"),
    ("graded_reader/text.py", '== "1" else m[3]', '!= "1" else m[3]', "小程式填出來的不對"),
    ("graded_reader/server.py", "html.escape(tr(m[1]))", "html.escape(m[1])", "頁面檔裡的字沒有換"),
    ("graded_reader/server.py", """'<script src="/text.js"></script>\\n<script '""", "'<script '", "頁面的語言、對照表"),
    ("graded_reader/server.py", '"native": native.short, "tongues"', '"native": native.own, "tongues"', "對照表"),
    ("packs/en/ui.json", ' "回收桶":', ' "回收筒":', "英文漏了句子"),
    ("packs/fr/ui.json", ' "回收桶":', ' "回收筒":', "法文漏了句子"),
    ("packs/ja/ui.json", '"ゴミ箱"', '"回收桶裡還沒有東西"', "日文裡還有中文"),
    ("packs/fr/ui.json", '"{0}\u00a0: rangées par page"', '"{1}\u00a0: rangées par page"', "法文的格子跟原句一樣"),
    ("web/index.html", "</main>", "</main><p>忘了</p>", None),
]


def mutate():
    missed = 0
    for file, old, new, want in MUTANTS:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            home = pathlib.Path(t) / "r"
            for d in ("graded_reader", "packs", "ui", "tests", "build", "web", "model-test"):
                shutil.copytree(ROOT / d, home / d, ignore=shutil.ignore_patterns("__pycache__", "vendor", "fonts", "out", "work"))
            p = home / file
            s = p.read_text(encoding="utf-8")
            if s.count(old) != 1:
                print("反證的原文對不上：", file, old)
                missed += 1
                continue
            p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, str(home / "tests/check_strings.py")], env={**os.environ, "PYTHONIOENCODING": "utf-8"}, capture_output=True, text=True, encoding="utf-8", timeout=100)
        hit = r.returncode == 0 if want is None else any(x.startswith("FAIL " + want) for x in r.stdout.splitlines())
        missed += not hit
        print("反證", "抓到" if hit else "沒抓到", want or "什麼都沒改壞", old[:50].strip(), "" if hit else (r.stdout + r.stderr)[-600:], flush=True)
    return missed


if __name__ == "__main__":
    run()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD) or ("--mutants" in sys.argv and bool(mutate())))
