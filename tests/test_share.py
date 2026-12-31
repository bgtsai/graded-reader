"""設定檔的頁面：分支圖勾選、匯入前每一格寫出會怎樣、只寫選的、復原、壞掉的檔案、金鑰的密碼；書架與閱讀頁都走一遍。換章節時換樣式不會出錯。
後端在 tests/test_setfile.py。python3 tests/test_share.py [引擎…] [--shots 資料夾]；--mutants 逐條改壞（只用第一種引擎，ONLY="名稱|名稱" 只跑幾個）。"""
import base64
import json
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).parent)]
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402

VALUES = "__gr.panel.profile.values()"
LISTED = """() => Object.fromEntries([...document.querySelectorAll('.gr-dialog[open] .gr-leaf')].map((b) => [b.dataset.key, [b.getAttribute('aria-checked') === 'true', b.getAttribute('aria-disabled') === 'true', b.dataset.state ?? '']]))"""
READING = ["text", "layout", "color", "turn", "show", "keys"]


def run(c):
    pg, js, ok, until = c.pg, c.js, c.ok, c.until
    c.app.settings.update({"mode": "original", "single": "original"})
    first = c.add(fx.rich_epub(c.tmp / "a.epub", unique=True))
    box = pg.locator(".gr-dialog[open]").last
    leaf = lambda key: box.locator(f'.gr-leaf[data-key="{key}"]')
    node = lambda name: box.locator(".gr-node", has_text=name)
    press = lambda name: box.get_by_role("button", name=name, exact=True).click()
    go = lambda: box.locator(".gr-acts .gr-btn").first
    note = lambda: js("document.querySelector('.gr-dialog[open] .gr-note').innerText")
    reader = lambda: c.app.settings.get("reader")

    def shot(name):
        if SHOTS:
            pg.screenshot(path=str(SHOTS / f"set_{name}_{c.name}.png"))

    def panel():
        c.open(first)
        c.rest(400)
        pg.mouse.move(400, 3)
        c.rest(300)
        pg.locator('.cwfm-toolbar-top button:is([title="設定"],[aria-label="設定"])').click()
        c.rest(200)
        pg.locator('.gr-side .gr-sides-item[data-at="gr_profile"]').click()
        c.rest(100)

    def shelf():
        pg.goto("about:blank")
        pg.goto(f"{c.base}/#set=data")
        pg.wait_for_selector("#set-bring", state="attached")
        c.rest(800)  # 〔設定〕各區自己去拿資料，還沒拿完就離開會記成錯誤

    where = lambda: pg.locator(".cwfm-settings-panel, .s-set[open]").last
    side = lambda name, row: where().locator(".gr-row", has=pg.get_by_text(row, exact=True)).get_by_role("button", name=name, exact=True)

    def bring(data, name="給我的.json"):
        path = c.tmp / name
        path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")
        pg.locator("#set-bring").set_input_files(str(path))
        c.rest(350)

    def take(what="匯出"):
        with pg.expect_download() as got:
            press(what)
        path = c.tmp / "out.json"
        got.value.save_as(path)
        c.rest(150)
        return got.value.suggested_filename, json.loads(path.read_text(encoding="utf-8"))

    def bring_it():
        """按〔匯入〕，等整頁重新載入。"""
        js("window.__old = 1")
        press("匯入")
        ok("匯入後重新載入", until("!window.__old && document.readyState === 'complete'"), js("document.querySelector('.gr-dialog[open]')?.innerText ?? ''"))
        until("!location.pathname.startsWith('/read') || window.__gr?.flow?.ch?.paras")  # 還沒開好就離開，會有讀到一半的錯誤
        c.rest(500)

    # ---- 閱讀器的每一項設定都有分到，mod 多了新的會在這裡發現 ----
    c.open(first)
    miss = js("""async () => { const { LEFT, cells } = await import('/web/reader/share.js'), spec = (await (await fetch('/api/settings')).json()).spec;
      const have = new Set(['grType', ...LEFT, ...Object.values(cells(spec)).flatMap((x) => Object.keys(x))]), text = ['fontFamily', 'fontSize', 'letterSpacing', 'lineSpacing', 'justify', 'hyphenate', 'disableLigatures'];
      return Object.keys(__gr.panel.profile.values()).filter((k) => !have.has(k) && !text.includes(k)); }""")
    ok("設定檔裡的每一項都有分到，或寫明不匯出", miss == [], miss)

    # ---- 沒調過：閱讀的樣子沒有東西可以帶 ----
    shelf()
    side("匯出", "匯出設定").click()
    c.rest(200)
    now = js(LISTED)
    ok("沒調過的不能勾，寫了原因", all(now[k][1] for k in ("text", "color", "fonts", "profiles", "prompts", "book_level", "api")) and leaf("text").get_attribute("title") == "這台沒改過" and leaf("fonts").get_attribute("title") == "這台沒有", now)
    ok("其他的先全部勾好", all(now[k][0] for k in ("layout", "keys", "langs", "levels", "words", "order")), now)
    press("取消")

    # ---- 調成自己的 ----
    c.open(first)
    js("""(() => { const s = __cwfm.settings; __gr.panel.pick(['single', 'en']); Object.assign(s, { fontSize: 150, lineSpacing: 1.8, leftRightPadding: 90, reverseTapZones: true, autoHideToolbar: false });
      s.pagingKeys.next.push('j'); __gr.panel.apply(); })()""")
    until("true")
    c.rest(500)
    font = base64.b64encode(b"\0\1\0\0font").decode()
    js("""async (b) => { const { keepFont } = await import('/web/reader/fonts.js'); await keepFont({ id: 'cwfm-font-1', data: Uint8Array.from(atob(b), (x) => x.charCodeAt(0)).buffer, format: 'ttf' }); }""", font)
    r = reader()
    r["uploadedFonts"] = [{"id": "cwfm-font-1", "fileName": "a.ttf", "format": "ttf", "name": "我的楷書"}]
    mine_name = r["savedThemes"][0]["name"]
    r["savedThemes"].append({"id": "x2", "name": "睡前", "values": {**json.loads(json.dumps(r["savedThemes"][0]["values"])), "customTextColor": "#111111"}})
    c.app.settings.update({"reader": r, "compare_gap": 80, "review_day": 25, "levels": {"en": "B2"}})
    c.app.books.set_state(first, {"level": "A2"})
    c.app.sources.save({"url": "https://api.example.com/v1", "model": "m1", "name": "我的", "key": "sk-secret-1"})

    # ---- 在書裡匯出 ----
    panel()
    side("匯出", "匯出設定").click()
    c.rest(200)
    shot("out")
    now = js(LISTED)
    ok("匯出：調過的都勾好", all(now[k][0] for k in (*READING, "fonts", "profiles", "book_level", "api", "secrets")), now)
    node("閱讀的樣子").click()
    ok("大類一按，底下一起取消", not any(js(LISTED)[k][0] for k in READING) and node("閱讀的樣子").get_attribute("aria-checked") == "false" and node("全部設定").get_attribute("aria-checked") == "mixed")
    leaf("text").click()
    ok("只勾一部分，大類顯示成一部分", node("閱讀的樣子").get_attribute("aria-checked") == "mixed")
    leaf("secrets").click()
    name, some = take()
    ok("只匯出勾的", "text" in some["items"] and not {"layout", "color", "secrets", "fonts"} & set(some["items"]), list(some["items"]))
    side("匯出", "匯出設定").click()
    c.rest(150)
    node("全部設定").click()
    ok("一個都沒勾就不能匯出，寫了原因", go().get_attribute("aria-disabled") == "true" and go().get_attribute("title") == "先勾要匯出的")
    node("全部設定").click()
    press("匯出")
    c.rest(200)
    shot("key")
    text = js("[...document.querySelectorAll('.gr-dialog[open]')].at(-1)?.innerText ?? ''")
    ok("金鑰先問，提醒給別人的不要備份", "要給別人參考或套用的話，請不要備份金鑰" in text and "1 組" in text, text)
    yes = box.get_by_role("button", name="備份金鑰", exact=True)
    pg.locator("#set-pass").fill("short")
    ok("密碼太短不能按", yes.get_attribute("aria-disabled") == "true")
    pg.locator("#set-pass").fill("correct horse")
    name, whole = take("備份金鑰")
    ok("檔名看得出是設定檔與哪一天", name.startswith("graded-reader-設定-20") and name.endswith(".json"), name)
    it = whole["items"]
    ok("匯出的就是現在的值", it["text"]["sets"]["en"]["single"]["values"]["fontSize"] == 150 and it["layout"]["leftRightPadding"] == 90 and it["layout"]["compare_gap"] == 80 and "j" in it["keys"]["pagingKeys"]["next"] and it["daily"]["review_day"] == 25 and it["levels"]["levels"] == {"en": "B2"}, it.get("layout"))
    ok("字型檔本身也在裡面", it["fonts"] == [{"name": "我的楷書", "fileName": "a.ttf", "format": "ttf", "data": font}], it["fonts"])
    ok("另外存的設定檔也在裡面，現在用的不重複", [p["name"] for p in it["profiles"]] == ["睡前"] and whole["profile"] == mine_name)
    ok("沒有明文的金鑰", "sk-secret" not in json.dumps(whole) and it["secrets"]["data"])
    side("匯出", "匯出設定").click()
    c.rest(150)
    press("匯出")
    c.rest(150)
    _, none = take("不備份")
    ok("選不備份：其他照樣匯出", "secrets" not in none["items"] and "api" in none["items"])

    # ---- 匯入跟這台一樣的 ----
    bring(none)
    now = js(LISTED)
    ok("都一樣：不能按、不能匯入", all(v == [False, True, "s"] for v in now.values()) and go().get_attribute("title") == "全部都跟這台一樣", now)
    press("取消")

    # ---- 匯入別的：每一格寫出會怎樣 ----
    other = json.loads(json.dumps(whole))
    it = other["items"]
    it["text"]["sets"]["en"]["single"]["values"].update(fontSize=180, lineSpacing=2.2)
    it["text"]["sets"]["en"]["s1"] = {"name": "大字", "values": {"fontSize": 220}}
    it["layout"]["compare_gap"] = 120
    it["color"].update(activeColorTheme=None, customTextColor="#123456", customBackgroundColor="#fefefe")
    it["turn"].update(reverseTapZones=False, pageFlipDebounceMs=900)
    it["keys"]["pagingKeys"] = {"prev": ["k"], "next": ["ArrowRight", " "]}
    it["levels"]["levels"] = {"en": "A2"}
    it["script"]["script"] = "hans"
    it["fonts"].append({"name": "新字型", "fileName": "b.otf", "format": "otf", "data": font})
    it["profiles"].append({**it["profiles"][0], "name": "平板用的"})
    bring(other)
    shot("in")
    now = {k: v[2] for k, v in js(LISTED).items()}
    want = {"text": "c", "layout": "c", "color": "c", "turn": "c", "show": "s", "keys": "c", "fonts": "a", "profiles": "a", "levels": "c", "script": "a", "daily": "s", "book_level": "s", "api": "s", "secrets": "a"}
    ok("換掉、補入、不變分得對", {k: now.get(k) for k in want} == want, now)
    leaf("turn").hover()
    ok("指著一格就寫出從什麼變成什麼", "左右翻頁對調 開 → 關" in note() and "防止連翻兩頁 500 → 900" in note(), note())
    leaf("keys").hover()
    ok("快速鍵也講得清楚", "往左翻頁 ← / PgUp 改成 k" in note(), note())
    leaf("text").hover()
    ok("文字寫出哪種語言、哪一套", "平常 大小 150 → 180" in note() and "大字" in note(), note())
    ok("有金鑰：要輸入密碼才能匯入", pg.locator("#set-open").is_visible() and go().get_attribute("aria-disabled") == "true" and "密碼" in go().get_attribute("title"))
    leaf("secrets").click()
    ok("金鑰改成忽略就不用密碼", js(LISTED)["secrets"][2] == "x" and not pg.locator("#set-open").is_visible() and go().get_attribute("aria-disabled") != "true")
    leaf("secrets").click()
    if SHOTS:
        pg.set_viewport_size({"width": 390, "height": 800})
        c.rest(300)
        shot("phone")
        pg.set_viewport_size({"width": 1100, "height": 800})
        c.rest(300)
    held = reader()
    press("取消")
    c.rest(300)
    ok("取消就什麼都沒動", reader() == held and c.app.settings.get("compare_gap") == 80)

    bring(other)
    pg.locator("#set-open").fill("wrong horse")
    press("匯入")
    ok("密碼不對：講出來、什麼都沒寫", until("document.querySelector('.gr-dialog[open]').innerText.includes('密碼不對')") and reader() == held, [k for k in held if held[k] != reader().get(k)])
    pg.locator("#set-open").fill("correct horse")
    leaf("color").click()
    bring_it()
    c.rest(300)
    v = reader()
    theme = v["savedThemes"][0]["values"]
    ok("選的都寫進來", theme["grType"]["single_en"]["fontSize"] == 180 and theme["reverseTapZones"] is False and theme["pagingKeys"] == {"prev": ["k"], "next": ["ArrowRight", " "]} and c.app.settings.get("compare_gap") == 120 and c.app.settings.get("levels") == {"en": "A2"} and c.app.settings.get("script") == "hans", theme)
    ok("忽略的不動", theme["customTextColor"] == held["savedThemes"][0]["values"]["customTextColor"] and theme["leftRightPadding"] == 90)
    ok("多一套排版、多一份設定檔、多一個字型", theme["grType"]["sets"]["en"]["s1"]["name"] == "大字" and [t["name"] for t in v["savedThemes"]] == [mine_name, "睡前", "平板用的"] and [f["name"] for f in v["uploadedFonts"]] == ["我的楷書", "新字型"], [t["name"] for t in v["savedThemes"]])
    new_font = v["uploadedFonts"][1]["id"]
    kept = "async (id) => !!(await (await import('/web/reader/fonts.js')).fontOf(id))"
    ok("字型檔存進這個瀏覽器", js(kept, new_font))
    c.open(first)
    c.rest(300)
    ok("打開書就是新的樣子", js("Math.abs(parseFloat(getComputedStyle(F.ch.doc.querySelector('p gr-s, p')).fontSize) - 28.8) < 0.2") and js(VALUES)["grType"]["single_en"]["fontSize"] == 180)

    # ---- 復原：匯入之後另外改的留著 ----
    js("(() => { __cwfm.settings.leftRightPadding = 60; __gr.panel.apply(); })()")
    c.rest(500)
    shelf()
    undo = pg.locator(".s-set[open]").get_by_role("button", name="復原", exact=True)
    ok("書架上也看得到、按得到復原", undo.is_visible() and "給我的.json" in js("document.querySelector('.s-set[open]').innerText"))
    shot("shelf")
    js("window.__old = 1")
    undo.click()
    ok("復原後重新載入", until("!window.__old && document.readyState === 'complete'"))
    c.rest(300)
    theme = reader()["savedThemes"][0]["values"]
    ok("復原：匯入的都回來，另外改的留著", theme["leftRightPadding"] == 60 and theme["grType"]["single_en"]["fontSize"] == 150 and theme["reverseTapZones"] is True and c.app.settings.get("compare_gap") == 80 and [t["name"] for t in reader()["savedThemes"]] == [mine_name, "睡前"] and len(reader()["uploadedFonts"]) == 1, [theme["leftRightPadding"], theme["reverseTapZones"], c.app.settings.get("compare_gap"), [t["name"] for t in reader()["savedThemes"]], reader()["uploadedFonts"]])
    ok("復原：字型檔也拿掉", not js(kept, new_font) and js(kept, "cwfm-font-1"))

    # ---- 這台還沒調過：另外存一份，內建的不變 ----
    c.app.settings.update({"reader": {}})
    shelf()
    bring({**other, "items": {"text": it["text"], "turn": it["turn"], "color": it["color"]}})
    ok("沒調過的都是補入", {v[2] for v in js(LISTED).values()} == {"a"}, js(LISTED))
    bring_it()
    v = reader()
    ok("新增一份設定檔，之後打開的書都用它", len(v["savedThemes"]) == 1 and v["newBookProfile"]["text"] == f"theme:{v['savedThemes'][0]['id']}" and v["savedThemes"][0]["name"] == mine_name, v)
    c.open(first)
    c.rest(300)
    got = js(VALUES)
    ok("沒寫到的照內建的", got["grType"]["single_en"]["fontSize"] == 180 and got["customTextColor"] == "#123456" and got["tapZoneEnabled"] is True and got["autoHideToolbar"] is True and got["grType"]["single_zh"]["lineSpacing"] == 1.8, got)

    whole_text = js("""async () => { const { Look } = await import('/web/reader/share.js'), spec = (await (await fetch('/api/settings')).json()).spec;
      const { reader } = new Look({}, null, {}, spec).put({ turn: { flow: 'scrolled' } }, ''), g = reader.savedThemes[0].values.grType; return !!g && [g.single_en.fontSize, g.single_zh.lineSpacing]; }""")
    ok("只匯入別格：文字那一格沒寫到的照內建的", whole_text and whole_text[0] >= 70 and whole_text[1] == 1.8, whole_text)

    # ---- v1.1 匯出的舊檔 ----
    shelf()
    old = {"app": "graded-reader", "kind": "reading-settings", "format": 1, "profile": "以前的", "uploaded": [], "items": {"single_en": {"fontSize": 130}, "compare_en": {"fontSize": 110}, "single": {"leftRightPadding": 33}, "compare": {"compare_gap": 64}, "turn": {"reverseTapZones": True}}}
    bring(old)
    ok("以前匯出的十格也讀得進來", {k: v[2] for k, v in js(LISTED).items()} == {"text": "c", "layout": "c", "turn": "c"}, js(LISTED))
    bring_it()
    theme = reader()["savedThemes"][0]["values"]
    ok("以前匯出的寫得進去", theme["grType"]["single_en"]["fontSize"] == 130 and theme["grType"]["compare_en"]["fontSize"] == 110 and theme["leftRightPadding"] == 33 and c.app.settings.get("compare_gap") == 64, theme)

    # ---- 壞掉的、手改過的檔案 ----
    shelf()
    said = lambda: js("[...document.querySelectorAll('#set-bring ~ .gr-sm')].map((e) => e.textContent).join('')")
    for data, why in (("{", "這不是從這裡匯出的設定"), ("null", "這不是從這裡匯出的設定"), ({"app": "graded-reader", "kind": "別的", "items": {}}, "這不是從這裡匯出的設定"), ({**whole, "format": 2}, "先更新這裡的程式"), ({**whole, "items": {"turn": {"沒有這個": 1}}}, "沒有可以匯入的")):
        bring(data)
        ok(f"看不懂的檔案會說：{why}", why in said() and pg.locator(".gr-dialog[open]").count() == 1, said())
    evil = {"color": {"customTextColor": "red;} body{display:none", "customBackgroundColor": "#abcdef"}, "text": {"sets": {"en": {"single": {"name": "", "values": {"fontSize": 9999, "lineSpacing": 2.5}}}, "__proto__": {"a": 1}}, "use": {"single_en": "沒有"}}, "turn": {"flow": "constructor", "tapZoneWidthPx": "120"}, "keys": {"pagingKeys": {"prev": "x"}}, "layout": {"compare_ratio": 99}, "fonts": [{"name": "壞的", "format": "exe", "data": "x"}], "daily": {"review_day": 9999, "port": 1}, "沒有這格": 1}
    bring({**whole, "items": evil})
    text = js("[...document.querySelectorAll('.gr-dialog[open]')].at(-1).innerText")
    ok("不對的值跳過，寫出是哪幾項", all(n in text.split("看不懂")[-1] for n in ("大小", "文字顏色", "翻頁方式", "點擊區多寬", "翻頁的按鍵", "左邊佔幾 %", "一天幾個字")) and set(js(LISTED)) == {"text", "color"}, [text, js(LISTED)])
    before = reader()["savedThemes"][0]["values"]
    bring_it()
    theme = reader()["savedThemes"][0]["values"]
    ok("只有看得懂的寫進去", theme["grType"]["single_en"]["lineSpacing"] == 2.5 and theme["grType"]["single_en"]["fontSize"] == 130 and theme["customBackgroundColor"] == "#abcdef" and {k for k in theme if theme[k] != before.get(k)} <= {"grType", "customBackgroundColor"}, theme)

    # ---- 換章節時剛好換樣式（Windows 上偶發的紅字） ----
    c.open(first)
    n = len(c.errs)
    js("""async () => { const r = F.renderer, wait = () => new Promise(requestAnimationFrame);
      for (let k = 0; k < 6; k++) { const go = r.goTo({ index: k % 2 }); for (let i = 0; i < 12; i++) { r.setStyles(__gr.type.css(__cwfm.settings, () => '')); await wait(); } await go; } }""")
    js("""async () => { const r = F.renderer, d = r.getContents()[0].doc; r.setStyles(''); d.body.remove(); await new Promise((f) => requestAnimationFrame(() => requestAnimationFrame(f))); }""")
    c.rest(300)
    ok("換章節時換樣式：沒有內文就跳過", len(c.errs) == n, c.errs[n:][:2])
    c.open(first)


