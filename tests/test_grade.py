"""原文分級：算法、哪些不算、背景慢慢算、畫面。
python3 tests/test_grade.py [引擎…] [--shots 資料夾] [--texts 資料夾（一個 .txt 一本，印出分數，調界線用）]"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import packs, ranks  # noqa: E402
from graded_reader import grade  # noqa: E402
from graded_reader.dictionary import Dictionary  # noqa: E402
from graded_reader.packs import EN  # noqa: E402
from graded_reader.paths import dict_path  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402

EASY = "The old man went to the house. He was very tired and he wanted to sleep. A small dog sat near the door. The man gave it some food and water. "
HARD = ("Notwithstanding the indefatigable perseverance of the harpooneers, whose countenances betokened an unutterable melancholy, the forecastle resounded with blasphemous "
        "imprecations, and the inscrutable captain, leaning against the bulwarks, contemplated the phosphorescent immensity with an implacable and monomaniacal vindictiveness. ")


def until(fn, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


JA_EASY, JA_HARD = "私は毎日学校へ行きます。友だちと一緒に本を読みます。今日はとても暑いです。", ("下人は、守宮のように足音をぬすんで、やっと急な梯子を、一番上の段まで這うようにして上りつめた。そうして体を出来るだけ平にしながら、頸を出来るだけ前へ出して、"
    "恐る恐る楼の内を覗いて見た。見ると、楼の内には、噂に聞いた通り、幾つかの死骸が無造作に棄ててあるが、火の光の及ぶ範囲が思ったより狭いので数は幾つともわからない。")
ZH_EASY, ZH_HARD = "我每天去上學。今天天氣很好。他有一隻小狗。我們一起吃飯。媽媽在家裡等我。", ("曲曲折折的荷塘上面，彌望的是田田的葉子。葉子出水很高，像亭亭的舞女的裙。層層的葉子中間，零星地點綴著些白花，有裊娜地開著的，有羞澀地打著朵兒的，"
    "正如一粒粒的明珠，又如碧天裡的星星，又如剛出浴的美人。葉子底下是脈脈的流水，遮住了，不能見一些顏色，而葉子卻更見風致了。")
FR_EASY, FR_HARD = "Je vais à l’école tous les jours. Il fait beau. J’ai un petit chien et il mange bien. ", ("Emma, nonchalamment accoudée au balustre vermoulu, contemplait l’enchevêtrement des frondaisons crépusculaires, "
    "cependant que les effluves capiteux des tubéreuses, mêlés aux exhalaisons fangeuses de l’étang, l’alanguissaient d’une mélancolie voluptueuse et l’inclinaient aux songeries chimériques. ")


def others():
    """英文以外的：詞頻在語言包的 common.txt。"""
    own = lambda code: packs.own("book", code)
    for code, easy, hard in (("fr", FR_EASY, FR_HARD), ("ja", JA_EASY, JA_HARD), ("zh-Hant", ZH_EASY, ZH_HARD)):
        b = own(code)
        got = [grade.level(grade.score([t] * 60, b.freq, b), b) for t in (easy, hard)]
        check(f"{code}：簡單的是最低那一級，難的是最高那一級", got == [b.levels[0], b.levels[-1]], (got, [grade.score([t] * 60, b.freq, b) for t in (easy, hard)]))
        check(f"{code}：每一級的界線由小到大，都在詞頻表裡", list(b.ranks.values()) == sorted(b.ranks.values()) and max(b.ranks.values()) < len(b.freq.at) <= ranks.MOST, b.ranks)
    cut = lambda code, t: "／".join(own(code).freq.words(t))
    check("中文照詞頻表斷詞", cut("zh-Hant", "他們的房子很小，因為木頭要用馬車運過來。") == "他們／的／房子／很小／因為／木頭／要／用／馬車／運／過來", cut("zh-Hant", "他們的房子很小，因為木頭要用馬車運過來。"))
    check("日文照詞頻表斷詞，連續的片假名是一個詞", cut("ja", "桃太郎はヴェルサイラムへ行って、雨を待っていた。").count("ヴェルサイラム／") == 1 and "／雨／を／" in cut("ja", "桃太郎はヴェルサイラムへ行って、雨を待っていた。"), cut("ja", "桃太郎はヴェルサイラムへ行って、雨を待っていた。"))
    fr = own("fr").freq
    check("法文黏在前面的去掉再查", fr("l’homme") == fr("homme") and fr("qu'il") == fr("il") and fr("xyzzyx") is None, (fr("l’homme"), fr("homme")))
    long = "".join(chr(0x4e00 + i * 7 % 9000) for i in range(20_000))
    begin = time.time()
    check("一大串沒有標點的也不會卡住", len("".join(own("zh-Hant").freq.words(long))) == len(long) and time.time() - begin < 3, time.time() - begin)
    for name, raw in (("太少", b"a\nb"), ("太長的一行", b"\n".join(b"w%d" % i for i in range(6000)) + b"\n" + b"x" * 50), ("不是 UTF-8", b"\xff\xfe\x00")):
        try:
            packs._common(raw)
            check(f"寫壞的詞頻表：{name}", False)
        except packs.BadPack as e:
            check(f"寫壞的詞頻表：{name}", "common.txt" in str(e), str(e))


def units():
    d = Dictionary(dict_path())
    rate = lambda t: grade.level(grade.score([t], d.rank, EN), EN)
    check("簡單的短句是 A2", rate(EASY * 40) == "A2", grade.score([EASY * 40], d.rank, EN))
    check("又長又難是 C1", rate(HARD * 40) == "C1", grade.score([HARD * 40], d.rank, EN))
    check("公版小說的段落是 B2 以上", rate(" ".join(fx.ENGLISH) * 6) in ("B2", "C1"), grade.score([" ".join(fx.ENGLISH) * 6], d.rank, EN))
    names = "Then Raskolnikov met Porfiry and Svidrigailov there. "
    check("人名地名不算難字", abs(grade.score([(EASY + names) * 40], d.rank, EN) - grade.score([(EASY + "Then he met him and his friend there. ") * 40], d.rank, EN)) < 0.15, (grade.score([(EASY + names) * 40], d.rank, EN), grade.score([EASY * 40], d.rank, EN)))
    check("太短的不寫", rate(EASY) is None)
    check("四級的界線", [grade.level(x, EN) for x in (0.39, 0.4, 0.737, 1.69, 1.7, 2.39, 2.4, None)] == ["A2", "B1", "B1", "B1", "B2", "B2", "C1", None])
    check("刻度表的落點：每一級 1 格、交界是整數、不會標進隔壁那一級", [grade.place(x, EN) and grade.place(x, EN)["at"] for x in (-9, 0.4, 1.05, 1.6999, 1.7, 2.4, 9, None)] == [0, 1, 1.5, 1.99, 2, 3, 3.99, None], [grade.place(x, EN) for x in (-9, 0.4, 1.05, 1.6999, 1.7, 2.4, 9)])
    others()
    if "--texts" in sys.argv:
        for f in sorted(pathlib.Path(sys.argv[sys.argv.index("--texts") + 1]).glob("*.txt")):
            s = grade.score([" ".join(p.split()) for p in f.read_text(encoding="utf-8", errors="replace").split("\n\n")], d.rank, EN)
            print(f"     {f.stem}  {s}  {grade.level(s, EN)}")
    d.close()


def steps(c):
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    lib = c.tmp / "epubs"
    lib.mkdir()
    fx.epub(lib / "easy.epub", title="Easy", chapters=[EASY * 40])
    fx.epub(lib / "hard.epub", title="Hard", lang="", chapters=[HARD * 40])
    fx.epub(lib / "french.epub", title="French", lang="fr", chapters=[fx.FRENCH * 10])
    fx.epub(lib / "quiet.epub", title="French too", lang="", chapters=[fx.FRENCH * 10])
    app.settings.update({"folder_path": str(lib), "shelf_lang": ""})
    mine = c.add(fx.epub(c.tmp / "own.epub", title="Own", chapters=[EASY * 40]))
    grade_of = "(sel) => document.querySelector(sel)?.querySelector('.gr-scale')?.getAttribute('aria-label')"
    app.grades.rest = 0
    pg.goto(c.base + "/")
    says = lambda title, want: c.until(f"[...document.querySelectorAll('.gr-book')].some((e) => e.querySelector('.gr-name').textContent === {json.dumps(title)} && (e.querySelector('.gr-scale')?.getAttribute('aria-label') ?? '').startsWith({json.dumps(want)}) && !!e.querySelector('.gr-scale') === {json.dumps(bool(want))})", 10)
    ok("書架上的書：算好自己出現", says("Own", "原文約 A2"), js(grade_of, f"[data-book='{mine}']"))
    ok("全部書籍也標", says("Easy", "原文約 A2") and says("Hard", "原文約 C1"))
    c.rest(300)
    ok("別的語言也標（標了語言、沒標語言都看得出來）", says("French", "原文約 A2") and says("French too", "原文約 A2"))
    ok("寫明是估計", "估計" in js("document.querySelector('.gr-scale').title"))
    look = js("""() => [...document.querySelectorAll('.gr-book')].filter((e) => e.querySelector('.gr-scale')).map((e) => { const s = e.querySelector('.gr-scale'), t = s.querySelector('i').getBoundingClientRect(), on = s.querySelector('[data-on]').getBoundingClientRect(), all = s.getBoundingClientRect(), x = t.left + t.width / 2;
      return { in: x >= on.left - 1.5 && x <= on.right + 1.5, names: [...s.querySelectorAll('span')].map((n) => n.textContent).join(), fits: t.left >= all.left - 6 && t.right <= all.right + 6 && t.bottom <= on.top + 1 }; })""")
    ok("三角形的尖角落在亮的那一段上方", look and all(x["in"] and x["fits"] and x["names"] == "A2,B1,B2,C1" for x in look), look)
    ok("沒有刻度表的書一樣高", js("new Set([...document.querySelectorAll('.gr-facts')].map((e) => e.offsetHeight)).size") == 1)
    c.shot("1_grade")
    looked, real = [], grade.sample
    grade.sample = lambda path, *more: looked.append(pathlib.Path(path).name) or real(path, *more)
    again = grade.Grades(app.db, app.books, app.dict, app.hub)
    again.rest = 0
    again._round()
    ok("算過的不重算", looked == [], looked)
    time.sleep(0.02)
    fx.epub(lib / "easy.epub", title="Easy", chapters=[HARD * 41])
    os.utime(lib / "easy.epub", (time.time() + 5, time.time() + 5))
    app.books.folder._done_at = 1e-9
    again._round()
    ok("檔案換過的重算", looked == ["easy.epub"], looked)
    n = len(looked)
    app.books.set_state(mine, {"lang": "fr"})
    ok("改成別的語言：以前算的不算數", app.books.grade_of(app.books.get(mine)) is None or app.books.grade_of(app.books.get(mine))["at"] >= 0)
    again._round()
    app.books.set_state(mine, {"lang": None})
    again._round()
    ok("改回來又對了", len(looked) >= n + 1 and again.of(f"b{mine}", "en")["level"] == "A2", looked[n:])
    grade.sample = real
    app.grades._have.update(again._have)
    pg.reload()
    ok("重新整理還在", says("Own", "原文約 A2") and says("Easy", "原文約 C1"))


def plain(c):
    """原文已經夠簡單的書不自動改寫，只翻譯；要強行改寫就自己打開那一級。"""
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    a = next(b["id"] for b in app.books.shelf() if b["title"] == "Own")
    d = lambda: app.prep.status()["detail"].get(a, {})
    level = lambda v: [app.books.set_state(b["id"], {"level": v}) for b in app.books.shelf() if b["pack"]]  # 加入書架時記好的那一級
    kinds = lambda want: until(lambda: d().get("kinds") == want, 6)
    app.settings.update({"mode": "compare", "compare_left": "simple", "compare_right": "zh"})
    level("A2")
    app.prep.changed()
    ok("一樣的難度：只做中文", kinds(["ZH"]) and d()["plain"], d())
    level("B2")
    app.prep.changed()
    ok("原文比想看的還簡單：也只做中文", until(lambda: d()["level"] == "B2", 6) and kinds(["ZH"]), d())
    app.settings.update({"levels": {"en": "B2"}})
    hard = c.add(fx.epub(c.tmp / "own2.epub", title="Own hard", chapters=[HARD * 40]))
    app.grades.changed()
    app.prep.changed()
    ok("原文比較難的照樣改寫", until(lambda: (app.prep.status()["detail"].get(hard) or {}).get("grade") == "C1", 15) and app.prep.status()["detail"][hard]["kinds"] == ["B2", "ZH"], app.prep.status()["detail"].get(hard))
    app.settings.update({"mode": "rewrite", "compare_right": "original"})
    level("A2")
    app.prep.changed()
    ok("只看改寫的人：這本什麼都不用做", kinds([]), d())
    pg.goto(c.base + "/")
    card = f"[data-book='{a}']"
    seen = lambda: js(fx.CARD, a)
    c.until(f"document.querySelector(\"{card} .gr-rung\")", 5)
    head = lambda: js("(s) => document.querySelector(s).innerText.replace(/\\s+/g, ' ').trim()", f"{card} .gr-ready .gr-row")
    ok("書架：那一級亮綠燈寫原文，圈起來的就是它", until(lambda: seen()["rows"][0] == ["ok", "A2", "原文"] and seen()["on"] == "原文" and head() == "不用改寫", 5), (seen(), head()))
    ok("〔開始〕停用，寫原因", "不用改寫" in pg.locator(f"{card} .gr-trio-go").first.get_attribute("title"))
    r = pg.request.put(f"{c.base}/api/books/{a}/prep", data=json.dumps({"run": True}), headers={"Origin": c.base, "Content-Type": "application/json"})
    ok("從別的地方按開始也不會改寫", r.status == 400 and d()["kinds"] == [], r.status)
    c.shot("2_plain")
    c.open(a)
    ok("打開直接看原文，不存成選過的", js("F.mode") == "original" and app.settings.get("mode") == "rewrite" and "view" not in app.books.state(a), (js("F.mode"), app.books.state(a)))
    pg.mouse.move(400, 3)
    c.rest(350)
    pg.locator(".read-pages [data-side=one]").click()
    cell = pg.locator(".read-menu .gr-seg").first.locator("button.gr-seg-at")
    ok("選單：三角形標在原文那一級，現在選的是第一格原文", cell.all_inner_texts() == [js("F.grade.level")] and pg.locator(".read-menu [aria-pressed=true]").inner_text() == "原文", (cell.all_inner_texts(), js("F.grade")))
    pg.keyboard.press("Escape")
    ok("說一聲為什麼", c.until("[...document.querySelectorAll('.gr')].some((e) => e.textContent.includes('原文大約是 A2'))", 3))
    app.settings.update({"mode": "zh"})
    c.open(a)
    ok("看中文的人照樣看中文", js("F.mode") == "zh", js("F.mode"))
    app.settings.update({"mode": "compare", "compare_right": "zh"})
    c.open(a)
    ok("對照：改寫那一頁放原文", js("[F.mode, F.settings.compare_left, F.settings.compare_right].join()") == "compare,original,zh", js("F.mode"))
    js("F.toggleCompare()")
    ok("離開對照：單頁也是原文，平常的模式沒有被改掉", js("F.mode") == "original" and until(lambda: app.settings.get("mode") == "rewrite", 3), (js("F.mode"), app.settings.get("mode")))
    app.books.set_state(a, {"view": None})
    app.settings.update({"mode": "rewrite", "compare_right": "original"})
    app.prep.changed()
    kinds([])
    pg.goto(c.base + "/")
    pg.locator(f"{card} .gr-trio-set").click()
    top = pg.locator("dialog").last
    top.locator(".gr-own:visible").wait_for()
    ok("對話框：標出那一級，寫明還是可以打開", top.locator(".gr-own:visible").count() == 1 and "原文大約就是 A2，通常不用改寫" in top.inner_text() and "原文大約是 A2，不用改寫" in top.inner_text(), top.inner_text())
    c.shot("3_dialog")
    top.get_by_role("switch", name="改寫 A2", exact=True).click()
    ok("自己打開：真的改寫", kinds(["A2"]) and d()["mode"] == "pick", d())
    pg.keyboard.press("Escape")
    ok("書架：那一級換成改寫的進度，原文自己一格", until(lambda: [x[1:] for x in seen()["rows"][:2]] == [["原文", ""], ["A2", "0%"]] and seen()["on"] == "A2", 5), seen())
    c.shot("4_forced")
    c.open(a)
    ok("要改寫的書打開就是改寫", js("F.mode") == "rewrite", js("F.mode"))
    app.prep.choose(a, "auto", [])
    pg.goto(c.base + "/")
    until(lambda: (seen()["rows"] or [["", "", ""]])[0][2] == "原文", 5)
    fx.rung(pg, a, "B1")
    ok("書架上指定難度：照他選的打開", until(lambda: app.books.state(a).get("view") == "rewrite" and app.books.state(a)["level"] == "B1", 3) and seen()["on"] == "B1", seen())
    c.open(a)
    ok("打開是改寫", js("[F.level, F.mode].join()") == "B1,rewrite", js("F.mode"))


# (檔案, 原文, 改壞, 應該抓到的檢查)；第一條沒有改壞
MUTANTS = [
    ("graded_reader/grade.py", "import json\n", "import json  # 對照\n", None),
    ("graded_reader/prep.py", 'levels.index(book["grade"]) <= levels.index(book["level"])', 'levels.index(book["grade"]) == levels.index(book["level"])', "還簡單：也只做中文"),
    ("graded_reader/prep.py", "if self.plain(book) or book[\"view\"] == \"original\":", "if book[\"view\"] == \"original\":", "一樣的難度：只做中文"),
    ("graded_reader/prep.py", "            if self.plain(b):\n                raise BadChoice(enough)\n", "", "從別的地方按開始"),
    ("web/plain.js", "!view && enough", "enough", "照他選的打開"),
    ("web/plain.js", " && !forced(choice, level)", "", "要改寫的書打開就是改寫"),
    ("web/read.js", "const plain = rewritten && ", "const plain = ", "照樣看中文"),
    ("web/reader/flow.js", "this.setMode(this.other, this.alone);", "this.setMode(this.other);", "離開對照"),
    ("web/ready.js", "i === at && !x.want && !x.percent", "false", "亮綠燈寫原文"),
    ("web/ready.js", "i === at && !x.want && !x.percent", "i === at", "原文自己一格"),
]


def mutate():
    missed, only = 0, os.environ.get("ONLY", "")
    for file, old, new, label in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split("@"))]):
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, home, ignore=shutil.ignore_patterns(".git", "__pycache__", "web-old"))
            p = home / file
            code = p.read_text(encoding="utf-8")
            assert code.count(old) == 1, old
            p.write_text(code.replace(old, new), encoding="utf-8")
            out = subprocess.run([sys.executable, str(home / "tests" / "test_grade.py"), ENGINES[0]], capture_output=True, text=True, encoding="utf-8").stdout
        fails = [x for x in out.splitlines() if x.startswith("FAIL")]
        hit = any(label in x for x in fails) if label else "全部通過" in out
        caught.mark((file, old, new, label), hit)
        missed += not hit
        print("反證", "抓到" if hit else "沒抓到", old[:60], "" if hit else fails[:3] or out[-200:], flush=True)
    return missed


if __name__ == "__main__":
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    units()
    with sync_playwright() as pw:
        for name in ENGINES:
            begin = time.time()
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                c = Case(pw, name, pathlib.Path(t))
                try:
                    steps(c)
                    plain(c)
                    c.ok("沒有錯誤訊息", not c.errs, c.errs[:4])
                except Exception as e:  # noqa: BLE001
                    c.shot("stopped")
                    check(f"{name} 測試中斷", False, str(e))
                finally:
                    c.close()
            print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    if "--mutants" in sys.argv and not BAD:
        sys.exit(bool(mutate()))
    sys.exit(bool(BAD))
