"""README 的截圖：python3 tests/readme_shots.py <公版書純文字的資料夾> [--only zh|en]，存到 docs/images/<語言>_*.png。
第一章的改寫與翻譯是事先寫好的（tests/readme_text.json），不是模型做的，README 有註明。
純文字是 Project Gutenberg 的，從 GitHub 的 GITenberg 下載，檔名照 BOOKS。封面是這裡畫的。"""
import html
import io
import json
import pathlib
import re
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import text  # noqa: E402
from test_flow import Case  # noqa: E402

TEXTS, OUT = pathlib.Path(sys.argv[1]), HERE.parent / "docs/images"
ONLY = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
BOOKS = [("1342", "Pride and Prejudice", "Jane Austen", "#2f4858"), ("11", "Alice’s Adventures in Wonderland", "Lewis Carroll", "#7a4b3a"),
         ("1661", "The Adventures of Sherlock Holmes", "Arthur Conan Doyle", "#4a3b57"), ("55", "The Wonderful Wizard of Oz", "L. Frank Baum", "#35614a"), ("84", "Frankenstein", "Mary Shelley", "#5a5a5a")]
SAID = json.loads((HERE / "readme_text.json").read_text(encoding="utf-8"))
SIZE = {"width": 1280, "height": 800}
WORD = {"zh": "strongly", "en": "acknowledged"}
MEANING = {"zh": ["堅定地、深深地（這樣相信）"], "en": ["accepted by everyone as true", "knows"]}


def cover(title, author, color):
    im = Image.new("RGB", (600, 880), color)
    d, big, small = ImageDraw.Draw(im), *(ImageFont.truetype("DejaVuSerif-Bold.ttf", n) for n in (54, 30))
    lines, row = [], ""
    for w in title.split():
        if d.textlength(f"{row} {w}", font=big) > 480:
            lines, row = lines + [row], ""
        row = f"{row} {w}".strip()
    for i, line in enumerate(lines + [row]):
        d.text((300, 250 + i * 72), line, font=big, fill="#fff", anchor="mm")
    d.rectangle((32, 32, 567, 847), outline="#fff", width=3)
    d.text((300, 770), author, font=small, fill="#fff", anchor="mm")
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def chapters(name):
    raw = (TEXTS / f"{name}.txt").read_text(encoding="utf-8-sig", errors="replace")
    raw = re.split(r"\*\*\* ?START OF.*?\*\*\*", raw)[-1]
    raw = re.split(r"\*\*\* ?END OF", raw)[0]
    paras = [" ".join(p.replace("_", "").split()) for p in re.split(r"\r?\n\s*\r?\n", raw)]
    paras = [html.escape(p, quote=False) for p in paras if len(p.split()) > 6]
    return ["</p><p>".join(paras[i:i + 60]).replace("&amp;", "and") for i in range(0, len(paras), 60)]


def first():
    out, row = [], []
    for x in SAID + ["p"]:
        if x == "p":
            out, row = out + [" ".join(row)], []
        else:
            row.append(x[0])
    return "</p><p>".join(out)


def shoot(pw, lang, tmp):
    c = Case(pw, "chromium", tmp)
    c.ctl(delay=0.004, shrink=False, script={o: [b, z] for o, b, z in (x for x in SAID if x != "p")}, meaning=MEANING[lang])
    st = c.app.settings
    if lang == "en":
        st.update({"native": "en"})
        text.use(c.app.packs.words)
    ids = []
    for name, title, author, color in BOOKS:
        fx.png = lambda *a, **k: cover(title, author, color)  # noqa: B023
        body = chapters(name)
        ids.append(c.add(fx.epub(tmp / f"{name}.epub", title=title, author=author, chapters=([first()] + body[1:]) if name == "1342" else body)))
    c.ctx.close()
    c.ctx = c.br.new_context(viewport=SIZE, device_scale_factor=1.5, locale="zh-TW" if lang == "zh" else "en-US")
    c.pg = c.ctx.new_page()
    snap = lambda n: (c.pg.screenshot(path=str(OUT / f"{lang}_{n}.png")), print(lang, n, flush=True))
    st.update({"mode": "compare", "compare_left": "simple", "compare_right": "zh" if lang == "zh" else "original"})
    for i in ids:
        c.app.books.set_state(i, {"view": "rewrite"})
    c.app.grades.rest = 0
    c.app.grades.changed()
    c.app.start_engine()
    c.open(ids[0])
    c.pg.wait_for_function("__gr.flow.ch.paras.length > 5 && __gr.flow.cmp.on", timeout=15000)
    c.until("__gr.flow.state().green", 12)
    c.rest(1500)
    c.js("() => __gr.flow.swap()")
    c.rest(9000)  # 等通知收起來
    c.pg.mouse.move(400, 3)
    c.rest(600)
    snap("compare")
    # 查字：點左邊那一頁的字
    spot = c.js("""(w) => { const d = __gr.flow.cmp.doc, f = __gr.flow.cmp.frame.getBoundingClientRect(), t = d.createTreeWalker(d.body, 4); let n;
      while ((n = t.nextNode())) { const i = n.data.indexOf(w); if (i < 0) continue; const r = d.createRange(); r.setStart(n, i); r.setEnd(n, i + w.length); const b = r.getBoundingClientRect(); if (b.width) return [f.left + b.left + b.width / 2, f.top + b.top + b.height / 2]; } }""",
                WORD[lang])
    c.pg.mouse.click(*spot)
    c.pg.wait_for_selector(".read-card")
    c.rest(1500)
    snap("card")
    st.update({"prep": True})
    c.pg.goto(c.base + "/")
    c.until("document.querySelectorAll('.gr-book').length >= 5", 10)
    c.rest(9000)
    snap("shelf")
    print([e for e in c.errs][:4])
    c.close()


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for lang in ("zh", "en"):
        if ONLY in ("", lang):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t, sync_playwright() as pw:
                shoot(pw, lang, pathlib.Path(t))
