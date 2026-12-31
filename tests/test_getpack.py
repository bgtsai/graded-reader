"""安裝別人做的語言包：先看再裝、寫錯的不能裝、zip 裡的怪東西、只准 GitHub、移除與復原；〔設定〕的語言那一段、換母語。
python3 tests/test_getpack.py [引擎…]（--no-pages 只測後端）[--shots 資料夾]；--mutants 逐條改壞，只用第一種引擎。不會連到外面。"""
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT, HERE = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1]), pathlib.Path(__file__).parent
sys.path[:0] = [str(ROOT), str(HERE)]
import caught
import fixtures as fx  # noqa: E402
from graded_reader import getpack, packs, quotes, server as srv  # noqa: E402
from graded_reader.getpack import BadZip  # noqa: E402
from test_flow import BAD, ENGINES, Case, check  # noqa: E402


def pack(kind="book", code="de", old=False, **more):
    """old＝以前的格式（一種語言分成兩個包）。"""
    d = fx.part("fr" if kind == "book" else "en", kind)
    d.pop("say", None)
    d.pop("tested", None)
    d.update(code=code, name="German", self="Deutsch", **more)
    return json.dumps({"format": 1, "kind": kind, **d} if old else fx.whole(**{kind: d}))


COMMON = "\n".join(f"wort{n}" for n in range(6000))      # 分級資料：有 book 的包一定要附


def zipped(files, bare=False):
    """有 book 的包自己補上分級資料；bare＝不補。"""
    if not bare:
        files = {**{k.replace("pack.json", "common.txt"): COMMON for k, v in files.items() if k.endswith("pack.json") and isinstance(v, str) and '"rewrite"' in v}, **files}
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return b.getvalue()


def refused(name, fn, word):
    try:
        check(name, False, fn())
    except Exception as e:  # noqa: BLE001
        check(name, isinstance(e, BadZip) and word in str(e), repr(e))


