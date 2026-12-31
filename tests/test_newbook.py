"""另存成 EPUB：斜體等標籤對回去、註腳與圖片留著、沒做好的放原文、其他檔案不動、對話框。
python3 tests/test_newbook.py [引擎…] [--shots 資料夾] [--mutants（ONLY="程式片段" 只跑幾個）] [--books 解開的 EPUB 資料夾…]"""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import export, newbook as nb, paras, segment  # noqa: E402
from graded_reader.packs import EN, PAIR  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402

HEAD = '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head><body>'


def one(body, out, kind="B1", head=HEAD):
    """一段的書 → 換好之後 <body> 裡的東西。"""
    raw = (head + body + "</body></html>").encode()
    texts = paras.paragraphs(raw)
    try:
        got = nb.page(raw, kind, {segment.key_of(t, EN): o for t, o in zip(texts, out)}.get, PAIR)
    except Exception as e:  # noqa: BLE001 — 反證改壞時會丟例外，也要算成這一條沒過
        return repr(e)
    return got.decode().split("<body>")[1].split("</body>")[0]


def units():
    ok = check
    eq = lambda label, got, want: check(label, got == want, got)
    eq("同一個字還在：照樣斜體", one("<p>He was <em>never</em> late for his work.</p>", [["He <was> never late."]]), "<p>He &lt;was&gt; <em>never</em> late.</p>")
    eq("字被換掉：不加、不猜", one("<p>He was <em>seldom</em> late for work.</p>", [["He was not often late."]]), "<p>He was not often late.</p>")
    eq("不是完整的字不算", one("<p>I like the <i>art</i> of it.</p>", [["I like the party."]]), "<p>I like the party.</p>")
    eq("同一個字有兩個：數得出是第幾個才加", one("<p>He said no and she said <i>no</i> too.</p>", [["He said no. She said no."]]), "<p>He said no. She said <i>no</i>.</p>")
    eq("數量對不上：不加", one("<p>He said <i>no</i> and she said no too.</p>", [["They said no."]]), "<p>They said no.</p>")
    eq("書名大小寫不一樣也算", one('<p>We read <i class="t">The Times</i> every day.</p>', [["We read the Times each day."]]), '<p>We read <i class="t">the Times</i> each day.</p>')
    eq("整句斜體，其他句不變", one("<p>He looked at me. <i>I must go now, he thought.</i> He left the room.</p>", [["He looked.", "I must go, he thought.", "He left."]]), "<p>He looked. <i>I must go, he thought.</i> He left.</p>")
    eq("整段斜體", one("<p><i>One old man came. He sat down here.</i></p>", [["A man came.", "He sat."]]), "<p><i>A man came. He sat.</i></p>")
    eq("首字放大只有一個字母", one('<p><span class="cap">I</span>t was a dark night there.</p>', [["The night was dark."]]), '<p><span class="cap">T</span>he night was dark.</p>')
    eq("前面有引號的首字", one('<p><span class="cap">“I</span>t was a dark night.”</p>', [["“The night was dark.”"]]), '<p><span class="cap">“T</span>he night was dark.”</p>')
    eq("包住大部分字的樣式留著", one('<p><span class="c1">He went to the </span><i>old</i><span class="c1"> house on the hill.</span></p>', [["He went to a house."]]), '<p><span class="c1">He went to a house.</span></p>')
    eq("一層包一層", one("<p>He read <b>the <i>big</i> book</b> all day long.</p>", [["He read the big book all day."]]), "<p>He read <b>the <i>big</i> book</b> all day.</p>")
    eq("註腳留在它那一句後面", one('<p>He was old.<sup><a id="r1" href="#n1">1</a></sup> She was not old.</p>', [["He was old.", "She was young."]]), '<p>He was old.<sup><a id="r1" href="#n1">1</a></sup> She was young.</p>')
    eq("圖片與錨點留著", one('<p><img src="a.png"/>He went <a id="m"/>home now. She <img src="b.png"/> stayed there.</p>', [["He went home.", "She stayed."]]), '<p><img src="a.png"/><span id="m"></span>He went home. She stayed.<img src="b.png"/></p>')
    eq("少一句的放原文，斜體照舊", one("<p>He was <i>very</i> old. She was not old.</p>", [[None, "She was young."]]), "<p>He was <i>very</i> old. She was young.</p>")
    eq("整段沒做好：一個字都不動", one("<p>He was <i>very</i>  old.</p>", [None]), "<p>He was <i>very</i>  old.</p>")
    eq("句數對不上：不動", one("<p>He was old. She was not.</p>", [["One."]]), "<p>He was old. She was not.</p>")
    eq("中文：句子中間不空格，整句斜體照舊，外文對得到", one("<p>He took the <i>Nautilus</i> home. <i>He was so tired.</i></p>", [["他把Nautilus開回家。", "他好累。"]], "ZH"), '<p><span lang="zh-Hant" xml:lang="zh-Hant">他把<i>Nautilus</i>開回家。<i>他好累。</i></span></p>')
    both = one('<p class="a" id="p">He was <i>old</i>.<sup><a id="r1" href="#n1">1</a></sup></p><ul><li>One small thing.</li></ul>', [["他老了。"], ["一件小事。"]], "BOTH")
    eq("原文＋中文：原文不動，中文另起一段、不重複 id；清單接在同一格", both, '<p class="a" id="p">He was <i>old</i>.<sup><a id="r1" href="#n1">1</a></sup></p>\n<p class="gr-zh a"><span lang="zh-Hant" xml:lang="zh-Hant">他老了。</span></p><ul><li>One small thing.<br/><span lang="zh-Hant" xml:lang="zh-Hant">一件小事。</span></li></ul>')
    eq("不合規定的 HTML", one("<p>First one here<p>Second <b>bold</b> one<ul><li>third one here</ul>", [["A one."], ["A bold one."], ["Three."]], head="<html><head><title>t</title></head><body>"), "<p>A one.<p>A <b>bold</b> one.<ul><li>Three.</ul>")
    raw = '<?xml version="1.0" encoding="iso-8859-1"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head><body><p>The café was old and small.</p></body></html>'.encode("latin-1")
    got = nb.page(raw, "ZH", lambda k: ["咖啡館很舊。"], PAIR)
    eq("有算式的段落不動", one("<p>So <math><mi>x</mi></math> is a small number.</p>", [["X is small."]]), "<p>So <math><mi>x</mi></math> is a small number.</p>")
    ok("別的編碼的檔：換成 UTF-8", "咖啡館很舊" in got.decode() and b'encoding="utf-8"' in got and paras.paragraphs(got) == ["咖啡館很舊。"], got[:200])
    ok("檔名照 Windows 的規定", export.file_name('A: "B"/C?\u200b.') == "A B C" and export.file_name("con") == "_con" and export.file_name("???") == "book", export.file_name('A: "B"/C?\u200b.'))


