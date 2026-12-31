"""對照的中文：左右各選一種、改寫與中文各自換、翻頁直接是中文、點中文、漏句、換難度不重翻。
python3 tests/test_zh.py [引擎…] [--shots 資料夾] [--mutants（ONLY="程式片段" 只跑幾個）]。先跑 build/make_reader.py 與 build/make_dict.py。"""
import json
import pathlib
import sys

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1]), str(pathlib.Path(__file__).parent)]
from test_teller import until
import fixtures as fx  # noqa: E402
from test_compare import click_at, main, opened, sound  # noqa: E402
from test_flow import Case  # noqa: E402

WAITS = "[...new Set(C.waits.map((w) => w.textContent))].join()"
# 這一頁每一段左右各是什麼：S 改寫、E 原文、Z 中文、- 留白
LOOK = """(() => { const kind = (c) => { if (c.querySelector('gr-wait')) return '-'; const t = c.textContent.trim(); return /^[A-C][12]~/.test(t) ? 'S' : /[\\u4e00-\\u9fff]/.test(t) ? 'Z' : 'E'; };
  return [...new Set(C.rowsNow().filter((r) => C.who.get(r.children[0]).i !== undefined && F.wanted(C.who.get(r.children[0]).i)).map((r) => kind(r.children[0]) + kind(r.children[1])))].sort().join() })()"""


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp, mutant)
    c.app.settings.update({"mode": "compare", "compare_left": "simple", "compare_right": "zh"})
    try:
        steps(c)
        c.ok("沒有錯誤訊息", not c.errs, c.errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        c.close()


def steps(c):
    js, ok, pg = c.js, c.ok, c.pg
    book = c.add(fx.rich_epub(c.tmp / "rich.epub", unique=True, short=True))
    c.ctl(load_s=6, delay=0.15)
    c.app.engine.start()

    def sent():
        return [json.loads(x) for x in pathlib.Path(str(c.tmp / "ctl.json") + ".log").read_text(encoding="utf-8").splitlines()]

    def pick(row, text):
        pg.mouse.move(300, 300)
        pg.mouse.move(400, 3)
        c.rest(350)
        pg.locator(f".read-pages [data-side={'left' if row == '左邊' else 'right'}]").click()
        menu = pg.locator(".read-menu .read-line")
        if text in ("原文", "改寫"):
            menu.first.get_by_role("button", name=text if text == "原文" else js("F.level"), exact=True).click()
        else:
            menu.get_by_role("menuitemradio", name=text).first.click()
        c.rest(250)
        pg.keyboard.press("Escape")

    # ---- 還沒好 ----
    opened(c, book)
    ok("改寫還沒好：左邊先放原文、中文留白", js(LOOK) == "E-", js(LOOK))
    ok("留白寫模型的狀態、說一聲目前是原文", any(x in js(WAITS) for x in ("模型", "翻譯中")) and "目前顯示原文" in pg.locator(".read-notice").inner_text(), js(WAITS))
    ok("模型好了寫翻譯中", c.until(f"{WAITS} === '翻譯中' && S().text.includes('改寫中')", 15), js(f"[{WAITS}, S()]"))
    c.shot("1_waiting")

    # ---- 各自換 ----
    ok("改寫先好就亮綠圈", c.until("S().green", 25) and js("S().text").startswith("改寫好了") and js(LOOK) == "E-", js("[S(), F.progress]"))
    c.rest(600)
    pg.keyboard.press("Enter")
    c.rest(100)
    ok("先換改寫，中文繼續等", js(LOOK) == "S-" and js("S()")["kind"] == "busy" and "中文翻譯中" in js("S().text"), js(f"[{LOOK}, S()]"))
    c.shot("2_simple_first")
    c.ctl(delay=0.005)
    ok("中文好了再亮一次", c.until("S().green && S().text.startsWith('中文好了')", 20) and js(LOOK) == "S-", js("S()"))
    ok("留白那邊也寫好了", js(WAITS) == "中文好了，點一下就換", js(WAITS))
    c.rest(600)
    pg.keyboard.press("Enter")
    c.rest(100)
    ok("中文放上去", js(LOOK) == "SZ", js(LOOK))
    sound(c, "改寫和中文")
    ok("中文是繁體、字型照中文", js("C.spans.filter((s) => s.side === 'zh').every((s) => s.el.textContent.startsWith('這是第') && s.el.closest('[lang]').lang === 'zh-Hant-TW')"), js("C.spans.find((s) => s.side === 'zh')?.el.textContent"))
    ok("短的段落也有中文、左邊是原文", js("look().some((r) => r.text[0] === '“Yes, sir.”' && r.text[1].startsWith('這是第'))"), js("look().map((r) => r.text)"))
    c.shot("3_simple_zh")

    # ---- 翻頁 ----
    ok("往後六頁兩種都備好", c.until("F.progress?.ahead >= 6 && F.progress.show.length === 2", 30), js("F.progress"))
    looks = []
    for _ in range(3):
        js("T.v.next()")
        looks.append(js(LOOK))  # 不等：一翻過去就要是
        c.rest(200)
    ok("翻頁直接是改寫和中文", set(looks) <= {"SZ", ""} and "SZ" in looks, looks)
    sound(c, "翻頁後")

    # ---- 點句子看原文 ----
    def boxes():
        return [b.bounding_box() for b in pg.locator(".read-card:visible").all()]

    def apart(a, b):
        return a["x"] + a["width"] <= b["x"] + 0.5 or b["x"] + b["width"] <= a["x"] + 0.5 or a["y"] + a["height"] <= b["y"] + 0.5 or b["y"] + b["height"] <= a["y"] + 0.5
    BOX = "([i, n, side]) => { const f = C.frame.getBoundingClientRect(), s = C.find2({ i, n }).find((x) => x.side === side).el; return [...s.getClientRects()].filter((r) => r.width).map((r) => ({ x: r.left + f.left, y: r.top + f.top, width: r.width, height: r.height })) }"
    CELL = "([i, n, side]) => { const f = C.frame.getBoundingClientRect(), r = C.find2({ i, n }).find((x) => x.side === side).el.closest('gr-cell').getBoundingClientRect(); return [r.left + f.left, r.right + f.left] }"
    js("T.v.goTo('OEBPS/text/c1.xhtml')")
    c.rest(500)
    one = js("() => { const s = C.spans.filter((x) => x.side === 'simple' && x.made && x.el.textContent.split(' ').length > 7)[1]; return [s.i, s.n] }")
    text = js("([i, n]) => F.original({ i, n }).text", one)
    click_at(c, "simple", *one, 2)
    c.rest(500)
    source = pg.locator(".read-source:visible")
    ok("點改寫裡的字：另外帶出這一句的原文", pg.locator(".read-card:visible").count() == 2 and source.count() == 1 and source.inner_text().split("\n")[-1] == text, source.all_inner_texts())
    ok("改寫與中文那一句都標起來", js("[...C.doc.querySelectorAll('.gr-lit')].map((e) => C.who.get(e).side).sort().join()") == "simple,zh")
    at, (left, right) = source.bounding_box(), js(CELL, [*one, "zh"])
    ok("原文在中文那一頁、不超出那一欄", at["x"] >= left - 1 and at["x"] + at["width"] <= right + 1, (at, left, right))
    ok("沒有蓋住中文那一句，兩張卡片沒有疊到", all(apart(at, r) for r in js(BOX, [*one, "zh"])) and apart(*boxes()), (at, boxes()))
    c.shot("4_source")
    pg.keyboard.press("Escape")
    ok("Esc 兩張一起關", pg.locator(".read-card:visible").count() == 0)
    c.rest(400)
    r = js(BOX, [*one, "simple"])[0]
    n = len(sent())
    pg.mouse.dblclick(r["x"] + 20, r["y"] + r["height"] / 2)
    c.rest(500)
    ok("點兩下：只有原文一張、不另外問模型", boxes().__len__() == 1 and source.count() == 1 and text in source.inner_text() and not [x for x in sent()[n:] if x.get("user")], pg.locator(".read-card:visible").all_inner_texts())
    pg.keyboard.press("Escape")
    c.rest(400)
    r = max(js(BOX, [*one, "zh"]), key=lambda x: x["width"])
    pg.mouse.move(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
    pg.mouse.click(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
    c.rest(400)
    ok("點中文那一句也帶出原文", source.count() == 1 and text in source.inner_text(), source.all_inner_texts())
    pg.keyboard.press("Escape")
    c.rest(400)
    js("F.tune({ compare_source: false })")
    click_at(c, "simple", *one, 2)
    c.rest(500)
    ok("關掉設定就不帶原文", source.count() == 0 and pg.locator(".read-card:visible").count() == 1)
    pg.keyboard.press("Escape")
    c.rest(400)

    # ---- 點中文（不帶原文時）----
    c.until("S().kind === 'ok'", 10)
    js("T.v.goTo('OEBPS/text/c1.xhtml')")
    c.rest(500)
    target = js("() => { const s = C.spans.filter((x) => x.side === 'zh' && x.made)[2]; return [s.i, s.n] }")
    lit = "[...C.doc.querySelectorAll('.gr-lit')].map((e) => C.who.get(e).side).sort().join()"

    def zh_at():
        return js("([i, n]) => { const s = C.find2({ i, n }).find((x) => x.side === 'zh').el, r = [...s.getClientRects()].sort((a, b) => b.width - a.width)[0], f = C.frame.getBoundingClientRect(); return [r.left + f.left + r.width / 2, r.top + f.top + r.height / 2] }", target)
    pg.mouse.move(*zh_at())
    pg.mouse.click(*zh_at())
    c.rest(450)
    ok("點中文：兩邊對應的句子標起來、不出卡片", js(lit) == "simple,zh" and pg.locator(".read-card:visible").count() == 0, js(lit))
    c.shot("4_click_zh")
    pg.keyboard.press("Escape")
    ok("Esc 收掉標記", js(lit) == "", js(lit))
    n = len(sent())
    pg.mouse.dblclick(*zh_at())
    c.rest(500)
    card = pg.locator(".read-card:visible")
    ok("點兩下中文：整句卡片，用的就是那一句", card.count() == 1 and js("([i, n]) => C.find2({ i, n }).find((x) => x.side === 'zh').el.textContent", target) == card.locator("[data-part=zh]").inner_text(), card.count() and card.inner_text())
    ok("沒有另外問模型", not [x for x in sent()[n:] if x.get("user")], sent()[n:][:2])
    card.get_by_role("button", name="回報").click()
    card.get_by_role("button", name="送出").click()
    c.rest(200)
    f = c.app.db.one("SELECT * FROM feedback WHERE kind='report' ORDER BY id DESC")
    ok("回報記在中文那一份", f and f["level"] == "ZH" and f["prompt"] and f["sentence"] == target[1], f)
    pg.keyboard.press("Escape")
    c.rest(400)
    click_at(c, "simple", *target, 1)
    c.rest(400)
    ok("點英文照樣查字、中文那句也標", card.count() == 1 and js(lit) == "simple,zh", js(lit))
    pg.keyboard.press("Escape")

    # ---- 換難度、左右各選一種 ----
    def chinese():
        return sum(x.get("level") == "ZH" for x in sent())
    c.until("F.progress?.ahead >= 6", 20)
    n = chinese()
    pg.keyboard.press("[")
    ok("換難度：中文不用重翻", c.until("F.level === 'A2' && S().kind !== 'busy' && F.progress?.level === 'A2' && F.progress.ahead >= 6", 30) and chinese() == n, (chinese(), n, js("S()")))
    c.rest(600)
    pg.keyboard.press("Enter")
    c.rest(100)
    ok("換難度後中文還在", js(LOOK) == "SZ", js(LOOK))
    at = js("C.start")
    pick("左邊", "中文")
    ok("左邊選了右邊已經有的：兩邊對調", js(LOOK) == "ZS" and js("C.start") == at and until(lambda: c.app.books.state(js('F.bookId'))["sides"] == ["zh", "simple"]), js(LOOK))
    pick("右邊", "原文")
    ok("中文配原文", js(LOOK).replace("EE", "").strip(",") == "ZE" and js("F.kinds").__len__() == 1, js(LOOK))
    sound(c, "中文和原文")
    c.button()
    c.rest(200)
    pop = pg.locator(".read-pop:visible")
    ok("面板：按鈕改叫重新翻譯、左右選的對", pop.get_by_role("button", name="重新翻譯").count() == 1 and pg.locator(".read-pages .gr-btn:visible").all_inner_texts() == ["中文", "原文"], pop.inner_text())
    ok("面板沒有超出畫面、字沒有被切", js("(() => { const p = document.querySelector('.read-pop:not([hidden])'), r = p.getBoundingClientRect(); const q = document.createRange(); return r.bottom <= innerHeight && [...p.querySelectorAll('button')].filter((b) => b.offsetWidth).every((b) => { q.selectNodeContents(b); const t = q.getBoundingClientRect(), x = b.getBoundingClientRect(); return t.width <= x.width - 8 && x.right <= r.right && x.left >= r.left }) })()"))
    c.shot("5_panel")
    pg.keyboard.press("Escape")
    n = len(sent())
    js("T.v.goTo('OEBPS/text/c2.xhtml')")
    c.until("F.ch.index === 1 && S().green", 15)
    c.until("F.progress?.ahead >= 6", 15)
    ok("只看原文和中文：不花時間改寫", {x["level"] for x in sent()[n:] if x.get("request")} <= {"ZH"}, [x["level"] for x in sent()[n:] if x.get("request")])

    # ---- 漏句 ----
    pg.keyboard.press("Enter")
    c.rest(200)
    text = js("() => { const s = C.spans.filter((x) => x.side === 'zh' && x.made)[1]; return [s.i, s.n, F.original(s).text] }")
    c.ctl(drop={" ".join(text[2].split()[:4]): 2}, delay=0.005)
    js("F.redo()")
    c.rest(300)
    ok("重新翻譯：舊的先留著、好了亮綠圈", c.until("S().green", 15), js("S()"))
    pg.keyboard.press("Enter")
    c.rest(200)
    spot = "([i, n]) => { const s = C.find2({ i, n }).find((x) => x.side === 'zh')?.el, r = s?.getClientRects()[0], f = C.frame.getBoundingClientRect(); return s?.className.includes('gr-gap') ? [r.left + f.left + 20, r.top + f.top + r.height / 2] : null }"
    xy = js(spot, text[:2])
    ok("漏翻的顯示原文、有底線", bool(xy), js("([i, n]) => C.find2({ i, n }).map((x) => x.el.outerHTML)", text[:2]))
    if xy:
        pg.mouse.click(*xy)
        ok("點漏翻的：說明是翻譯", "沒有翻譯成功" in pg.locator(".read-pop:visible").inner_text())
        c.shot("6_gap")
        c.ctl(delay=0.005)
        pg.locator(".read-pop:visible").get_by_role("button", name="重試").click()
        c.until("S().green", 10)
        pg.keyboard.press("Enter")
        c.rest(150)
        ok("重試補回來", js(spot, text[:2]) is None and js("C.gaps(%d)" % text[0]) == 0)

    # ---- 切換模式、重開 ----
    c.button("改寫")
    ok("切到改寫：書裡沒有中文", js("F.mode") == "rewrite" and not js("/[\\u4e00-\\u9fff]/.test(T.doc().body.textContent)"))
    single(c, book)
    c.button("對照")
    c.rest(200)
    ok("切回來中文直接在", js(LOOK).startswith("ZE"), js(LOOK))
    js("F.setSides('simple', 'zh')")
    c.until("S().green || S().kind === 'ok'", 15)
    c.rest(600)
    pg.keyboard.press("Enter")
    c.rest(600)
    opened(c, book)
    ok("重開：不用點就有中文", c.until(f"{LOOK} === 'SZ'", 3), js(LOOK))


def single(c, book):
    """單頁看中文：只想看翻譯的人用。"""
    js, ok, pg = c.js, c.ok, c.pg
    here = js("F.sentenceAtStart()")
    c.button("中文")
    zh = "F.pages[0].filter((i) => F.wanted(i, 'zh')).every((i) => /[\\u4e00-\\u9fff]/.test(F.ch.els[i].querySelector('gr-p')?.textContent ?? ''))"
    ok("單頁中文：以前翻過的直接在，還在同一句", c.until(zh, 6) and js("F.sentenceAtStart()") == here, (js("S()"), here, js("F.sentenceAtStart()")))
    ok("單頁中文：語言標成中文、句子之間沒有空格", js("(() => { const p = T.doc().querySelector('gr-p'); return p.lang === 'zh-Hant-TW' && !/。 /.test(p.textContent) })()"))
    ok("單頁中文：沒有改寫就不顯示〔−〕〔＋〕，標籤寫翻譯", js("(() => { const l = document.querySelector('.read-level'); return !l.firstChild.offsetWidth && l.innerText.trim() })()") == "翻譯", js("document.querySelector('.read-level').innerText"))
    js("T.v.next()")
    ok("單頁中文：下一頁也直接是中文", c.until(zh, 6), js("S()"))
    pg.mouse.move(300, 300)
    c.rest(500)
    xy = js("""() => { const b = T.box(), f = T.doc().defaultView.frameElement.getBoundingClientRect(); for (const s of T.doc().querySelectorAll('gr-s:not(.gr-gap)')) for (const r of s.getClientRects()) { const x = r.left + f.left + r.width / 2, y = r.top + f.top + r.height / 2; if (r.width > 60 && x > b.left && x < b.right && y > 80 && y < 700) { const h = F.sentenceOf(s.firstChild, 0); return [x, y, F.original(h).text]; } } }""")
    pg.mouse.click(xy[0], xy[1])
    c.rest(400)
    ok("點中文：帶出那一句的原文", xy[2][:30] in pg.locator(".read-card").first.inner_text(), (xy, pg.locator(".read-card").first.inner_text()))
    c.shot("8_single_zh")
    pg.keyboard.press("Escape")
    ok("記得住：下次開也是中文", until(lambda: c.app.books.state(js('F.bookId'))["alone"] == "ZH") and c.app.settings.get("mode") == "rewrite", (c.app.books.state(js('F.bookId')), c.app.settings.get("mode")))
    opened(c, book)
    ok("重開還是中文", c.until(f"F.mode === 'zh' && {zh}", 8), js("S()"))


# 每一條改壞一處，後面是該抓到它的檢查；第一條什麼都沒改壞，要全部通過
MUTANTS = [
    ("compare.js", "this.trail = [];\n    this.showBefore(now, 'page');", "this.trail = []; // 沒有改壞\n    this.showBefore(now, 'page');", None),
    ("compare.js", "got === null && side === 'simple' && flow.readsOriginal ? undefined : got;", "got;", "左邊先放原文"),
    ("flow.js", "const go = left.filter((k) => this.waiting(k));", "const go = left.every((k) => this.waiting(k)) ? left : [];", "改寫先好就亮綠圈"),
    ("flow.js", "(this.foreign(kind) ? p.words > 0 : p.rewrite)", "p.rewrite", "短的段落也有中文"),
    ("flow.js", "return this.kinds.includes('zh') ? [...new Set(this.two)] : [this.two[0]];", "return [this.two[0]];", "不用點就有中文"),
    ("flow.js", "show: this.kinds, before", "show: ['simple', 'zh'], before", "不花時間改寫"),
    ("web/sides.js", "[what, what === b ? a : b]", "[what, b]", "兩邊對調"),
    ("card.js", "if (side && side.side !== 'original' && this.flow.foreign(side.side)) {", "if (false) {", "不出卡片"),
    ("card.js", "level: where.code || where.level", "level: where.level", "回報記在中文那一份"),
    ("input.js", "(bar.open || card.lit)", "bar.open", "Esc 收掉標記"),
    ("card.js", "!flow.settings.compare_source || ", "", "關掉設定就不帶原文"),
    ("card.js", "if (source) { this.original(where.hit, source); return; }", "", "只有原文一張"),
    ("card.js", "this.peekSpot = { anchor: source.range,", "this.peekSpot = { anchor: hit.range,", "原文在中文那一頁"),
    ("bar.js", "{ [this.gapKind]: [this.gapKey] }", "{ simple: [this.gapKey] }", "重試補回來"),
    ("flow.js", "return localeOf(this.pack, this.levelOf(kind)) || undefined;", "return undefined;", "語言標成中文"),
    ("flow.js", "    this.record();\n    this.setMode(this.other);", "    this.setMode(this.other);", "記得住"),
    ("card.js", "    if (this.chinese(e)) return;\n    const side", "    const side", "帶出那一句的原文"),
    ("bar.js", "this.harder.hidden = !!steps || !simple;", "this.harder.hidden = !!steps;", "不顯示"),
]

if __name__ == "__main__":
    main(run, MUTANTS)