def backend(tmp):
    app = srv.App(tmp / "data")
    g, folder = app.get_pack, tmp / "data/packs"
    try:
        # 網址
        ok = lambda u: getpack.address(u)
        check("整個 repo", ok("https://github.com/a/b-c") == ("https://codeload.github.com/a/b-c/zip/HEAD", ""), ok("https://github.com/a/b-c"))
        check("裡面的資料夾", ok("https://github.com/a/b/tree/main/packs/book/de") == ("https://codeload.github.com/a/b/zip/main", "packs/book/de"))
        check("網址後面多的字", ok(" https://github.com/a/b.git ") == ok("https://github.com/a/b/") == ok("https://github.com/a/b?tab=readme#x") == ("https://codeload.github.com/a/b/zip/HEAD", ""))
        for u in ("http://github.com/a/b", "https://evil.com/a/b", "https://github.com.evil.com/a/b", "https://github.com/a", "file:///etc/passwd", "https://github.com@evil.com/a/b", "https://127.0.0.1/a/b"):
            refused(f"不收 {u}", lambda u=u: ok(u), "GitHub")
        jump = getpack._Stay()
        refused("轉到別的網站就停", lambda: jump.redirect_request(None, None, 302, "", {}, "http://127.0.0.1/x"), "別的網站")

        # zip
        repo = zipped({"r-main/README.md": "x", "r-main/packs/de/pack.json": pack(), "r-main/packs/ko/pack.json": pack("native", "ko", short="한국어"), "r-main/packs/ko/ui.json": json.dumps({"設定": "설정"})})
        check("整包裡找得到兩個", [f for f, _ in getpack.found(repo)] == ["r-main/packs/de", "r-main/packs/ko"])
        check("只要那個資料夾的", [f for f, _ in getpack.found(repo, "packs/de")] == ["r-main/packs/de"])
        refused("資料夾名稱只對到一半不算", lambda: getpack.found(repo, "packs/d"), "沒有語言包")
        refused("不是 zip", lambda: getpack.found(b"hello"), "zip")
        refused("裡面沒有", lambda: getpack.found(zipped({"a.txt": "x"})), "沒有語言包")
        refused("解開會很大的", lambda: getpack.found(zipped({"pack.json": b" " * (packs.FILE_MAX + 1)})), "太大")
        refused("太多個", lambda: getpack.found(zipped({f"p{n}/pack.json": pack() for n in range(getpack.PACKS_MAX + 1)})), "一次最多")

        # 分級資料
        why = lambda files: g.look(getpack.found(zipped(files, bare=True)), "x")["packs"][0].get("wrong", "")
        check("沒有分級資料的不給裝，講得出缺什麼", "common.txt" in why({"pack.json": pack()}) and "common.txt" in why({"pack.json": pack(grade={}), "common.txt": COMMON}) + "common.txt", why({"pack.json": pack()}))
        check("分級資料太少、寫壞的也不給裝", "common.txt" in why({"pack.json": pack(), "common.txt": "ein\nzwei"}) and "UTF-8" in why({"pack.json": pack(), "common.txt": "ä".encode("latin-1") * 9}))
        check("只有母語的包不用附", not why({"pack.json": pack("native", "ko")}))

        # 先看，不裝
        seen = g.look(getpack.found(repo), "https://github.com/a/b")
        check("看得到是什麼", [(bool(p["levels"]), p["native"], p["code"], p["built"], p["have"]) for p in seen["packs"]] == [(True, False, "de", False, False), (False, True, "ko", False, False)] and seen["packs"][1]["words"] == 1, seen)
        check("看的時候還沒裝", not folder.exists() and "de" not in app.packs.books)
        g.install(seen["ticket"])
        srv.packs_changed(app)
        check("裝好就能用", app.packs.books["de"].own == "Deutsch" and app.packs.natives["ko"].words == {"設定": "설정"}, app.packs.wrong)
        check("記得從哪裡來", app.packs.mine == {"de": "https://github.com/a/b", "ko": "https://github.com/a/b"}, app.packs.mine)
        check("沒翻的用英文", (app.settings.update({"native": "ko"}), app.packs.words["設定"], app.packs.words["書架"])[1:] == ("설정", "Shelf"))
        app.settings.update({"native": "zh-Hant"})
        srv.packs_changed(app)
        refused("同一張票不能用兩次", lambda: g.install(seen["ticket"]), "過期")

        # 怪的檔名、多的檔案都不會寫出去
        bad = zipped({"../../evil/pack.json": pack(code="nl"), "x/run.exe": "MZ", "x/pack.json": pack(code="pl"), "x/../../out.txt": "x"})
        g.install(g.look(getpack.found(bad), "z.zip")["ticket"])
        left = sorted(str(p.relative_to(tmp)).replace("\\", "/") for p in tmp.rglob("*") if p.is_file() and "packs" in p.parts)
        check("只寫認得的檔，只寫在自己的資料夾", all(x.startswith("data/packs/") and x.rsplit("/", 1)[1] in ("pack.json", "ui.json", "common.txt", "from.json") for x in left) and not (tmp.parent / "evil").exists(), left)

        # 寫錯的
        d = g.look(getpack.found(zipped({"a/pack.json": '{"format": 1', "b/pack.json": pack(code="sv"), "c/pack.json": pack(code="sv")})), "z")
        check("寫錯的講得出原因，好的照樣能裝", ["wrong" in p for p in d["packs"]] == [True, False, True] and "第 1 行" in d["packs"][0]["wrong"], d["packs"])
        check("裝的只有好的", g.install(d["ticket"]) == ["sv"])
        two = g.look(getpack.found(zipped({"r/book/nb/pack.json": pack(code="nb", old=True), "r/native/nb/pack.json": pack("native", "nb", old=True), "r/native/nb/ui.json": json.dumps({"設定": "X"})})), "old")
        check("以前的格式：同一種語言的兩個合成一個", [(p["code"], bool(p["levels"]), p["native"], p["words"]) for p in two["packs"]] == [("nb", True, True, 1)], two["packs"])

        # 換新、移除、復原
        g.install(g.look(getpack.found(zipped({"pack.json": pack(by="me")})), "v2")["ticket"])
        srv.packs_changed(app)
        check("換成新的", app.packs.books["de"].by == "me" and app.packs.mine["de"] == "v2")
        d = g.look(getpack.found(zipped({"pack.json": pack(code="fr", tested="ok with X")})), "mine")
        check("跟自帶的一樣會說", d["packs"][0]["built"] and d["packs"][0]["tested"] == "ok with X")
        g.install(d["ticket"])
        srv.packs_changed(app)
        check("用裝的這一個", app.packs.books["fr"].own == "Deutsch")
        g.remove("fr")
        srv.packs_changed(app)
        check("移除就變回自帶的", app.packs.books["fr"].own == "Français")
        g.restore("fr")
        srv.packs_changed(app)
        check("復原", app.packs.books["fr"].own == "Deutsch" and app.packs.mine["fr"] == "mine")
        refused("已經裝著就不蓋掉", lambda: (g.remove("de"), g.install(g.look(getpack.found(zipped({"pack.json": pack()})), "v3")["ticket"]), g.restore("de")), "已經裝著")
        refused("自帶的不能移除", lambda: g.remove("en"), "不是你裝的")
        os.utime(tmp / "data/packs-removed/de", (time.time() - 31 * 86400,) * 2)
        g.remove("sv")
        check("過了 30 天才真的刪", not (tmp / "data/packs-removed/de").exists() and (tmp / "data/packs-removed/sv").exists())
        app.settings.update({"native": "ko"})
        g.remove("ko")
        srv.packs_changed(app)
        check("正在用的母語被移除：回到繁體中文", app.packs.native.code == "zh-Hant" and app.packs.words == {})
        # 直的引號緊接在另一個引號後面
        check("直的引號一層包一層", [w for _, _, w in quotes.marks("\"'Hello,' he said.\"", packs.EN.quotes)] == [1, 1, -1, -1], quotes.marks("\"'Hello,' he said.\"", packs.EN.quotes))
    finally:
        app.close()


