"""閱讀頁的設定面板：分類、四組排版、搬舊設定、搜尋。
python3 tests/test_panel.py [引擎…] [--shots 資料夾]；--mutants 逐條改壞（只用第一種引擎，ONLY="名稱|名稱" 只跑幾個）。"""
import os
import pathlib
import re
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

OLD = {"fontFamily": "", "fontSize": 130, "letterSpacing": 0.1, "lineSpacing": 1.7, "justify": False, "hyphenate": False, "disableLigatures": True}
TYPE = "__cwfm.settings.grType"
# 第一個英文段落、第一個中文段落實際排出來的樣子：[字級, 兩行之間的距離]
LOOK = """(where) => {
  const doc = where === 'compare' ? F.cmp.doc : F.ch.doc, out = { en: [0, 0, '0px'], zh: [0, 0, '0px'] };
  for (const [k, sel] of [['en', where === 'compare' ? 'gr-cell[data-side=original] p' : 'p:not(.gr-zh)'], ['zh', '.gr-zh']]) {
    for (const p of doc.querySelectorAll(sel)) {
      const root = p.querySelector('gr-p') ?? p, t = root.querySelector('gr-s') ?? root, s = doc.defaultView.getComputedStyle(t), size = parseFloat(s.fontSize), mids = [], rows = [];
      let left;
      const w = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT), r = doc.createRange();
      for (let n = w.nextNode(); n; n = w.nextNode()) { r.selectNodeContents(n); for (const x of r.getClientRects()) if (x.width > 3) { left ??= x.left; if (Math.abs(x.left - left) < 640) mids.push((x.top + x.bottom) / 2); } } // 接到下一欄的不算
      for (const y of mids.sort((a, b) => a - b)) if (!rows.length || y - rows.at(-1) > size * 0.6) rows.push(y);
      const gaps = rows.slice(1).map((y, i) => y - rows[i]);
      if (gaps.length < 2 || p.querySelector('img,sup,gr-big')) continue;
      out[k] = [parseFloat(s.fontSize), gaps.sort((a, b) => a - b)[gaps.length >> 1], s.letterSpacing];
      break;
    }
  }
  return out;
}"""


def tasks():
    rows = re.findall(r"^\| (.+?) \| (.+?) \| (.+?) \|$", (ROOT / "docs/設定分類.md").read_text(encoding="utf-8"), re.M)
    return [r for r in rows if r[0] != "想法"]


