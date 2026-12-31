"""目錄、章名前面的號碼不送給模型，做好之後放回去；以前做錯的升級時拿掉重做。書把首字寫成固定大小時，跟著內文放大。
python3 tests/test_heading.py [引擎…] [--shots 資料夾] [--mutants]。先跑 build/make_reader.py 與 build/make_dict.py。"""
import json
import pathlib
import re
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).parent)]
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import db as dbm, heading, segment  # noqa: E402
from graded_reader.packs import EN  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_position import BAD, check  # noqa: E402

LINES = ["I. Before Breakfast", "II. Wilbur", "V. Charlotte", "VI. Summer Days", "X. An Explosion", "XII. A Meeting"]
CAPS = {"關鍵字": "x-large", "px": "24px", "rem": "1.5rem"}
key = lambda t: segment.key_of(t, EN)  # noqa: E731


def rules():
    of = lambda t: heading.label(segment.sentences(t, EN))  # noqa: E731
    want = {"VI. Summer Days": "VI.", "V. Charlotte": "V.", "12. The Last Day": "12.", "3) Who Goes There?": "3)", "IIII. Four": "", "Contents": "", "XII": "", "VI.": "",
            "I was there. He left.": "", "I. was the first. He came.": "", "Mix. The Cat": "", "D. H. Lawrence was here that morning, and he did not stay for long at all in the old white house.": "",
            "1. He opened the door and went in.": "", "Mr. Zuckerman": ""}
    for text, mark in want.items():
        check(f"哪些算號碼：{text[:28]}", of(text) == mark, of(text))


def upgrade(tmp):
    """第 15 版的資料庫：只拿掉號碼那一行做錯的，別的一列都不能少。"""
    path = tmp / "old.db"
    old = dbm.Database(path, dbm.MIGRATIONS[:15])
    texts = {"wrong": "VI. Summer Days", "whole": "V. Charlotte", "right": "XII. A Meeting", "plain": "He came home. She smiled.", "lost": "II. Wilbur"}
    outs = {"wrong": ["Charlotte", "六"], "whole": ["五"], "right": ["XII. ", "會面"], "plain": ["他回家了。", "她笑了。"], "lost": ["二", "Wilbur"]}
    source = [[key(t), j, s] for k, t in texts.items() if k != "lost" for j, s in enumerate(segment.sentences(t, EN))]
    cols = [r["name"] for r in old.all("PRAGMA table_info(batch)") if r["notnull"] and r["dflt_value"] is None and not r["pk"]]
    row = {**dict.fromkeys(cols, ""), "source": json.dumps(source)}
    old.run(f"INSERT INTO batch({','.join(row)}) VALUES({','.join('?' * len(row))})", list(row.values()))
    old.run("INSERT INTO rewrite VALUES('broken','ZH','m','p','not json',1.0)")
    old.run(f"INSERT INTO batch({','.join(row)}) VALUES({','.join('?' * len(row))})", list({**row, "source": "not json"}.values()))
    for k, out in outs.items():
        for level in ("ZH", "B1"):
            old.run("INSERT INTO rewrite VALUES(?,?,?,?,?,?)", (key(texts[k]), level, "m", "p", json.dumps(out), 1.0))
    old.close()
    new = dbm.Database(path)
    left = {(r["key"], r["level"]): json.loads(r["out"]) for r in new.all("SELECT * FROM rewrite WHERE key<>'broken'")}
    want = {(key(texts[k]), level): outs[k] for k in ("right", "plain", "lost") for level in ("ZH", "B1")}
    check("升級：做錯的號碼行拿掉，其他的（含查不到原句的）一字不變", left == want and new.one("SELECT out FROM rewrite WHERE key='broken'")["out"] == "not json" and new.version == len(dbm.MIGRATIONS), left)
    check("升級前先備份了一份", len(list(tmp.rglob("*.db"))) == 2, list(tmp.rglob("*.db")))
    new.close()