def folder_epub(folder):
    out = tempfile.NamedTemporaryFile(suffix=".epub", delete=False)
    with zipfile.ZipFile(out, "w") as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(folder).as_posix())
    out.close()
    return pathlib.Path(out.name)


def whole_book(src, label):
    """整本換過：每一段都換到、還是讀得過的 XML、其他檔案一樣。"""
    dst = src.with_suffix(".out.epub")
    said = {}

    def get(keys):
        return {k: said[k] for k in keys if k in said}
    for sec in paras.of_book(src):
        for t in sec:
            n = len(segment.split(t, EN))
            if segment.words(t, EN) >= 3 and n and "\ufffd" not in t and "\0" not in t:  # 圖片直接當成一頁的書
                said[segment.key_of(t, EN)] = [f"New words {i} & more." for i in range(n)]
    nb.write(src, dst, "B1", get, PAIR)
    old, new = paras.of_book(src), paras.of_book(dst)
    wrong = [(a[:60], b[:60]) for x, y in zip(old, new) for a, b in zip(x, y) if a != b and not segment.normal(b).startswith("New words 0")]
    left = sum(a == b and segment.key_of(a, EN) in said for x, y in zip(old, new) for a, b in zip(x, y))
    if left:
        print(f"     {label}：{left} 段留著原文（算式、讀不過的那一章）")
    check(f"{label}：每一段都換到", [len(x) for x in old] == [len(x) for x in new] and not wrong and (said and left < len(said) or not said or label != "測試書"), (wrong[:3], [len(x) for x in old][:9], [len(x) for x in new][:9]))
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(dst) as b:
        with nb.Epub(src) as e:
            pages = {n.lower() for n in e.spine()} | {e.opf_path.lower()}
        same = [n for n in a.namelist() if not n.endswith("/") and n.lower() not in pages and a.read(n) != b.read(n)]
        ids = lambda z: sorted(i for n in z.namelist() if n.lower() in pages for i in re.findall(rb'\sid="([^"]+)"', z.read(n)))
        lost = set(ids(a)) - set(ids(b))
        check(f"{label}：其他檔案一樣、錨點都在", a.namelist() == b.namelist() and not same and not lost, (same[:3], sorted(lost)[:5]))
        check(f"{label}：mimetype 不壓縮、排第一", b.infolist()[0].filename != "mimetype" or b.infolist()[0].compress_type == 0)
    dst.unlink()