S, P = "share.js", "web/setfile.js"
MUTANTS = [
    ("", "", "", "什麼都沒改壞"),
    (S, ", pageFlipDebounceMs: num(0, 3000)", "", "設定檔裡的每一項都有分到"),
    (P, "for (const key of chosen) {\n      if (PLAIN", "for (const key of ALL) {\n      if (PLAIN", "只匯出勾的"),
    (P, "if (chosen.includes('secrets')) askKey", "if (false) askKey", "金鑰先問"),
    (P, "pick((k) => PLAIN[k]).map((k) => got[k])", "[]", "選的都寫進來"),
    (P, "const look = pick((k) => READING.includes(k))", "const look = Object.keys(got).filter((k) => READING.includes(k))", "忽略的不動"),
    (P, "if (!(d.format <= FORMAT))", "if (false)", "先更新這裡的程式"),
    (P, "return d.kind === OLD ? older(d) : d;", "return d;", "以前匯出的十格"),
    (P, "for (const id of (await api('POST', '/api/setfile/undo', {})).fonts ?? []) await dropFont(id);", "await api('POST', '/api/setfile/undo', {});", "字型檔也拿掉"),
    (P, "off: seen[k].state === 's' ? tr`跟這台一樣` : ''", "off: ''", "都一樣：不能按"),
    (S, "if (check.ok(got[k])) good[k]", "if (check.ok(got[k]) || k === 'customTextColor') good[k]", "不對的值跳過"),
    (S, "values: { ...plain(), ...patch }", "values: patch", "沒寫到的照內建的"),
    (S, "back.themes[theme.id] = ", "", "復原：匯入的都回來"),
    (S, ".filter(([k, v]) => !same(v, theme.values[k])));", ");", "復原：匯入的都回來"),
    ("ui/gr-ui.js", "const v = !all(); for (const x of some) if (v) on.add(x.key); else on.delete(x.key); }, some.length", "}, some.length", "大類一按"),
    ("web/vendor/reader.js", "if (this.#Os?.document?.body) this.#kd.style.background = dd(this.#Os.document);", "this.#kd.style.background = dd(this.#Os.document);", "沒有內文就跳過"),
]