def run(c):
    pg, js, ok, until = c.pg, c.js, c.ok, c.until
    c.app.engine.start()
    # 舊版留下的設定：只有一組排版，存在設定檔裡
    values = {**OLD, "flow": "paginated", "horizontalSizeMode": "content", "verticalSizeMode": "content", "targetContentWidthPx": 640, "targetContentHeightPx": 600, "maxColumnCount": 1, "autoHideToolbar": False,
              "activeColorTheme": "light", "customTextColor": "#111111", "customBackgroundColor": "#fafafa", "customTextColorEnabled": True, "customBackgroundColorEnabled": True}
    c.app.settings.update({"mode": "original", "single": "original", "reader": {**OLD, "savedThemes": [{"id": "old", "name": "我的", "values": values}], "newBookProfile": {"text": "theme:old"}, "uploadedFonts": [], "fontNameHistory": []}})
    c.open(c.add(fx.rich_epub(c.tmp / "a.epub", unique=True)))
    until("F.ch?.paras?.length > 0")
    c.rest(500)

    FLAT = """(() => { const { sets, use, ...flat } = __cwfm.settings.grType; return flat; })()"""
    got = js(FLAT)
    old_zh, old_en = {**OLD, "fontFamily": "霞鶩文楷"}, {**OLD, "fontFamily": "Source Serif 4"}
    ok("舊設定搬到四組，沒選過字型的換成內建的", got == {"single_en": old_en, "single_zh": old_zh, "compare_en": old_en, "compare_zh": old_zh, "font": 3}, got)
    ok("其他舊設定照舊", js("[__cwfm.settings.targetContentWidthPx, __cwfm.settings.customBackgroundColor]") == [640, "#fafafa"])
    was = js(LOOK, "single")["en"]
    ok("看起來跟更新前一樣", abs(was[0] - 20.8) < 0.1 and abs(was[1] - 20.8 * 1.7) <= 1.5, was)

    def panel(key=None):
        if not js("!!document.querySelector('.cwfm-settings-panel.cwfm-open')"):
            pg.mouse.move(400, 3)
            c.rest(300)
            pg.locator('.cwfm-toolbar-top button:is([title="設定"],[aria-label="設定"])').click()
            c.rest(200)
        if key:
            pg.locator(f'.gr-side .gr-sides-item[data-at="{key}"]').click()
        c.rest(100)

    def close():
        pg.locator(".cwfm-open .gr-side-head .gr-icon").click()
        c.rest(250)

    seg = lambda name: pg.locator(".read-head:visible").get_by_role("button", name=name, exact=True)
    now = lambda: js("__gr.panel.now.join('_')")
    box = lambda key: pg.locator(f'.cwfm-settings-panel [data-setting="{key}"] [role=spinbutton]')

    def put(key, v):
        box(key).fill(str(v))
        box(key).press("Enter")
        c.rest(350)

    # ---- 分類 ----
    panel()
    names = js("[...document.querySelectorAll('.gr-side .gr-sides-item')].map((e) => e.textContent.trim())")
    ok("分類", names == ["文字", "版面", "顏色", "翻頁", "顯示與隱藏", "快速鍵", "改寫與翻譯", "查字", "設定檔", "關於"], names)
    ok("打開停在文字、正在看的那一種", js("document.querySelector('.gr-side .gr-sides-item[aria-current=true]').dataset.at") == "gr_text" and now() == "single_en", now())
    keys = js("[...document.querySelectorAll('.cwfm-settings-panel [data-setting]')].map((e) => e.dataset.setting)")
    ok("設定沒有重複、沒有少", len(keys) == len(set(keys)) and len(keys) >= 31, [len(keys), len(set(keys))])
    find = pg.get_by_label("找設定")
    bad = []
    for think, word, where in tasks():
        find.fill(word)
        hits = js("[...document.querySelectorAll('.gr-hit')].map((e) => e.lastChild.textContent.split('・')[0])")
        if where not in hits:
            bad.append([think, word, where, hits])
    ok(f"{len(tasks())} 個想法都找得到", not bad and len(tasks()) >= 30, bad)
    find.fill("行距")
    c.rest(80)
    if SHOTS:
        pg.screenshot(path=str(SHOTS / f"panel_find_{c.name}.png"))
    find.press("Enter")
    c.rest(300)
    ok("搜尋按 Enter 就到那一項", js("!!document.querySelector('[data-setting=lineSpacing]')?.offsetParent"))
    find.fill("上下邊距")
    find.press("Enter")
    c.rest(200)
    ok("對照才有的設定會切到對照", now().startswith("compare") and js("!!document.querySelector('[aria-label=上下邊距]')?.offsetParent"), now())
    find.fill("沒有這種東西")
    ok("找不到會說", "找不到" in js("document.querySelector('.gr-find-list').textContent"))
    find.press("Escape")
    ok("Esc 先清掉搜尋，不關面板", find.input_value() == "" and js("!!document.querySelector('.cwfm-settings-panel.cwfm-open') && document.querySelector('.gr-side .gr-sides-item').offsetParent !== null"))

    # ---- 四組各記各的 ----
    panel("gr_text")
    seg("單頁").click()
    seg("English").click()
    put("fontSize", 160)
    put("lineSpacing", 2)
    a = js(LOOK, "single")["en"]
    ok("改單頁的英文，馬上看得到", abs(a[0] - 25.6) < 0.1 and abs(a[1] - 51.2) <= 1.5, a)
    g = js(TYPE)
    ok("其他三組不動", g["single_zh"] == g["compare_zh"] == old_zh and g["compare_en"] == old_en and g["single_en"]["fontSize"] == 160, g)
    seg("中文").click()
    c.rest(100)
    ok("換成中文，畫面不跟著變", js(LOOK, "single")["en"] == a and box("fontSize").input_value() == "130", box("fontSize").input_value())
    ok("沒看到這一種時會說，可以切過去", "單頁的「中文」" in js("document.querySelector('.read-here').innerText"))
    put("fontSize", 200)
    put("lineSpacing", 1.4)
    put("letterSpacing", 0.3)
    ok("改中文不影響正在看的英文", js(LOOK, "single")["en"] == a, js(LOOK, "single"))
    pg.locator(".read-here:visible").get_by_role("button", name="切過去").click()
    until("F.mode === 'zh' && !!F.ch.doc.querySelector('.gr-zh')", 10)
    if js("F.pending('zh').length > 0"):  # 剛翻好的要點一下才換
        until("F.waiting('zh')", 10)
        js("F.replace(null)")
    c.rest(700)
    z = js(LOOK, "single")["zh"]
    ok("單頁中文：大小、行距、字距", abs(z[0] - 32) < 0.2 and abs(z[1] - 44.8) <= 1.5 and abs(float(z[2][:-2]) - 9.6) < 0.05, z)
    ok("切過去之後就說看得到", "馬上看得到" in js("document.querySelector('.read-here').innerText"))
    if SHOTS:
        pg.screenshot(path=str(SHOTS / f"panel_zh_{c.name}.png"))

    # ---- 對照 ----
    seg("對照").click()
    put("fontSize", 110)
    ok("改的是對照的中文", js(f"{TYPE}.compare_zh.fontSize") == 110 and js(f"{TYPE}.single_zh.fontSize") == 200)
    pg.locator(".read-here:visible").get_by_role("button", name="切過去").click()
    until("F.cmp.on && !!F.cmp.start && F.cmp.doc.querySelectorAll('.gr-zh').length > 0", 10)
    c.rest(700)
    ok("切過去：對照、而且有一邊是中文", js("F.mode") == "compare" and "zh" in js("F.settings.compare_left + F.settings.compare_right"))
    both = js(LOOK, "compare")
    ok("對照的中文用自己那一組", abs(both["zh"][0] - 17.6) < 0.2 and abs(both["zh"][1] - 17.6 * 1.7) <= 1.5, both)
    pg.get_by_role("group", name="左邊放什麼").count()
    js("F.setSides('original', 'zh')")
    until("!!F.cmp.doc.querySelector('gr-cell[data-side=original] p')")
    c.rest(300)
    both = js(LOOK, "compare")
    ok("對照的英文用自己那一組，不是單頁那一組", abs(both["en"][0] - 20.8) < 0.2 and abs(both["en"][1] - 20.8 * 1.7) <= 1.5, both)
    inside = js("(() => { const p = F.cmp.page.getBoundingClientRect(); return [...F.cmp.page.querySelectorAll('gr-row')].every((r) => r.getBoundingClientRect().bottom <= F.cmp.top + F.cmp.height + 1); })()")
    ok("放大之後字沒有排到頁外", inside)
    panel("gr_layout")
    if now().startswith("single"):
        seg("對照").click()
    top = js("F.cmp.top")
    for _ in range(12):
        pg.get_by_role("button", name="上下邊距：增加", exact=True).click()
    c.rest(300)
    ok("對照的上下邊距", js("F.cmp.top") == 96 and top != 96, [top, js("F.cmp.top")])
    if SHOTS:
        pg.screenshot(path=str(SHOTS / f"panel_compare_{c.name}.png"))

    # ---- 套用到另一種、還原 ----
    panel("gr_text")
    seg("對照").click()
    seg("中文").click()
    pg.locator(".gr-sets").get_by_role("button", name="平常").click()
    c.rest(300)
    g = js(TYPE)
    ok("單頁的中文也用這一組", g["single_zh"] == g["compare_zh"] and g["single_en"]["fontSize"] == 160, g)
    pg.locator(".read-ends").get_by_role("button", name="還原").click()
    c.rest(400)
    g = js(TYPE)
    ok("用同一套的兩頁一起還原，別的語言不動", g["compare_zh"]["lineSpacing"] == 1.8 and g["compare_zh"]["letterSpacing"] == 0.2 and g["single_zh"] == g["compare_zh"] and g["single_en"]["fontSize"] == 160, g)
    ok("控制項跟著變", box("lineSpacing").input_value() == "1.8", box("lineSpacing").input_value())

    # ---- 另存一套、改名、移除、復原 ----
    tiles = lambda: js("[...document.querySelectorAll('[aria-label=這一頁用哪一套] .gr-set')].map((b) => [b.querySelector('.gr-set-name').textContent, b.getAttribute('aria-pressed')])")
    was, before = js(f"{TYPE}.compare_zh.fontSize"), tiles()
    pg.locator("[aria-label=這一頁用哪一套] .gr-set").last.click()
    pg.locator(".gr-kit:visible input").fill("睡前大字")
    pg.locator(".gr-kit:visible input").press("Enter")
    box("fontSize").fill("210")
    box("fontSize").press("Enter")
    c.rest(300)
    ok("另存一套馬上用它，名稱自己取", len(tiles()) == len(before) + 1 and ["睡前大字", "true"] in tiles(), tiles())
    ok("另存的是抄一份，改它不動原本的", js(f"{TYPE}.compare_zh.fontSize") == 210 and js(f"{TYPE}.single_zh.fontSize") == was, js(TYPE))
    seg("單頁").click()
    pg.locator(".gr-sets").get_by_role("button", name="睡前大字").click()
    c.rest(200)
    ok("單頁也能用同一套", js(f"{TYPE}.single_zh.fontSize") == 210)
    pg.locator(".gr-kit:visible .gr-btn").click()
    c.rest(200)
    ok("移除的那一套，另一頁也換成剩下的", js(f"{TYPE}.single_zh.fontSize") == was and js(f"{TYPE}.compare_zh.fontSize") == was and len(tiles()) == len(before), js(TYPE))
    pg.locator(".gr-kit:visible .gr-btn").click()
    c.rest(200)
    ok("復原：兩頁都換回來", js(f"{TYPE}.single_zh.fontSize") == 210 and js(f"{TYPE}.compare_zh.fontSize") == 210 and ["睡前大字", "true"] in tiles(), tiles())
    pg.locator(".gr-sets").get_by_role("button", name="平常").click()
    seg("對照").click()
    pg.locator(".gr-sets").get_by_role("button", name="平常").click()
    c.rest(200)
    g = js(TYPE)

    # ---- 關掉再開、還原這次調整 ----
    close()
    until("true")
    c.rest(300)
    saved = c.app.settings.get("reader")["savedThemes"][0]["values"]["grType"]
    ok("存進設定檔", saved == g, saved)
    pg.reload()
    until("!!window.__gr?.flow?.cmp?.start", 10)
    pg.evaluate("window.F = __gr.flow")
    c.rest(600)
    ok("重新打開：四組都在", js(TYPE) == g, js(TYPE))
    ok("重新打開：對照就是對照那一組", abs(js(LOOK, "compare")["en"][0] - 20.8) < 0.2, js(LOOK, "compare"))
    panel()
    ok("在對照打開：停在對照", now().startswith("compare"), now())
    seg("單頁").click()
    seg("English").click()
    put("fontSize", 90)
    pg.locator(".cwfm-open .gr-side-head").get_by_role("button", name="還原這次", exact=True).click()
    c.rest(400)
    ok("〔還原這次〕四組都回來", js(TYPE) == g and box("fontSize").input_value() == "160", [js(TYPE)["single_en"], box("fontSize").input_value()])
    close()
    pg.mouse.move(400, 3)
    c.rest(300)
    js("F.setMode('original')")
    c.rest(800)
    a2 = js(LOOK, "single")
    ok("回到單頁就是單頁那一組", abs(a2["en"][0] - 25.6) < 0.1, a2)

    js("__gr.panel.pick(['compare', 'zh'])")
    panel()
    ok("換過模式再打開：停在現在的", now() == "single_en", now())
    close()

    # ---- 左右點擊區蓋到字 ----
    js("(() => { const s = __cwfm.settings; s.tapZoneEnabled = true; s.tapZoneWidthPx = 120; s.reverseTapZones = false; s.targetContentWidthPx = 640; __gr.panel.reread(); __gr.panel.apply(); })()")
    c.rest(400)
    panel("gr_turn")
    alert = pg.locator(".gr-alert:visible")
    c.rest(500)
    b = js("F.blanks()")
    real = js("""(() => { const f = F.ch.doc.defaultView.frameElement.getBoundingClientRect(), r = F.ch.doc.createRange(); let left = 1e9;
      for (const p of F.ch.els) { r.selectNodeContents(p); for (const x of r.getClientRects()) if (x.width > 3 && x.left + f.left > 0 && x.right + f.left < innerWidth) left = Math.min(left, x.left + f.left); } return left })()""")
    ok("留白量得準", abs(b["single"] - real) <= 2 and b["compare"] == js("F.settings.compare_margin"), [b, real])
    text = alert.inner_text() if alert.count() else ""
    ok("點擊區蓋到對照的字：跳警告，單頁沒蓋到就不提", "對照 48 px" in text and "單頁" not in text, text)
    if SHOTS:
        alert.scroll_into_view_if_needed()
        pg.screenshot(path=str(SHOTS / f"panel_alert_{c.name}.png"))
    panel("gr_layout")
    seg("對照").click()
    ok("調留白的地方也有警告", alert.count() == 1, alert.count())
    panel("gr_turn")
    if alert.count():
        alert.get_by_role("button", name="自動修正").click()
    c.rest(600)
    ok("自動修正：縮到不超過留白，警告不見", js("__cwfm.settings.tapZoneWidthPx") == 45 and js("document.querySelector('.cwfm-tap-left').offsetWidth") == 45 and not alert.count() and box("tapZoneWidthPx").input_value() == "45", [js("__cwfm.settings.tapZoneWidthPx"), alert.count(), box("tapZoneWidthPx").input_value()])
    put("tapZoneWidthPx", 300)
    c.rest(500)
    text = alert.inner_text() if alert.count() else ""
    ok("自己再調寬，馬上又提醒（這次兩種都蓋到）", "單頁" in text and "對照" in text, text)
    pg.locator('[data-setting="tapZoneEnabled"] .gr-sw').click()
    c.rest(600)
    ok("不用點擊區時不提醒", not js("__cwfm.settings.tapZoneEnabled") and not alert.count(), [js("__cwfm.settings.tapZoneEnabled"), alert.count()])
    panel("gr_show")
    pg.get_by_role("button", name="在「翻頁」").click()
    c.rest(200)
    ok("「顯示與隱藏」也找得到左右點擊區", js("!!document.querySelector('[data-setting=tapZoneVisible]')?.offsetParent"))
    js("(() => { const s = __cwfm.settings; s.tapZoneEnabled = true; s.tapZoneWidthPx = 45; __gr.panel.reread(); __gr.panel.apply(); })()")
    close()

    # ---- 色塊與翻頁時的箭頭各自開關 ----
    panel("gr_turn")
    flip = lambda key: pg.locator(f'[data-setting="{key}"] .gr-sw')
    stopped = lambda key: flip(key).get_attribute("aria-disabled") == "true"
    state = lambda: js("[__cwfm.settings.tapZoneVisible, __cwfm.settings.pageFlipAnimEnabled, document.querySelector('.cwfm-tap-right').classList.contains('cwfm-tap-visible')]")
    js("(() => { const s = __cwfm.settings; s.tapZoneVisible = true; s.pageFlipAnimEnabled = true; __cwfm.refreshSettingsPanel(); __gr.panel.apply(); })()")
    c.rest(200)
    ok("色塊顯示的時候，箭頭的開關照樣能按", not stopped("pageFlipAnimColor"))
    drawn = """async () => { const at = F.arrowAt("right"), zone = { left: innerWidth - at.blank, width: at.blank, top: 0, height: at.y * 2 }; document.querySelector('.cwfm-tap-right').click(); let most = 0;
      for (let k = 0; k < 40; k++) { await new Promise(requestAnimationFrame); const a = document.querySelector('.cwfm-page-anim'); if (!a) continue;
        const d = a.width / innerWidth, x = a.getContext('2d').getImageData(zone.left * d, (zone.top + zone.height / 2 - 30) * d, Math.max(1, zone.width * d), 60 * d).data; let n = 0; for (let i = 3; i < x.length; i += 4) n += x[i] > 20; most = Math.max(most, n); } return most; }"""
    ok("色塊顯示、箭頭也開：翻頁會閃箭頭，不會兩個箭頭疊在一起", js(drawn) > 20 and js("getComputedStyle(document.querySelector('.cwfm-tap-chevron')).display") == "none")
    flip("tapZoneVisible").click(force=True)
    c.rest(200)
    ok("只關色塊，箭頭還開著", state() == [False, True, False] and js(drawn) > 20, state())
    flip("pageFlipAnimColor").click(force=True)
    c.rest(200)
    flip("tapZoneVisible").click(force=True)
    c.rest(700)
    ok("只關箭頭，色塊還在", state() == [True, False, True] and js(drawn) == 0, state())
    flip("pageFlipAnimColor").click(force=True)
    flip("tapZoneEnabled").click(force=True)
    c.rest(700)
    ok("關掉點左右翻頁：兩個都沒有作用", stopped("tapZoneVisible") and stopped("pageFlipAnimColor") and not state()[2] and js(drawn) == 0, state())
    flip("tapZoneEnabled").click(force=True)
    c.rest(200)
    ok("再打開就照原本的", state() == [True, True, True], state())
    js("F.view.goLeft()")
    close()

    # ---- iPad 全螢幕：系統的時間和三個小圓點疊在最上面 24 px ----
    TOPS = """(() => { const y = (s) => Math.min(...[...document.querySelectorAll(s)].filter((e) => e.offsetWidth).map((e) => e.getBoundingClientRect().top)), f = F.ch.doc.defaultView.frameElement.getBoundingClientRect();
      let text = 1e9; const r = F.ch.doc.createRange(); for (const p of F.ch.els) { r.selectNodeContents(p); for (const x of r.getClientRects()) if (x.width > 3 && x.left + f.left > 0 && x.right + f.left < innerWidth) text = Math.min(text, x.top + f.top); }
      return { buttons: y('.cwfm-toolbar-top button'), bar: document.querySelector('.cwfm-toolbar-top-bg').getBoundingClientRect().bottom, text, page: parseFloat(F.renderer.getAttribute('margin')) }; })()"""
    for hides in (False, True):
        for size in (640, 690):
            pg.set_viewport_size({"width": 1024, "height": size})
            js("(h) => { const s = __cwfm.settings; s.autoHideToolbar = h; s.targetContentHeightPx = 900; document.documentElement.classList.toggle('cwfm-ipad-fs', true); document.dispatchEvent(new Event('fullscreenchange')); document.documentElement.classList.add('cwfm-ipad-fs'); __gr.panel.apply(); }", hides)
            c.rest(900)
            t = js(TOPS)
            ok(f"iPad 全螢幕（工具列{'會收' if hides else '一直在'}、高 {size}）：按鈕和字都讓開", t["buttons"] >= 26 and t["bar"] >= 71 and min(t["text"], t["page"]) >= (24 if hides else 80), t)
    js("(() => { __cwfm.settings.targetContentHeightPx = 590; __gr.panel.apply(); })()")  # 上下原本留 50：放得下 48 的工具列
    c.rest(900)
    t = js(TOPS)
    ok("iPad 全螢幕（工具列會收，留白原本放得下工具列）：叫出來不會蓋到第一行", min(t["text"], t["page"]) >= t["bar"] >= 71, t)
    if SHOTS:
        pg.mouse.move(400, 30)
        c.rest(300)
        pg.screenshot(path=str(SHOTS / f"panel_ipad_{c.name}.png"))
    js("(() => { document.documentElement.classList.remove('cwfm-ipad-fs'); __cwfm.settings.autoHideToolbar = false; __gr.panel.apply(); })()")
    pg.set_viewport_size({"width": 1100, "height": 800})
    c.rest(600)

    # ---- 內建的字型 ----
    face = lambda n: js("(n) => F.ch.doc.fonts.check(`16px ${JSON.stringify(n)}`, '中') && [...F.ch.doc.fonts].some((f) => f.family.includes(n) && f.status === 'loaded')", n)
    c.button("中文")
    ok("中文用霞鶩文楷，字型檔真的載入了", until("[...F.ch.doc.fonts].some((f) => f.family.includes('霞鶩文楷') && f.status === 'loaded')", 10) and face("霞鶩文楷"), js("[...F.ch.doc.fonts].map((f) => [f.family, f.status])"))
    c.rest(500)
    c.shot("9_wenkai")
    panel("gr_text")
    seg("中文").click()
    chip = lambda t: pg.locator('[data-setting="font"] .gr-set').filter(has_text=t).first
    ok("字型裡有內建的，而且選著", chip("霞鶩文楷").get_attribute("aria-pressed") == "true")
    c.shot("10_font_panel")
    pg.locator('[data-setting="font"] .gr-set').first.click()
    ok("可以改回不指定", until(f"{TYPE}.single_zh.fontFamily === ''"))
    c.rest(800)
    close()
    c.open(int(pg.url.rsplit("/", 1)[1].split("#")[0]))
    c.rest(500)
    ok("選了不指定，重新打開不會又換回來", js(f"{TYPE}.single_zh.fontFamily") == "" and js(f"{TYPE}.compare_zh.fontFamily") == "", js(TYPE))

    ok("上一版的設定：只補英文，選過不指定的中文、選過字型的英文不動", js("""async () => { const { Type } = await import('/web/reader/type.js'), t = new Type(), g = { font: 1 };
      for (const k of ['single_en', 'single_zh', 'compare_en', 'compare_zh']) g[k] = { fontFamily: k === 'compare_en' ? 'Mine' : '' };
      t.migrate({ savedThemes: [{ values: { grType: g } }] }); return [g.single_en.fontFamily, g.single_zh.fontFamily, g.compare_en.fontFamily, g.font]; }""") == ["Source Serif 4", "", "Mine", 3])
    ok("上一版自動給的 Schola 換成新預設，選過不指定的不動，做過就不再換", js("""async () => { const { Type } = await import('/web/reader/type.js'), t = new Type(), all = [];
      for (const font of [2, 3]) { const g = { font }; for (const k of ['single_en', 'single_zh', 'compare_en', 'compare_zh']) g[k] = { fontFamily: k === 'compare_en' ? '' : 'TeX Gyre Schola' };
        t.migrate({ savedThemes: [{ values: { grType: g } }] }); all.push(g.single_en.fontFamily, g.compare_en.fontFamily, g.single_zh.fontFamily); }
      return all; }""") == ["Source Serif 4", "", "TeX Gyre Schola", "TeX Gyre Schola", "", "TeX Gyre Schola"])
    real = lambda n: until(f"[...F.ch.doc.fonts].filter((f) => f.family.includes('{n}') && f.status === 'loaded').map((f) => f.style + (+f.weight > 500 || f.weight === 'bold' ? 'b' : '')).sort().join() === 'italic,normal,normalb'", 10)
    faces = lambda: js("[...F.ch.doc.fonts].map((f) => [f.family, f.weight, f.style, f.status])")
    c.button("原文")
    ok("英文用 Source Serif 4，斜體、粗體有自己的檔", real("Source Serif 4"), faces())
    c.rest(500)
    c.shot("11_source_serif")
    panel("gr_text")
    seg("English").click()
    chip("TeX Gyre Schola").click()
    ok("換成 TeX Gyre Schola，畫面跟著換", real("TeX Gyre Schola") and js("getComputedStyle(F.ch.doc.querySelector('p')).fontFamily").find("TeX Gyre Schola") >= 0, faces())
    c.shot("12_schola")
    # 中英文都有的等寬字型：三種檔都到，斜體裡的中文是正的（跟正體一樣的字，不是系統的字）
    chip("JetBrains Maple Mono").click()
    maple = lambda: js("[...F.ch.doc.fonts].filter((f) => f.family.includes('Maple') && f.status === 'loaded').map((f) => f.style + f.weight)")
    c.until("['normal', 'italic'].every((k) => [...F.ch.doc.fonts].some((f) => f.family.includes('Maple') && f.status === 'loaded' && f.style === k))", 15)
    ok("JetBrains Maple Mono：正的、斜的都載得進來", any(x.startswith("normal") for x in maple()) and any(x.startswith("italic") for x in maple()), maple())
    same = js("""async () => { const d = F.ch.doc, ink = async (style, font) => { await d.fonts.load(`${style} 40px ${font}`, '國a'); const c = d.createElement('canvas'), g = c.getContext('2d'); c.width = c.height = 60; g.font = `${style} 40px ${font}`; g.fillText('國', 5, 45); return [...g.getImageData(0, 0, 60, 60).data].join(); };
      const m = '"JetBrains Maple Mono"'; return [await ink('normal', m) === await ink('italic', m), await ink('normal', m) !== await ink('normal', 'serif')]; }""")
    ok("JetBrains Maple Mono：斜體裡的中文用正的那一檔", same == [True, True], same)
    c.shot("13_maple")
    chip("TeX Gyre Schola").click()
    close()

    # ---- 上傳的字型 ----
    font = subprocess.run(["fc-match", "-f", "%{file}", "DejaVu Sans:style=Book"], capture_output=True, text=True).stdout if os.name == "posix" else ""
    if font.endswith(".ttf"):
        panel("gr_text")
        seg("中文").click()
        pg.locator('.cwfm-settings-panel [data-setting="font"] input[type="file"]').set_input_files(font)
        until("__cwfm.settings.uploadedFonts.length === 1")
        name = js("__cwfm.settings.uploadedFonts[0].name")
        pg.locator('[data-setting="font"] .gr-set', has_text=name).first.click()
        until("[...F.ch.doc.querySelectorAll('style')].some((s) => s.textContent.includes('@font-face{'))", 5)
        ok("上傳的字型只給中文用", js(f"{TYPE}.single_zh.fontFamily") == name and js(f"{TYPE}.single_en.fontFamily") == "TeX Gyre Schola" and js("[...F.ch.doc.querySelectorAll('style')].some((s) => s.textContent.includes('@font-face{'))"))
        seg("English").click()
        js("""(() => { const s = __cwfm.settings; s.uploadedFonts[0].name = '新名字'; __gr.panel.apply(); })()""")
        ok("字型改名，其他組跟著改", js(f"{TYPE}.single_zh.fontFamily") == "新名字")
        close()