def steps(c):
    js, ok, pg, app = c.js, c.ok, c.pg, c.app
    src = fx.rich_epub(c.tmp / "a.epub", unique=True, short=True)
    book = c.add(src)
    app.prep.changed()
    keys = [segment.key_of(t, EN) for sec in paras.of_book(src) for t in sec if segment.words(t, EN) >= segment.MIN_WORDS]
    lone = [k for k in keys if keys.count(k) == 1][-2:]  # 最後兩段當成還沒做好；內文重複的段落共用一份，不能拿來數
    keys = [k for k in dict.fromkeys(keys) if k not in lone] + lone
    texts = {segment.key_of(t, EN): t for sec in paras.of_book(src) for t in sec}
    pg.goto(c.base + "/")
    c.until("document.querySelector('.gr-trio-set')")
    c.until("!/還沒看過/.test(document.querySelector('.gr-ready').innerText)", 8)
    said = lambda: js("document.querySelector('.r-left')?.textContent")
    opened = lambda: (pg.locator(".gr-trio-set").first.click(), c.until("document.querySelector('.r-left')?.textContent"))
    opened()
    ok("還沒有做好的：不能按、講原因", c.until("/還沒有做好的/.test(document.querySelector('.r-left').textContent)") and pg.locator("dialog").get_by_role("button", name="匯出", exact=True).get_attribute("aria-disabled") == "true", said())
    pg.keyboard.press("Escape")
    model, version = app.engine.model, lambda k: app.prompts.version(k, PAIR)
    app.rewriter.store.save("x", "B1", model, version("B1"), ["x"])
    for k in keys[:-2]:
        app.rewriter.store.save(k, "B1", model, version("B1"), [f"Simple {i}." for i in range(len(segment.split(texts[k], EN)))])
    for k in keys:
        app.rewriter.store.save(k, "ZH", model, version("ZH"), [f"中文{i}。" for i in range(len(segment.split(texts[k], EN)))])
    opened()
    ok("寫還有幾段沒做好", c.until("/段裡有 2 段還沒做好，那幾段放原文/.test(document.querySelector('.r-left').textContent)") and "（B1）" in said(), said())
    ok("只列做過的，先選這本的難度", js("[...document.querySelector('.r-kind').options].map((o) => o.text).join()") == "改寫 B1,中文,原文＋中文" and js("document.querySelector('.r-kind').value") == "B1")
    js("document.querySelector('.r-kind').scrollIntoView()")
    c.shot("1_dialog")
    pg.get_by_label("要存哪一種").select_option("BOTH")
    ok("換一種，說明跟著換", "英中對照" in said(), said())
    out = c.tmp / "out.epub"
    if c.name == "webkit":  # 無頭 WebKit 不觸發下載事件
        out.write_bytes(pg.request.get(f"{c.base}/api/books/{book}/newbook/BOTH.epub").body())
    else:
        with pg.expect_download() as d:
            pg.locator("dialog").get_by_role("button", name="匯出", exact=True).click()
        ok("檔名是書名加種類", d.value.suggested_filename == "Rich（英中對照）.epub", d.value.suggested_filename)
        d.value.save_as(out)
    with nb.Epub(out) as e:
        ok("書名加上種類", e.title.endswith("（英中對照）"), e.title)
    r = pg.request.get(f"{c.base}/api/books/{book}/newbook/B1.epub")
    simple = c.tmp / "simple.epub"
    simple.write_bytes(r.body())
    got = [segment.normal(t) for sec in paras.of_book(simple) for t in sec]
    ok("改寫的那一本：做好的換了，沒做好的是原文", sum(t.startswith("Simple 0.") for t in got) >= len(keys) - 2 > 20 and all(segment.normal(texts[k]) in got for k in keys[-2:]), got[-4:])
    ok("原本的書沒有被改", (app.books.files / f"{book}.epub").read_bytes() == src.read_bytes())
    ok("暫存檔清掉了", not list(app.folder.glob("*.part")))
    ok("沒有這一種", pg.request.get(f"{c.base}/api/books/{book}/newbook/D9.epub").status == 400)
    pg.keyboard.press("Escape")
    # 自己的閱讀器打得開
    c.open(c.add(out))
    ok("存出來的書打得開，看得到中文", c.until("/中文0。/.test(__gr.flow.ch.doc.body.textContent)", 8) and js("!!__gr.flow.ch.doc.querySelector('.gr-zh')"))
    c.shot("2_both")