def run(pw, name, tmp, mutant=None):
    c = Case(pw, name, tmp, mutant)
    c.app.settings.update({"mode": "compare", "compare_left": "zh", "compare_right": "original"})
    ok, js, pg = c.ok, c.js, c.pg
    try:
        rows = "".join(f'<p><i><a href="c2.xhtml">{x}</a></i></p>' for x in LINES)
        story = "HERE’S Papa going with that ax?” said Fern to her mother. She was only eight. " + "The rest of this page is only here to fill a few more lines of text. " * 6
        path = fx.epub(c.tmp / "toc.epub", title="Web", raw=[f"<h1>Contents</h1>{rows}"] + [f'<style>.cap{{font-size:{size};font-weight:bold}}.r{{font-size:1.5em}}</style><p>Part {n}.</p><p class="w"><span class="cap">W</span>{story}</p><p class="w"><span class="r">W</span>{story} Again.</p><p><span class="cap">Three words here</span> were big.</p><p>He took <span class="cap">3</span> of them.</p>' for n, size in enumerate(CAPS.values())])
        book = c.add(path)
        c.app.engine.start()
        c.open(book)
        c.until("C = F.cmp, F.pages[0].filter((i) => F.wanted(i, 'zh')).every((i) => F.outOf(i, 'zh'))", 15)
        js("() => { F.swap(); }")
        c.rest(400)
        got = js("[...F.cmp.page.querySelectorAll('gr-row')].map((r) => [...r.children].map((x) => x.textContent.replace(/\\s+/g, ' ').trim()))")
        mine = {r[1]: r[0] for r in got if r[1] in LINES}
        ok("每一行都有、號碼跟原文那一行一樣，後面空一格", set(mine) == set(LINES) and all(re.fullmatch(re.escape(k.split()[0]) + r" 這是第\d+句，[^第]*。", v) for k, v in mine.items()), got)
        log = [json.loads(x) for x in pathlib.Path(str(c.tmp / "ctl.json") + ".log").read_text(encoding="utf-8").splitlines()]
        sent = [s for r in log if "request" in r for s in r["request"]]
        ok("號碼沒有送給模型，名稱都有送", "Charlotte" in sent and "Summer Days" in sent and "An Explosion" in sent and not any(heading.LABEL.match(s) for s in sent), sent[:20])
        ok("進度照樣算完", c.until("!F.progress || F.progress.done === F.progress.sentences", 8), js("F.progress"))
        c.shot("1_contents")

        # ---- 首字：內文放大，首字也要跟著 ----
        look = """(sel) => { const one = (p) => { const w = p.querySelector('gr-big') ?? p.querySelector('.cap,.r'), css = (e) => parseFloat(e.ownerDocument.defaultView.getComputedStyle(e).fontSize); return [css(w), css(p), w.textContent]; };
          return (F.cmp.on ? [...F.cmp.page.querySelectorAll('gr-row')].map((r) => r.children[1].querySelector('p')).filter((p) => p?.textContent.startsWith('WHERE')) : [...F.ch.doc.querySelectorAll('p.w')]).map(one); }"""
        for mode in ("original", "compare"):
            js("(m) => { F.setMode(m); }", mode)
            for n, label in enumerate(CAPS, 1):
                for percent in (100, 175):
                    js("(p) => { for (const t of Object.values(__cwfm.settings.grType)) t.fontSize = p; __gr.type.load(__cwfm.settings); __gr.panel.apply(); }", percent)
                    js(f"async () => {{ await T.v.goTo({n}); }}")
                    c.until(f"F.ch.index === {n} && (!F.cmp.on || F.cmp.start)", 5)
                    c.rest(300)
                    got = js(look)
                    ok(f"首字寫死成 {label}（{'單頁' if mode == 'original' else '對照'}、內文 {percent}%）：是內文的 1.5 倍，跟寫相對大小的一樣", got and (len(got) == 2 or mode == "compare") and all(abs(a / b - 1.5) < .02 and t == "W" for a, b, t in got), got)
            c.shot(f"2_capital_{mode}")
        js("() => { F.setMode('original'); }")
        c.rest(300)
        ok("段落中間寫死大小的字不動", js("[...F.ch.doc.querySelectorAll('p:last-child .cap')].map((e) => e.getAttribute('style')).join()") == "", js("F.ch.doc.body.innerHTML.slice(-300)"))
        ok("整句放大的不是首字，不動", js("[...F.ch.doc.querySelectorAll('.cap')].filter((e) => e.textContent.length > 3).map((e) => e.getAttribute('style') ?? '').join()") == "")
        ok("內文自己沒有多出樣式", js("[...F.ch.doc.querySelectorAll('p')].every((p) => !p.hasAttribute('style'))"))
        ok("沒有錯誤訊息", not c.errs, c.errs[:4])
    finally:
        c.close()


# 頁面的：(檔, 原本的字, 改成什麼, 應該抓到哪一條)。小程式的改 heading 模組裡的那一個。第一條沒有改壞，要全部通過
MUTANTS = [
    ("capital.js", "const BLOCKS = ", "const BLOCKS  = ", None),
    ("capital.js", "e.style.setProperty('font-size', `${+(one[k + 1] / one[k]).toFixed(4)}em`, 'important');", "void 0;", "首字寫死成"),
    ("capital.js", "tags[0].textContent.trim().length > MOST", "false", "整句放大"),
    ("capital.js", "else el.style.removeProperty('font-size');", "", "內文自己沒有多出樣式"),
    ("heading", "label", lambda sents: "", "號碼沒有送給模型"),
    ("heading", "alone", lambda sents, mark: False, "每一行都有"),
    ("heading", "put", lambda mark, text: text, "每一行都有"),
]


if __name__ == "__main__":
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    rules()
    with tempfile.TemporaryDirectory() as t:
        upgrade(pathlib.Path(t))
    with sync_playwright() as pw:
        def once(name, mutant=None):
            with tempfile.TemporaryDirectory() as t:
                try:
                    run(pw, name, pathlib.Path(t), mutant)
                except Exception as e:  # noqa: BLE001 — 一種瀏覽器中斷，其他的照跑
                    check(f"{name} 測試中斷", False, str(e))
        for name in ENGINES:
            begin = time.time()
            once(name)
            print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
        if "--mutants" in sys.argv and not BAD:
            missed = 0
            for m in caught.left(MUTANTS):
                BAD.clear()
                was = getattr(heading, m[1]) if m[0] == "heading" else None
                if was:
                    setattr(heading, m[1], m[2])
                once(ENGINES[0], None if was else m)
                if was:
                    setattr(heading, m[1], was)
                hit = any(m[3] in b for b in BAD) if m[3] else not BAD
                caught.mark(m, hit)
                missed += not hit
                print("反證", "抓到" if hit else "沒抓到", m[1][:60], "" if hit else BAD[:3], flush=True)
            BAD[:] = ["反證"] * missed
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
