"""閱讀頁的改寫顯示斜體、粗體：跟另存的 EPUB 一樣，單頁與對照都有，中文不斜，查字卡片拿到整句。
python3 tests/test_marks.py [引擎…] [--shots 資料夾] [--mutants（ONLY="程式片段" 只跑幾個）]"""
import json
import os
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import caught
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import paras, segment  # noqa: E402
from graded_reader.packs import EN  # noqa: E402
from test_flow import ENGINES, SHOTS, Case  # noqa: E402
from test_newbook import one  # noqa: E402
from test_position import BAD, check  # noqa: E402

# (說明, 原文, 做好的句子)：換出來的樣子要跟 newbook.py 一字不差
SAME = [
    ("同一個字還在", "<p>He was <em>never</em> late for his work.</p>", ["He <was> never late."]),
    ("字被換掉：不猜", "<p>He was <em>seldom</em> late for work.</p>", ["He was not often late."]),
    ("不是完整的字不算", "<p>I like the <i>art</i> of it.</p>", ["I like the party."]),
    ("有兩個，數得出第幾個", "<p>He said no and she said <i>no</i> too.</p>", ["He said no. She said no."]),
    ("數量對不上", "<p>He said <i>no</i> and she said no too.</p>", ["They said no."]),
    ("大小寫不同", "<p>It was <i>Never</i> late for his work.</p>", ["never was it late."]),
    ("整句斜體，其他句不變", "<p>He looked at me. <i>I must go now, he thought.</i> He left the room.</p>", ["He looked.", "I must go, he thought.", "He left."]),
    ("整段斜體", "<p><i>One old man came. He sat down here.</i></p>", ["A man came.", "He sat."]),
    ("一層包一層", "<p>He read <b>the <i>big</i> book</b> all day long.</p>", ["He read the big book all day."]),
    ("少一句的放原文", "<p>He was <i>very</i> old. She was not old.</p>", [None, "She was young."]),
    ("標點與引號", "<p>“<i>Wait,</i>” he said to the boy.</p>", ["“Wait,” he said."]),
    ("好幾個字的書名", "<p>He read <cite>The  Old\nMan (1)</cite> at home every day.</p>", ["At home he read The Old Man (1)."]),
    ("註腳號碼不影響位置", '<p>He was old.<sup><a href="#n">1</a></sup> She was <i>not</i> so old.</p>', ["He was old.", "She was not old."]),
    ("有重音的字", "<p>He went to the <i>café</i> with her.</p>", ["They went to a café."]),
]
LOOK = """window.look = (root) => { const w = document.createTreeWalker(root, 4), out = [];
  for (let n = w.nextNode(); n; n = w.nextNode()) { if (n.parentElement.closest('gr-o')) continue;
    const s = getComputedStyle(n.parentElement), k = (s.fontStyle === 'italic' ? 'i' : '') + (+s.fontWeight > 500 ? 'b' : ''), last = out[out.length - 1];
    if (last && last[1] === k) last[0] += n.data; else out.push([n.data, k]); }
  return out; };
  window.tight = (rows) => { const out = []; // 句子之間的空格算哪一邊都一樣
    for (const [t, k] of rows.map(([t, k]) => [t.trim(), k])) { if (!t) continue; const last = out[out.length - 1]; if (last && last[1] === k) last[0] += ' ' + t; else out.push([t, k]); }
    return out; }; 0"""


def units(c):
    c.pg.goto(c.base + "/")
    c.js(LOOK)
    show = """async ([body, sentences, out, lang, css]) => { const P = await import('/web/reader/position.js'), box = document.createElement('div');
      box.innerHTML = (css ? `<style>${css}</style>` : '') + body; document.body.append(box); const p = box.querySelector('p'), was = p.innerHTML;
      P.show(p, sentences, out, lang); const got = look(p); P.restore(p); const same = p.innerHTML === was; box.remove(); return [got, same]; }"""

    def ours(body, out, lang=None, css=""):
        text = paras.paragraphs(f"<html><body>{body}</body></html>".encode())[0]
        return c.js(show, [body, [list(x) for x in segment.split(text, EN)], out, lang, css])
    for label, body, out in SAME:
        want = c.js("(html) => { const d = document.createElement('div'); d.innerHTML = html; document.body.append(d); const x = look(d); d.remove(); return x; }", one(body, [out]))
        got, back = ours(body, out)
        got, want = c.js("(a) => a.map(tight)", [got, want])
        c.ok(f"跟另存的一樣：{label}", got == want and back, (got, want, back))
    got = ours('<p>He was <span class="c3">never</span> late for his work.</p>', ["He was never late."], css=".c3{font-style:italic}")[0]
    c.ok("用樣式寫的斜體也認得", got == [["He was ", ""], ["never", "i"], [" late.", ""]], got)
    got = ours('<p>He was <span class="c3">never</span> late for his work.</p>', ["He was never late."], css=".c3{font-size:3em;float:left}")[0]
    c.ok("只是大小不同：不套", got == [["He was never late.", ""]], got)
    got = ours("<p><i>He was never late.</i> She was <i>so</i> old then.</p>", ["他從不遲到。", None], "zh-Hant-TW")[0]
    c.ok("中文不斜，沒翻好的那一句放原文、照樣斜", got == [["他從不遲到。 She was ", ""], ["so", "i"], [" old then.", ""]], got)