MUTANTS_IN = "graded_reader/newbook.py"
MUTANTS = [
    ("MOST = 0.8", "MOST = 0.80", None),
    ("if nth is not None and len(old) == len(now):", "if nth is not None and len(now) > nth:", "數量對不上"),
    (r'rf"(?<!{edge}){word}(?!{edge})"', 'rf"{word}"', "不是完整的字"),
    ("re.search(r\"[^\\W\\d_]\", new)", "None", "首字放大只有一個字母"),
    ("size * MOST", "size * 9", "包住大部分字"),
    ("return n - 1 if n and pos <= spans[n][0] else n", "return n", None),
    ("if len(out) != len(spans) or not any(out):", "if not any(out):", "句數對不上"),
    ("if n and not (tight and (out[n] and last or not spaced)):", "if n:", "句子中間不空格"),
    ("extra=kind != BOTH", "extra=True", "不重複 id"),
    ("raw = _utf8(raw)\n    try:", "try:", "別的編碼"),
    ("elif cut(e.at, e.at + 2)", "elif True or cut(e.at, e.at + 2)", "清單接在同一格"),
    ("return html.escape(BAD_CHARS.sub(\"\", s), quote=False)", "return s", "同一個字還在"),
]


def mutate():
    import shutil
    missed, only = 0, os.environ.get("ONLY", "")
    for old, new, label in caught.left([m for m in MUTANTS if not only or any(x in m[0] for x in only.split("|"))]):
        with tempfile.TemporaryDirectory() as t:
            home = pathlib.Path(t) / "r"
            shutil.copytree(ROOT, home, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.gguf", "out", "vendor"))
            p = home / MUTANTS_IN
            code = p.read_text(encoding="utf-8")
            assert code.count(old) == 1, old
            p.write_text(code.replace(old, new), encoding="utf-8")
            out = subprocess.run([sys.executable, str(home / "tests/test_newbook.py"), "--units"], capture_output=True, text=True, encoding="utf-8").stdout
        fails = [x for x in out.splitlines() if x.startswith("FAIL")]
        hit = any(label in x for x in fails) if label else "全部通過" in out
        caught.mark((old, new, label), hit)
        missed += not hit
        print("反證", "抓到" if hit else "沒抓到", old[:60], "" if hit else fails[:3] or out[-200:], flush=True)
    return missed


if __name__ == "__main__":
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    units()
    with tempfile.TemporaryDirectory() as t:
        whole_book(fx.rich_epub(pathlib.Path(t) / "r.epub", unique=True), "測試書")
    if "--books" in sys.argv:
        for f in sys.argv[sys.argv.index("--books") + 1:]:
            p = folder_epub(pathlib.Path(f))
            try:
                whole_book(p, pathlib.Path(f).name)
            except nb.BadEpub as e:
                print("     略過", f, e)
            p.unlink()
    elif "--units" not in sys.argv:
        with sync_playwright() as pw:
            for name in ENGINES:
                begin = time.time()
                with tempfile.TemporaryDirectory() as t:
                    c = Case(pw, name, pathlib.Path(t))
                    try:
                        steps(c)
                        c.ok("沒有錯誤訊息", not [e for e in c.errs if "/api/calibre/books" not in e], c.errs[:4])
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