MUTANTS = [
    ("", "", "", "什麼都沒改壞"),
    ("type.js", "if (values && !values.grType) values.grType", "if (false) values.grType", "測試中斷"),
    ("type.js", "Object.assign(this.#group(grType, this.editing), pick(settings));", "for (const g of GROUPS) Object.assign(grType[g], pick(settings));", "其他三組不動"),
    ("type.js", "if (this.#live !== grType) { this.load(settings); return; }", "", "〔還原這次〕"),
    ("type.js", "${me} gr-p{display:block;font", "${me} gr-p{font", "單頁中文：大小、行距"),
    ("type.js", "font-size:${zh.fontSize / base.fontSize}em", "font-size:${zh.fontSize / 100}em", "單頁中文：大小、行距"),
    ("type.js", "done < n)", "true)", "重新打開不會又換回來"),
    ("type.js", "done < n)", "!done)", "上一版的設定"),
    ("type.js", "done < LAST && was", "false && was", "上一版自動給的 Schola"),
    ("type.js", "font-style:italic;${EAST}", "font-style:italic;${WEST}", "斜體裡的中文用正的那一檔"),
    ("type.js", "${look}${src}", "${src}", "斜體、粗體有自己的檔"),
    ("type.js", "if (values) this.#first(values.grType);", "", "舊設定搬到四組"),
    ("type.js", "/web/fonts/${file}", "/web/font/${file}", "字型檔真的載入了"),
    ("type.js", "if (name !== was) for", "if (false) for", "字型改名"),
    ("compare.js", "body.classList.add('gr-zh');", "", "對照的中文用自己那一組"),
    ("compare.js", "const top = (edge && Math.max(edge, clear(window.__cwfm.settings.autoHideToolbar, edge))) ||", "const top =", "對照的上下邊距"),
    ("flow.js", "if (was !== now && of(was) !== of(now)) this.mod.restyle();", "", "對照的英文用自己那一組"),
    ("panel.js", "    this.pick(this.seen());\n    this.sides.go('gr_text', false);", "    this.sides.go('gr_text', false);", "換過模式再打開"),
    ("panel.js", "if (type.editing !== group) { type.edit(this.settings, group); this.reread(); }", "if (type.editing !== group) type.edit(this.settings, group);", "換成中文，畫面不跟著變"),
    ("setup.js", "for (const kind of ['input', 'change', 'click']) panel.panel.addEventListener(kind, wideSoon);", "", "馬上又提醒"),
    ("setup.js", "Math.floor(blank / WIDE_STEP) * WIDE_STEP", "Math.ceil(blank / WIDE_STEP) * WIDE_STEP", "自動修正"),
    ("flow.js", "if (r.width < 20 || a < -1 || b > innerWidth + 1) continue;", "", "留白量得準"),
    ("bridge.js", "? STATUS_PX : 0", "? 0 : 0", "iPad 全螢幕（工具列一直在"),
    ("web/read.css", "html.cwfm-ipad-fs .cwfm-toolbar-top{padding-top:calc(8px + var(--gr-status))}", "", "iPad 全螢幕"),
    ("sets.js", "type.choose(settings, group, id); redo(); }", "redo(); }", "單頁的中文也用這一組"),
    ("type.js", "all[id] = { name, values: { ...this.#group(settings.grType, group) } };", "all[id] = { name, values: this.#group(settings.grType, group) };", "另存的是抄一份，改它不動原本的"),
    ("type.js", "if (used === id && group.split('_')[1] === lang)", "if (used === id && group.split('_')[1] === lang && group === this.editing)", "移除的那一套，另一頁也換成剩下的"),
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
                        c.ok("沒有錯誤訊息", not c.errs, c.errs[:4])
                    except Exception as e:  # noqa: BLE001 — 前面找到的問題要留著
                        c.ok("測試中斷", False, str(e)[:500])
                    finally:
                        c.close()
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
