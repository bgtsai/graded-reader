"""閱讀設定的匯出與匯入：勾選、匯入前列出會改什麼、只寫勾的、復原、壞掉的檔案；換章節時換樣式不會出錯。
python3 tests/test_share.py [引擎…] [--shots 資料夾]；--mutants 逐條改壞（只用第一種引擎，ONLY="名稱|名稱" 只跑幾個）。"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).parent)]
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402

CELLS = ["single_en", "single_zh", "compare_en", "compare_zh", "single", "compare", "color", "turn", "show", "keys"]
VALUES = "__gr.panel.profile.values()"
OWN = "Object.fromEntries(Object.entries(F.settings).filter(([k]) => /^(compare_(ratio|gap|margin|edge|dim)|key_)/.test(k)))"
TYPE = "__cwfm.settings.grType"
LISTED = """() => [...document.querySelectorAll('.gr-dialog .gr-tick[data-key]')].map((b) => [b.dataset.key, b.getAttribute('aria-checked'), b.getAttribute('aria-disabled') === 'true', [...b.querySelectorAll('.gr-sm > span')].map((s) => s.textContent)])"""


def run(c):
    pg, js, ok, until = c.pg, c.js, c.ok, c.until
    c.app.engine.start()
    c.app.settings.update({"mode": "original", "single": "original"})
    first = c.add(fx.rich_epub(c.tmp / "a.epub", unique=True))
    c.open(first)
    until("F.ch?.paras?.length > 0")
    c.rest(500)

    def panel():
        if not js("!!document.querySelector('.cwfm-settings-panel.cwfm-open')"):
            pg.mouse.move(400, 3)
            c.rest(300)
            pg.locator('.cwfm-toolbar-top button:is([title="設定"],[aria-label="設定"])').click()
            c.rest(200)
        pg.locator('.cwfm-sec-item[data-cwfm-sec="gr_profile"]').click()
        c.rest(100)

    box = pg.locator(".gr-dialog")
    tick = lambda key: box.locator(f'.gr-tick[data-key="{key}"]')
    press = lambda name: box.get_by_role("button", name=name, exact=True).click()
    side = lambda name: pg.locator(".cwfm-settings-panel").get_by_role("button", name=name, exact=True)
    head = lambda name: box.get_by_role("checkbox", name=name, exact=True)
    said = lambda: js("[...document.querySelectorAll('#read-bring ~ .gr-sm')].map((e) => e.textContent).join('')")

    def bring(data, name="給我的.json"):
        path = c.tmp / name
        path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")
        pg.locator("#read-bring").set_input_files(str(path))
        c.rest(250)

    # ---- 每一項設定都有分到，mod 多了新的會在這裡發現 ----
    miss = js("""async () => { const { LEFT, Share } = await import('/web/reader/share.js'), { values } = __gr.panel.profile, spec = (await (await fetch('/api/settings')).json()).spec;
      const s = new Share(__gr.panel, F, { spec, names: {}, keyName: (k) => k }), have = new Set(['grType', ...LEFT, ...Object.values(s.fields).flatMap((x) => Object.keys(x))]); return Object.keys(values()).filter((k) => !have.has(k)); }""")
    ok("設定檔裡的每一項都有分到，或寫明不匯出", miss == [], miss)

    kept = js("""async () => { const { Share } = await import('/web/reader/share.js'), t = __cwfm.settings, was = t.activeColorTheme; t.activeColorTheme = 'scheme:abc';
      const got = new Share(__gr.panel, F, { spec: {}, names: {}, keyName: (k) => k }).pack(['color']).items.color; t.activeColorTheme = was; return [got.activeColorTheme === null, !!got.customTextColor]; }""")
    ok("自己存的配色別台不認得，帶走的是顏色", kept == [True, True], kept)

    # ---- 先調成自己的，匯出 ----
    js("""(() => { const s = __cwfm.settings; __gr.panel.pick(['single', 'en']); Object.assign(s, { fontSize: 150, lineSpacing: 1.8, leftRightPadding: 90, reverseTapZones: true, autoHideToolbar: false });
      s.pagingKeys.next.push('j'); __gr.panel.apply(); })()""")
    c.app.settings.update({"compare_gap": 80})
    c.open(first)
    c.rest(500)
    mine, own = js(VALUES), js(OWN)
    panel()
    side("匯出").click()
    c.rest(150)
    ok("匯出：十格都列出來、先全部勾好", [[k, v] for k, v, *_ in js(LISTED)] == [[k, "true"] for k in CELLS], js(LISTED))
    if SHOTS:
        pg.screenshot(path=str(SHOTS / f"share_out_{c.name}.png"))
    head("文字").click()
    ok("大項一按，底下四格一起取消", [v for _, v, *_ in js(LISTED)] == ["false"] * 4 + ["true"] * 6 and head("文字").get_attribute("aria-checked") == "false")
    tick("single_en").click()
    ok("只勾一部分，大項顯示成一部分", head("文字").get_attribute("aria-checked") == "mixed")
    head("文字").click()
    for name in ("文字", "版面", "顏色", "操作"):
        head(name).click()
    go = box.locator(".gr-acts .gr-btn").first
    ok("一個都沒勾就不能匯出，寫了原因", go.get_attribute("aria-disabled") == "true" and go.get_attribute("title") == "先勾要匯出的")
    for name in ("文字", "版面", "顏色", "操作"):
        head(name).click()
    with pg.expect_download() as got:
        press("匯出")
    path = c.tmp / "whole.json"
    got.value.save_as(path)
    whole = json.loads(path.read_text(encoding="utf-8"))
    ok("檔名看得出是哪個設定檔", got.value.suggested_filename.startswith("graded-reader_文字書") and got.value.suggested_filename.endswith(".json"), got.value.suggested_filename)
    ok("匯出的就是現在的值", list(whole["items"]) == CELLS and whole["items"]["single_en"]["fontSize"] == 150 and whole["items"]["single"]["leftRightPadding"] == 90 and whole["items"]["compare"]["compare_gap"] == 80 and "j" in whole["items"]["keys"]["pagingKeys"]["next"], whole)
    ok("沒有帶到書、別的設定檔、配對這些", set(whole) == {"app", "kind", "format", "profile", "uploaded", "items"}, list(whole))
    side("匯出").click()
    head("版面").click()
    head("顏色").click()
    head("操作").click()
    tick("compare_en").click()
    with pg.expect_download() as got:
        press("匯出")
    got.value.save_as(c.tmp / "some.json")
    ok("只匯出勾的", list(json.loads((c.tmp / "some.json").read_text(encoding="utf-8"))["items"]) == ["single_en", "single_zh", "compare_zh"])

    # ---- 匯入跟現在一樣的：沒有東西可以改 ----
    bring(whole)
    ok("跟現在一樣的不能勾、不能匯入", all(v == "false" and off and note == ["跟現在一樣"] for _, v, off, note in js(LISTED)) and box.locator(".gr-acts .gr-btn").first.get_attribute("aria-disabled") == "true", js(LISTED))
    press("取消")

    # ---- 匯入別的：先列出會改什麼 ----
    other = json.loads(json.dumps(whole))
    other["profile"] = "平板用的"
    it = other["items"]
    it["single_en"].update(fontSize=180, lineSpacing=2.2)
    it["compare_zh"].update(fontFamily="我的楷書")
    it["compare"].update(compare_gap=120)
    it["color"].update(activeColorTheme=None, customTextColor="#123456", customBackgroundColor="#fefefe")
    it["turn"].update(reverseTapZones=False, pageFlipDebounceMs=900)
    it["keys"]["pagingKeys"] = {"prev": ["k"], "next": ["ArrowRight", " "]}
    it["keys"]["key_easier"] = "-"
    other["uploaded"] = ["我的楷書"]
    bring(other)
    rows = {k: (v, off, note) for k, v, off, note in js(LISTED)}
    ok("只勾會變的", [k for k, r in rows.items() if r[0] == "true"] == ["single_en", "compare_zh", "compare", "color", "turn", "keys"], rows)
    ok("寫出從什麼變成什麼", rows["single_en"][2] == ["大小 150 → 180", "行距 1.8 → 2.2"] and rows["compare"][2] == ["中間空隙 80 → 120"] and rows["turn"][2] == ["左右翻頁對調 開 → 關", "防止連翻兩頁 500 → 900"], rows)
    ok("快速鍵也講得清楚", rows["keys"][2] == ["往前翻頁 ← / PageUp 改成 k", "往後翻頁 → / PageDown / j 改成 → / 空白鍵", "更簡單 [ 改成 -"], rows["keys"][2])
    text = js("document.querySelector('.gr-dialog').innerText")
    ok("講明蓋掉哪個設定檔、少哪個字型", "設定檔「文字書（已調整）」" in text and "平板用的" in text and "要自己上傳同名的：我的楷書" in text, text)
    if SHOTS:
        pg.screenshot(path=str(SHOTS / f"share_in_{c.name}.png"))
        pg.set_viewport_size({"width": 390, "height": 800})
        c.rest(300)
        pg.screenshot(path=str(SHOTS / f"share_phone_{c.name}.png"))
        pg.set_viewport_size({"width": 1100, "height": 800})
        c.rest(300)
    press("取消")
    c.rest(300)
    ok("取消就什麼都沒動", js(VALUES) == mine and js(OWN) == own)

    # ---- 只匯入勾的 ----
    bring(other)
    tick("color").click()
    tick("compare_zh").click()
    press("匯入")
    c.rest(700)
    v, o = js(VALUES), js(OWN)
    ok("勾的都寫進來", v["grType"]["single_en"]["fontSize"] == 180 and v["reverseTapZones"] is False and v["pageFlipDebounceMs"] == 900 and v["pagingKeys"] == {"prev": ["k"], "next": ["ArrowRight", " "]} and o["compare_gap"] == 120 and o["key_easier"] == "-", [v, o])
    ok("沒勾的不動", v["grType"]["compare_zh"] == mine["grType"]["compare_zh"] and v["grType"]["single_zh"] == mine["grType"]["single_zh"] and [v[k] for k in ("customTextColor", "customBackgroundColor", "leftRightPadding")] == [mine[k] for k in ("customTextColor", "customBackgroundColor", "leftRightPadding")], v)
    ok("畫面跟著變", until("Math.abs(parseFloat(getComputedStyle(F.ch.doc.querySelector('p gr-s, p')).fontSize) - 28.8) < 0.2"))
    js("__gr.panel.pick(['single', 'en'])")
    ok("設定面板跟著變", js("[document.querySelector('[data-setting=fontSize] .cwfm-value-input').value, document.querySelector('[data-setting=reverseTapZones] input').checked]") == ["180", False])
    side_text = said()
    ok("寫了幾項，有〔復原〕", "已匯入 4 項" in side_text and side("復原").is_visible(), side_text)
    if SHOTS:
        pg.screenshot(path=str(SHOTS / f"share_done_{c.name}.png"))
    saved = c.app.settings.get("reader")["savedThemes"]
    ok("存進現在用的設定檔，沒有多出別的", until("true") and len(saved) == 1 and saved[0]["values"]["grType"]["single_en"]["fontSize"] == 180 and c.app.settings.get("compare_gap") == 120, saved)
    # 匯入之後另外改了沒匯入的一項，復原時不能一起蓋掉
    js("(() => { __cwfm.settings.leftRightPadding = 60; __gr.panel.apply(); })()")
    side("復原").click()
    c.rest(700)
    v = js(VALUES)
    ok("復原：匯入的都回來，匯入之後另外改的留著", {**v, "leftRightPadding": 90} == mine and v["leftRightPadding"] == 60 and js(OWN) == own, {k: [v[k], mine[k]] for k in v if v[k] != mine[k]})
    js("(() => { __cwfm.settings.leftRightPadding = 90; __gr.panel.apply(); })()")

    # ---- 顏色 ----
    bring({**other, "items": {"color": it["color"]}})
    press("匯入")
    c.rest(500)
    ok("顏色：自己的顏色寫進來，不再跟著系統", js("[__cwfm.settings.customTextColor, __cwfm.settings.customBackgroundColor, __cwfm.settings.activeColorTheme]") == ["#123456", "#fefefe", None])
    side("復原").click()
    c.rest(300)

    # ---- 內建的設定檔：另外存一份 ----
    js("document.querySelector('[data-cwfm-profile=\"builtin:text\"]').click()")
    c.rest(500)
    before = [t["values"] for t in js("__cwfm.settings.savedThemes")]
    bring(whole)
    ok("內建的：講明會另外存一份", "會另外存成一份再改" in js("document.querySelector('.gr-dialog').innerText"))
    press("匯入")
    c.rest(500)
    now = js("__cwfm.settings.savedThemes")
    ok("內建的不變，多一份新的", len(now) == 2 and now[0]["values"] == before[0] and now[1]["values"]["grType"]["single_en"]["fontSize"] == 150 and js("__gr.panel.profile.name()") == now[1]["name"], [t["name"] for t in now])
    ok("另一份設定檔也能整套帶過去", js(VALUES) == mine, {k: [v, mine[k]] for k, v in js(VALUES).items() if v != mine[k]})

    # ---- 壞掉的、手改過的檔案 ----
    held = js(VALUES)
    for data, why in (("{", "這不是從這裡匯出的設定"), ("null", "這不是從這裡匯出的設定"), ({"app": "graded-reader", "kind": "別的", "items": {}}, "這不是從這裡匯出的設定"), ({**whole, "format": 2}, "先更新這裡的程式"), ({**whole, "items": {"single": {"沒有這個": 1}}}, "沒有可以匯入的")):
        bring(data)
        ok(f"看不懂的檔案會說：{why}", why in said() and not box.count(), said())
    evil = json.loads(json.dumps(whole))
    evil["items"]["color"]["customTextColor"] = "red;} body{display:none"
    evil["items"]["single_en"].update(fontSize=9999, lineSpacing=2.5)
    evil["items"]["turn"].update(flow="constructor", tapZoneWidthPx="120")
    evil["items"]["keys"]["pagingKeys"] = {"prev": "x"}
    evil["items"]["compare"]["compare_ratio"] = 99
    evil["items"]["__proto__x"] = {"a": 1}
    bring(evil)
    text = js("document.querySelector('.gr-dialog').innerText")
    rows = {k: note for k, _, _, note in js(LISTED)}
    ok("不對的值跳過，寫出是哪幾項", all(n in text.split("看不懂")[-1] for n in ("大小", "文字顏色", "翻頁方式", "點擊區多寬", "翻頁的按鍵", "左邊佔幾 %")) and rows["single_en"] == ["行距 1.8 → 2.5"] and rows["color"] == ["跟現在一樣"], [text, rows])
    press("匯入")
    c.rest(400)
    v = js(VALUES)
    ok("只有看得懂的寫進去", v["grType"]["single_en"]["lineSpacing"] == 2.5 and {**v, "grType": 0} == {**held, "grType": 0} and v["grType"]["single_en"]["fontSize"] == 150, v)
    pg.locator(".cwfm-settings-panel .cwfm-close-btn").click()

    # ---- 換章節時剛好換樣式（Windows 上偶發的紅字） ----
    n = len(c.errs)
    js("""async () => { const r = F.renderer, wait = () => new Promise(requestAnimationFrame);
      for (let k = 0; k < 6; k++) { const go = r.goTo({ index: k % 2 }); for (let i = 0; i < 12; i++) { r.setStyles(__gr.type.css(__cwfm.settings, () => '')); await wait(); } await go; } }""")
    js("""async () => { const r = F.renderer, d = r.getContents()[0].doc; r.setStyles(''); d.body.remove(); await new Promise((f) => requestAnimationFrame(() => requestAnimationFrame(f))); }""")
    c.rest(300)
    ok("換章節時換樣式：沒有內文就跳過", len(c.errs) == n, c.errs[n:][:2])
    c.open(first)


S = "share.js"
MUTANTS = [
    ("", "", "", "什麼都沒改壞"),
    (S, ", pageFlipDebounceMs: num(0, 3000)", "", "設定檔裡的每一項都有分到"),
    (S, "for (const cell of cells) items[cell]", "for (const cell of Object.keys(this.fields)) items[cell]", "只匯出勾的"),
    (S, "let chosen = Object.keys(what).filter((c) => what[c].length);", "let chosen = Object.keys(what);", "跟現在一樣的不能勾"),
    (S, "const back = this.put(Object.fromEntries(chosen.map((c) => [c, items[c]])));", "const back = this.put(items);", "沒勾的不動"),
    (S, "if (Object.keys(app).length) this.save(app);", "", "勾的都寫進來"),
    (S, "this.#write(back.reader, back.app);", "this.panel.profile.put(was);", "匯入之後另外改的留著"),
    (S, "if (check.ok(got[k])) good[k]", "if (check.ok(got[k]) || k === 'customTextColor') good[k]", "不對的值跳過"),
    (S, "if (!(d.format <= FORMAT))", "if (false)", "先更新這裡的程式"),
    (S, "color.activeColorTheme = null;", "color.activeColorTheme += '';", "自己存的配色"),
    ("ui/gr-ui.js", "for (const x of free) if (v) on.add(x.key); else on.delete(x.key);", "", "大項一按"),
    ("web/vendor/reader.js", "if (this.#Os?.document?.body) this.#kd.style.background = dd(this.#Os.document);", "this.#kd.style.background = dd(this.#Os.document);", "沒有內文就跳過"),
    ("web/vendor/reader.js", "saveSettings(settings); applySettings(settings); window.__cwfm.refreshSettingsPanel?.(); } },", "saveSettings(settings); applySettings(settings); } },", "設定面板跟著變"),
]


def mutants():
    only = [x for x in os.environ.get("ONLY", "").split("|") if x]
    for k, (file, _, _, want) in enumerate(MUTANTS):
        if k and only and want not in only:
            continue
        out = subprocess.run([sys.executable, __file__, ENGINES[0]], capture_output=True, text=True, env={**os.environ, "MUTANT": str(k)}).stdout
        fails = [line for line in out.splitlines() if line.startswith("FAIL")]
        hit = any(want in f for f in fails) if k else not fails and "全部通過" in out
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