def pages(c):
    pg, ok, app = c.pg, c.ok, c.app
    box = pg.locator("dialog[open]")

    def settings():
        pg.goto(c.base + "/")
        pg.locator(".s-head").get_by_role("button", name="Settings" if app.settings.get("native") == "en" else "設定", exact=True).click()
        pg.locator(".gr-sides-item[data-at=language]").click()   # 打開時先看到的是通用設定
        pg.locator("#s-pack").wait_for()
        c.rest(400)
    settings()
    ok("沒貼網址不能看", box.get_by_role("button", name="看看", exact=True).get_attribute("aria-disabled") == "true")
    z = c.tmp / "mine.zip"
    z.write_bytes(zipped({"a/pack.json": pack(by="<b>me</b>"), "b/pack.json": "{", "k/pack.json": pack("native", "ko")}))
    pg.locator("#s-pack-file").set_input_files(str(z))
    box.get_by_role("button", name="安裝", exact=True).wait_for()
    c.rest(300)
    text = box.locator(".gr-inset").filter(has_text="來源").inner_text()
    ok("先看：來源、是什麼、誰做的、寫錯的", "mine.zip" in text and "A2 B1 B2 C1" in text and "<b>me</b>" in text and "不能裝" in text and "還沒有人試過" in text, text)
    ok("還沒按就沒裝", "de" not in app.packs.books)
    c.shot("1_look")
    box.get_by_role("button", name="安裝", exact=True).click()
    ok("裝好出現在清單", c.until("[...document.querySelectorAll('dialog .gr-tell')].some((e) => /Deutsch/.test(e.textContent) && /mine.zip/.test(e.textContent))", 5) and "de" in app.packs.books)
    c.shot("2_done")
    box.get_by_role("button", name="移除 Deutsch", exact=True).first.click()
    box.get_by_role("button", name="復原", exact=True).click()
    c.rest(600)
    ok("移除、復原", "de" in app.packs.books, list(app.packs.books))
    pg.locator("#s-pack").fill("https://example.com/x")
    pg.keyboard.press("Enter")
    ok("不是 GitHub 的網址：講得出來", c.until("/GitHub 的網址/.test(document.querySelector('dialog .gr-sides-pane:not([hidden]) [role=status].gr-is-bad')?.textContent)", 5))

    # 換母語
    with pg.expect_navigation():
        box.get_by_role("combobox", name="我的語言").select_option("en")
    c.until("document.querySelector('.s-head')", 5)
    c.rest(500)
    ok("換成英文：整頁都是英文", pg.locator("h1").inner_text() == "Shelf" and app.settings.get("native") == "en", pg.locator("h1").inner_text())
    settings()
    c.shot("3_english")
    with pg.expect_navigation():
        box.get_by_role("combobox", name="My language").select_option("zh-Hant")
    c.rest(500)
    ok("換回來", pg.locator("h1").inner_text() == "書架")
    pg.goto(c.base + "/setup")
    pick = pg.get_by_role("combobox", name="我的語言")
    pick.wait_for()
    with pg.expect_navigation():
        pick.select_option("en")
    c.rest(600)
    pg.get_by_role("button", name="Next", exact=True).click()   # PC 先問這台怎麼用
    ok("第一次使用就能換", "Step 1 of 4" in pg.locator("#app").inner_text(), pg.locator("#app").inner_text()[:80])
    app.settings.update({"native": "zh-Hant"})