def mutants():
    only = [x for x in os.environ.get("ONLY", "").split("|") if x]
    for k, (file, _, _, want) in caught.left(enumerate(MUTANTS), lambda x: x[1]):
        if k and only and want not in only:
            continue
        out = subprocess.run([sys.executable, __file__, ENGINES[0]], capture_output=True, text=True, env={**os.environ, "MUTANT": str(k)}).stdout
        fails = [line for line in out.splitlines() if line.startswith("FAIL")]
        hit = any(want in f for f in fails) if k else not fails and "全部通過" in out
        caught.mark(MUTANTS[k], hit)
        check(f"反證 {'抓到' if hit else '沒抓到'} {file} {want}", hit, (fails or [out[-300:]])[:3])


if __name__ == "__main__":
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    if "--mutants" in sys.argv:
        mutants()
    else:
        k = int(os.environ.get("MUTANT", 0))
        with sync_playwright() as pw:
            for name in ENGINES:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
                    c = Case(pw, name, pathlib.Path(t), MUTANTS[k] if k else None)
                    try:
                        run(c)
                        errs = [e for e in c.errs if "/api/calibre/books" not in e and "/api/setfile/put" not in e]  # 測試沒有書庫；密碼故意打錯一次
                        c.ok("沒有錯誤訊息", not errs, errs[:4])
                    except Exception as e:  # noqa: BLE001 — 前面找到的問題要留著
                        c.ok("測試中斷", False, str(e)[:500])
                    finally:
                        c.close()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
