"""簡體、繁體三選一：書的內文、翻譯、查字、單詞本都照它顯示，存的不變；段落身分不變；日文、英文不動；舊設定搬過來。
python3 tests/test_script.py [引擎…] [--shots 資料夾]；--mutants 逐條改壞（只用第一種引擎，ONLY="名稱|名稱" 只跑幾個）。先跑 build/make_reader.py。"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).parent)]
import fixtures as fx  # noqa: E402
from graded_reader.settings import old_script  # noqa: E402
from test_compare import main  # noqa: E402
from test_flow import Case  # noqa: E402

# 自己寫的句子。U盘 → 隨身碟、网络 → 網路：字數、用詞都會變；公里、皇后：兩種都有的字
HANS = ["他把U盘插进电脑，网络很慢。皇后走了三公里，后来发现里面没有人。", "这个软件的质量很好。她说：“我们明天见。”", "春天来了，树上的鸟儿开始唱歌。孩子们在河边玩水，笑声传得很远。"]
# 程序、信息：繁體本來就有的詞，再轉一次會變成程式、資訊
HANT = ["他把隨身碟插進電腦，網路很慢。皇后走了三公里，後來發現裡面沒有人。", "法院的程序很長，信息不多。春天來了，樹上的鳥兒開始唱歌。孩子們在河邊玩水，笑聲傳得很遠。"]
JA = ["彼は国の学校で会った。来年、図書館に行くと言っていた。", "雨が降って、道は静かだった。彼女は窓を開けて、遠くの山を見ていた。"]


def old():
    ok = lambda label, good, got="": check(label, good, got)
    from test_position import check
    theme = lambda **v: {"savedThemes": [{"id": "a", "values": v}, {"id": "b", "values": {"convertS2T": True}}], "newBookProfile": {"text": "theme:a"}}
    ok("舊設定：開著、三種轉繁體的都變成繁體", [old_script({**theme(convertS2T=True), "convertMode": m}) for m in ("s2t", "s2tw", "s2twp", None)] == ["hant"] * 4)
    ok("舊設定：轉簡體的變成簡體", [old_script({**theme(convertS2T=True), "convertMode": m}) for m in ("t2s", "tw2sp")] == ["hans"] * 2)
    ok("舊設定：關著、沒有、看不懂的都不動", [old_script(x) for x in (theme(convertS2T=False), theme(), {}, {"savedThemes": 3}, {"newBookProfile": "x"})] == [None] * 5)


def run(pw, name, tmp, mutant=None):
    old()
    c = Case(pw, name, tmp, mutant)
    try:
        steps(c)
        c.ok("沒有錯誤訊息", not c.errs, c.errs[:4])
    finally:
        c.close()


PAGE = "() => F.ch.doc.body.textContent.replace(/\\s+/g, ' ')"
MADE = "[...F.ch.doc.querySelectorAll('.gr-zh gr-p')].map((e) => e.textContent).join('')"


def steps(c):
    js, ok, pg = c.js, c.ok, c.pg
    book = lambda title, lang, texts: c.add(fx.epub(c.tmp / f"{title}.epub", title=title, lang=lang, chapters=["".join(texts) * 3]))
    hans, hant, none, ja = book("s", "zh-CN", HANS), book("t", "zh-TW", HANT), book("n", "", HANS), book("j", "ja", JA)
    brief = c.add(fx.epub(c.tmp / "m.epub", title="m", lang="", chapters=[HANS[0]]))  # 太短，看不出是哪種語言：只能靠這一章的字
    kanji = book("k", "ja", ["国会図書館東京都千代田区。"])  # 整章沒有假名，只能靠書標的語言
    c.app.settings.update({"mode": "original", "single": "original"})

    def see(b, script):
        c.app.settings.update({"script": script})
        pg.goto("about:blank")
        c.open(b)
        c.rest(300)
        return js(PAGE)
    keys = "F.ch.paras.map((p) => p.key).join()"
    raw = see(hans, "as")
    same = js(keys)
    ok("原樣：一個字都沒換", "U盘插进电脑" in raw, raw[:80])
    got = see(hans, "hant")
    ok("簡體書看繁體，用詞也換", "隨身碟插進電腦，網路很慢" in got and "皇后走了三公里，後來發現裡面" in got and "们" not in got, got[:90])
    ok("段落還是同一段", js(keys) == same, js(keys))
    # 字數變了（U盘 → 隨身碟），原本第幾個字還是對得到畫面上的那個字，反過來也是
    spots = js("""async ([raw, marks]) => { const P = await import('/web/reader/paras.js'), p = F.ch.els[0], text = P.paraText(p);
      return marks.map((w) => { const at = text.lastIndexOf(w), q = P.pointAt(p, at); return [q.node.data.slice(q.offset, q.offset + 2), P.offsetIn(p, q.node, q.offset) - at]; }); }""", [raw, ["皇后", "后来", "这个", "她说", "春天"]])
    ok("字數變了，位置還是對得到同一個字", spots == [["皇后", 0], ["後來", 0], ["這個", 0], ["她說", 0], ["春天", 0]], spots)
    ok("簡體書看簡體：不動", see(hans, "hans") == raw)
    trad = see(hant, "as")
    ok("繁體書看繁體：不動", see(hant, "hant") == trad)
    got = see(hant, "hans")
    ok("繁體書看簡體", "插进电脑" in got and "后来发现里面" in got, got[:80])
    ok("沒標語言的中文書也換", "隨身碟插進電腦" in see(none, "hant"))
    ok("太短、認不出語言的中文書也換", "隨身碟插進電腦" in see(brief, "hant"))
    plain = see(ja, "as")
    ok("日文書的漢字不動", see(ja, "hant") == plain and see(ja, "hans") == plain and "国会図書館" in see(kanji, "hant"))
    zone = "(() => { __gr.panel.pick(['single', 'zh']); return !__gr.panel.convert.hidden; })()"
    ok("母語是中文：日文書也能選（翻譯看得到）", js(zone))

    # ---- 英文書的中文翻譯：當場換，不用重新打開 ----
    c.app.engine.start()
    c.ctl(delay=0.005, shrink=False, zh="這個網路軟體裡面")
    en = c.add(fx.epub(c.tmp / "en.epub"))
    c.app.settings.update({"script": "as", "mode": "zh", "single": "zh"})
    pg.goto("about:blank")
    c.open(en)
    if not c.until(f"{MADE}.length > 0", 6):
        c.until("F.waiting('zh')", 10)
        js("F.replace(null)")
    c.until(f"{MADE}.length > 0", 6)
    was = js(MADE)
    kept = c.app.db.all("SELECT key, out FROM rewrite WHERE level='ZH' ORDER BY key")
    ok("翻譯出來是繁體", was and "zh-Hant" in js("F.ch.doc.querySelector('.gr-zh gr-p').lang"), was[:60])
    js("window.stay = 1")
    pg.mouse.move(400, 3)
    c.rest(300)
    pg.locator('.cwfm-toolbar-top button:is([title="設定"],[aria-label="設定"])').click()
    pg.locator(".read-head:visible").get_by_role("button", name="中文", exact=True).click()
    group = pg.get_by_role("group", name="簡體或繁體")
    ok("三個選項，現在的是原樣", group.get_by_role("button").all_inner_texts() == ["原樣", "繁體", "簡體"] and group.locator("[aria-pressed=true]").inner_text() == "原樣", group.get_by_role("button").all_inner_texts())
    c.shot("script_panel")
    group.get_by_role("button", name="簡體").click()
    c.rest(1500)
    if js("window.stay") != 1:
        ok("翻譯當場變簡體，頁面沒有重新載入", False)
        return
    simple = lambda: js(MADE)
    ok("翻譯當場變簡體，頁面沒有重新載入", c.until(f"F.ch.doc.querySelector('.gr-zh gr-p')?.lang === 'zh-Hans'", 5) and js("window.stay") == 1 and simple() != was, simple()[:60])
    ok("存的還是原本的", c.app.db.all("SELECT key, out FROM rewrite WHERE level='ZH' ORDER BY key")[:len(kept)] == kept and c.app.settings.get("script") == "hans")
    c.shot("script_hans")
    group.get_by_role("button", name="原樣").click()
    ok("換回原樣就跟原本一樣", c.until("F.ch.doc.querySelector('.gr-zh gr-p')?.lang === 'zh-Hant-TW'", 5) and simple() == was)
    group.get_by_role("button", name="簡體").click()
    c.rest(500)
    pg.locator(".cwfm-settings-panel .cwfm-close-btn").click()

    # ---- 單詞本：詞典的中文 ----
    c.app.words.add({"word": "country", "surface": "country", "sentence": "The country was wide.", "shown": "The country was wide.", "book_id": en, "title": "t", "chapter": "", "cfi": "", "level": ""})
    pg.goto(c.base + "/words")
    c.rest(600)
    row = pg.locator(".w-row").first.inner_text() if pg.locator(".w-row").count() else ""
    mean = c.app.words.all()[0]["zh"]
    ok("單詞本也照這個顯示", row and (not mean or mean not in row), (row, mean))


# 每一條改壞一處，後面是該抓到它的檢查；第一條什麼都沒改壞，要全部通過
MUTANTS = [
    ("web/hanzi.js", "const ALREADY = 0.05;", "const ALREADY = 0.0500;", None),
    ("web/hanzi.js", "was.get(n)?.text ?? n.data;", "n.data;", "還是同一段"),
    ("web/hanzi.js", "  if (!cuts) return at;", "  return at;", "位置還是對得到"),
    ("web/hanzi.js", "if (book === null && !isChinese(all)) return 0;", "if (book === null) return 0;", "認不出語言的中文書"),
    ("web/hanzi.js", "if (differ <= han * ALREADY) return 0;", "", "不動"),
    ("web/hanzi.js", "want !== HOME ? to(s) : s);", "false ? to(s) : s);", "當場變簡體"),
    ("web/reader/flow.js", "if (!foreign()) {", "if (true) {", "沒有重新載入"),
]

if __name__ == "__main__":
    main(run, MUTANTS)