# (檔案, 原文, 改壞, 應該抓到的檢查)；第一條沒有改壞
MUTANTS = [
    ("graded_reader/getpack.py", "import io\n", "import io  # 對照\n", None),
    ("graded_reader/getpack.py", "if u.scheme != \"https\" or u.hostname not in HOSTS:", "if False:", "轉到別的網站"),
    ("graded_reader/getpack.py", 'NAMES = {"pack.json"', 'NAMES = {"run.exe": 99, "pack.json"', "只寫認得的檔"),
    ("graded_reader/getpack.py", "inside == path or inside.startswith(path + \"/\")", "inside.startswith(path)", "只對到一半"),
    ("graded_reader/getpack.py", "            if i.file_size > NAMES[name]:", "            if False:", "解開會很大"),
    ("graded_reader/getpack.py", "self._look.pop(ticket, (None, \"\"))", "self._look.get(ticket, (None, \"\"))", "同一張票"),
    ("graded_reader/getpack.py", "        if to.exists():\n", "        if False:\n", "已經裝著"),
    ("graded_reader/getpack.py", "        os.utime(old)\n", "        os.utime(old, (0, 0))\n", "已經裝著就不蓋掉"),
    ("graded_reader/quotes.py", "or before in quotes.openers", "", "一層包一層"),
    ("web/packs.js", "location.reload()).catch", "{}).catch", "測試中斷"),
]


def mutate():
    missed, only = 0, os.environ.get("ONLY", "")
    for file, old, new, label in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split("|")) or m[3] is None]):
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, home, ignore=shutil.ignore_patterns(".git", "__pycache__", "web-old"))
            p = home / file
            s = p.read_text(encoding="utf-8")
            assert s.count(old) == 1, old
            p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, str(home / "tests/test_getpack.py"), "chromium", *([] if file.startswith("web") else ["--no-pages"])], env={**os.environ, "PYTHONIOENCODING": "utf-8"}, capture_output=True, text=True, encoding="utf-8", timeout=240)
            text = r.stdout + r.stderr
            good = r.returncode == 0 if label is None else any(label in x for x in text.splitlines() if "FAIL" in x)
            caught.mark((file, old, new, label), good)
            missed += not good
            print(("抓到 " if label and good else "ok " if good else "沒抓到 ") + old.strip()[:60], flush=True)
            if not good:
                print(text[-900:])
            if label is None and not good:
                return 1
    return missed


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        sys.exit(bool(mutate()))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        backend(pathlib.Path(t))
    if "--no-pages" not in sys.argv:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            for name in ENGINES:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                    c = Case(pw, name, pathlib.Path(t))
                    try:
                        pages(c)
                    except Exception as e:  # noqa: BLE001 — 前面找到的問題要印得出來
                        c.shot("stopped")
                        c.ok("測試中斷", False, f"{type(e).__name__}: {str(e)[:500]}")
                    c.ok("沒有錯誤", not [e for e in c.errs if "calibre/books" not in e and "400" not in e], c.errs[:3])
                    c.close()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