def steps(c):
    js, ok = c.js, c.ok
    units(c)
    c.ctl(shrink=False)
    book = c.add(fx.rich_epub(c.tmp / "rich.epub", unique=True))
    c.app.engine.start()
    c.app.settings.update({"compare_left": "simple", "compare_right": "original"})

    def opened(mode):
        c.pg.goto(f"{c.base}/read/{book}")
        c.until("!!window.__gr?.flow?.ch?.els?.length", 15)
        js("(m) => __gr.flow.setMode(m)", mode)
        js("""() => { window.F = __gr.flow; window.C = F.cmp;
          window.slant = (root, side) => [...root.querySelectorAll(side ? `gr-cell[data-side=${side}] gr-f` : 'gr-p gr-f')].map((e) => [e.textContent, e.ownerDocument.defaultView.getComputedStyle(e).fontStyle]); }""")
    # ---- 單頁 ----
    opened("rewrite")
    want = "(() => { const s = slant(F.ch.doc); return ['very', 'slowly'].every((t) => s.some((x) => x[0] === t && x[1] === 'italic')); })()"
    done = c.until("F.state().green || " + want, 20)
    js("F.swap()")
    ok("單頁：改寫有斜體", done and c.until(want, 10), js("slant(F.ch.doc).slice(0, 6)"))
    c.rest(300)
    c.shot("1_single")
    whole = js("""async () => { const p = F.ch.els.find((e) => e.querySelector('gr-f')), s = p.querySelector('gr-f').closest('gr-s'), t = s.querySelector('gr-f').firstChild;
      return [__gr.card.where(t, 1).shown, s.textContent.replace(/\\d+$/, '')]; }""")
    ok("單頁：查字拿到整句", whole[0] == whole[1] and "very" in whole[0], whole)
    # ---- 對照 ----
    opened("compare")
    want = "slant(C.doc, 'simple').some((x) => x[0] === 'very' && x[1] === 'italic')"
    c.until("C.on && !!C.start", 10)
    c.until("F.state().green || " + want, 20)
    if not js(want):
        js("F.swap()")
    ok("對照：改寫有斜體", c.until(want, 10), js("slant(C.doc, 'simple')"))
    c.rest(300)
    c.shot("2_compare")
    whole = js("""() => { const t = C.doc.querySelector('gr-cell[data-side=simple] gr-f').firstChild, s = t.parentElement.closest('gr-s'); return [__gr.card.where(t, 1).shown, s.textContent.replace(/\\d+$/, '')]; }""")
    ok("對照：查字拿到整句", whole[0] == whole[1] and "very" in whole[0], whole)


MUTANTS = [
    ("marks.js", "nth >= 0 && old.length === now.length", "nth >= 0 && now[nth]", "數量對不上"),
    ("marks.js", "joins(text[a - 1]) || joins(text[b])", "false", "不是完整的字不算"),
    ("marks.js", "[...now[nth], look]", "[...now[0], look]", "有兩個，數得出第幾個"),
    ("marks.js", "strip(part) === strip(src)", "false", "整句斜體"),
    ("marks.js", "|| isNote(c)) continue", ") continue", "註腳號碼不影響位置"),
    ("marks.js", "if (run) run[1] = at;", "if (run) run[1] = at - 1;", "跟另存的一樣"),
    ("position.js", "lang && out[i] != null ? null : runs", "runs", "中文不斜"),
    ("compare.js", "chinese && out[n] != null ? null : runs", "null", "對照：改寫有斜體"),
    ("card.js", "level ? madeText(span) : text", "level ? span.firstChild.data : text", "單頁：查字拿到整句"),
    ("card.js", "level ? madeText(one.el) : text", "level ? one.el.firstChild.data : text", "對照：查字拿到整句"),
]


if __name__ == "__main__":
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        def once(name, mutant=None):
            with tempfile.TemporaryDirectory() as t:
                c = Case(pw, name, pathlib.Path(t), mutant)
                try:
                    steps(c)
                    c.ok("沒有錯誤訊息", not [e for e in c.errs if "/api/calibre/books" not in e], c.errs[:4])
                except Exception as e:  # noqa: BLE001
                    c.shot("stopped")
                    check(f"{name} 測試中斷", False, str(e))
                finally:
                    c.close()
        for name in ENGINES:
            begin = time.time()
            once(name)
            print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
        if "--mutants" in sys.argv and not BAD:
            missed, only = 0, os.environ.get("ONLY", "")
            for m in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split("|"))]):
                BAD.clear()
                once(ENGINES[0], m)
                hit = any(m[3] in b for b in BAD)
                caught.mark(m, hit)
                missed += not hit
                print("反證", "抓到" if hit else "沒抓到", m[1][:60], "" if hit else json.dumps(BAD[:3], ensure_ascii=False), flush=True)
            BAD[:] = ["反證"] * missed
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
