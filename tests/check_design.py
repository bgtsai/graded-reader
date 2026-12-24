"""頁面有沒有照設計系統（docs/設計系統.md）：只看程式碼，不開瀏覽器，1 秒內跑完。改了 web/ 的樣式或畫面就跑，Actions 也會擋。
為什麼要有：以前規則只寫在文件裡，頁面覺得間距不對就自己補一行，同一種東西每一頁長得不一樣，要等使用者看出來。

python3 tests/check_design.py [--mutants]
1. 頁面的樣式不能改設計系統元件（gr-…）的外觀：間距、字級、顏色、圓角、陰影、高度。覺得不對就改 ui/gr-ui.css，或在那裡加一種變化。
   跟元件掛在同一個元素上的名稱（'gr-row s-bin' 的 s-bin）一樣算。頁面能決定的只有放在哪裡、多寬。
2. 頁面不寫死顏色；間距、字級、行高、圓角只能用 --gr- 的變數。
3. 程式不直接寫 style 的間距、字級、顏色（書的內容除外）。
4. 按鈕、輸入框、選單一律用元件，不自己做。"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLACE = re.compile(r"(?:flex|flex-\w+|order|align-self|justify-self|align-items|justify-content|grid[\w-]*|width|min-width|max-width|position|inset|top|left|right|bottom|z-index|display|visibility"
                   r"|overflow[\w-]*|text-overflow|white-space|word-break|text-align|cursor|pointer-events|transform|min-height|font-variant-numeric|letter-spacing|user-select|-webkit-[\w-]+|--[\w-]+)$")
SPACE = re.compile(r"(?:margin|padding|gap|row-gap|column-gap|font|font-size|line-height|border-radius)[\w-]*$")
RAW = re.compile(r"(?<![\w.-])(?:[2-9]|[1-9]\d+)(?:\.\d+)?px")
COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\(")
STATE = {"gr", "gr-dark", "gr-paper", "gr-paper-dark", "gr-dress"}
# 真的要例外的寫在這裡，每一條要有理由
ALLOW = {
    ("read.css", "body"): "書載入前的底色，那時還沒有主題",
    ("read.css", ".read-loading"): "同上",
    ("read.css", "0%,60%"): "閱讀器自己的面板裡沒有我們的變數，給備援值",
    ("read.css", "html.cwfm-ipad-fs .cwfm-toolbar-top"): "閱讀器的工具列，不是我們的元件",
    ("read.css", ".cwfm-settings-panel .read-set .gr-step>input"): "閱讀器會替面板裡所有輸入框加框線，要拿掉",
    ("read.css", ".gr.read-search .gr-input"): "同上",
    ("shelf.css", ".l-qr"): "QR 碼一定要白底才掃得到",
}
JS_OK = {"web/reader/compare.js": "排的是書的內文，數字來自書與使用者的設定", "web/reader/marks.js": "書的內文：照抄原文的斜體",
         "web/boot.js": "程式載不進來時的說明，那時樣式也可能沒有"}
OWN_CONTROL = {"read-item", "read-hit", "w-row", "read-tool"}  # 整列可以按的選項；閱讀器工具列上的圖示（外觀是閱讀器的）


def rules(css):
    """[(選擇器, {屬性: 值})]，@media 裡面的也算。"""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        yield m[1].strip(), {k.strip(): v.strip() for k, v in (d.split(":", 1) for d in m[2].split(";") if ":" in d)}


def subject(selector):
    """最後那個元素：樣式真正改到的是它。"""
    s = re.sub(r"::?[\w-]+$", "", selector.strip())
    depth, cut = 0, 0
    for i, c in enumerate(s):
        depth += (c in "([") - (c in ")]")
        if not depth and c in " >+~":
            cut = i + 1
    return re.sub(r":not\([^()]*\)", "", s[cut:])


def split(selector):
    out, depth, start = [], 0, 0
    for i, c in enumerate(selector):
        depth += (c in "([") - (c in ")]")
        if c == "," and not depth:
            out.append(selector[start:i])
            start = i + 1
    return [x.strip() for x in [*out, selector[start:]]]


def look(files):
    """files＝{路徑: 內容}。回傳 [(哪一條, 哪裡, 說明)]"""
    bad, worn = [], {}  # worn：頁面的名稱 → 跟哪些元件掛在一起
    for path, code in files.items():
        if path.endswith(".js"):
            for q in re.findall(r"['`\"]((?:[\w-]+ )*gr-[\w-]+(?: [\w-]+)*)['`\"]", code):
                names = q.split()
                for n in names:
                    if not n.startswith("gr-"):
                        worn.setdefault(n, set()).update(x for x in names if x.startswith("gr-") and x not in STATE)
    for path, code in files.items():
        name = pathlib.PurePath(path).name
        if path.endswith(".css"):
            for selector, d in rules(code):
                if (name, selector) in ALLOW:
                    continue
                for one in split(selector):
                    classes = re.findall(r"\.([\w-]+)", subject(one))
                    parts = {c for c in classes if c.startswith("gr-") and c not in STATE} | {x for c in classes for x in worn.get(c, ())}
                    parts -= {"gr-box", "gr-panel", "gr-card"}  # 框的位置與內距由頁面決定，外觀照樣不准，見下
                    words = parts and all(p == "gr-sm" or p.startswith("gr-t-") for p in parts)  # 只是字的大小，框可以是頁面自己的
                    wrong = [k for k in d if parts and not PLACE.match(k) and not (k == "gap" and "display" in d) and not (words and k.startswith(("background", "border")))]
                    if wrong:
                        bad.append(("改了元件的外觀", f"{name} {one}", "、".join(wrong)))
                    if {"gr-box", "gr-panel", "gr-card"} & ({c for c in classes} | {x for c in classes for x in worn.get(c, ())}) and any(k.startswith(("background", "box-shadow", "border-radius")) for k in d):
                        bad.append(("改了元件的外觀", f"{name} {one}", "框的底色、陰影、圓角"))
                for k, v in d.items():
                    if COLOR.search(v):
                        bad.append(("寫死顏色", f"{name} {selector}", f"{k}:{v}"))
                    if SPACE.match(k) and RAW.search(v):
                        bad.append(("寫死間距", f"{name} {selector}", f"{k}:{v}"))
        elif path not in JS_OK:
            for m in re.finditer(r"\.style\.(margin\w*|padding\w*|gap|font\w*|lineHeight|color|background\w*|borderRadius|boxShadow)\s*=(?!=)|\.style\.cssText\s*=|style=\\?[\"']", code):
                bad.append(("程式直接寫樣式", f"{path}:{code[:m.start()].count(chr(10)) + 1}", m[0]))
            for m in re.finditer(r"el\('(button|input|select|textarea)'(?:, ([^)\n]*))?\)", code):
                names = set(re.findall(r"[\w-]+", m[2] or ""))
                if any(n.startswith("gr-") for n in names) or names & OWN_CONTROL or "type = 'file'" in code[m.end():m.end() + 60]:
                    continue
                bad.append(("沒有用元件", f"{path}:{code[:m.start()].count(chr(10)) + 1}", m[0]))
    return bad


def read():
    out = {}
    for p in sorted((ROOT / "web").rglob("*")):
        if p.suffix in (".css", ".js") and "vendor" not in p.parts:
            out[p.relative_to(ROOT).as_posix()] = p.read_text(encoding="utf-8")
    return out


# (改哪一檔, 加上什麼, 應該抓到哪一條)。前兩條是真的發生過的寫法
MUTANTS = [
    ("web/shelf.css", ".r-set>.gr-row+.gr-sm{margin-top:var(--gr-s2)}", "改了元件的外觀"),
    ("web/shelf.css", ".s-bin{margin-top:var(--gr-s3)}", "改了元件的外觀"),
    ("web/words.css", "@media (hover:hover){.w-x .gr-btn:hover{color:red}}", "改了元件的外觀"),
    ("web/setup.css", ".u-box{background:none}", "改了元件的外觀"),
    ("web/shelf.css", ".mine{color:#123456}", "寫死顏色"),
    ("web/shelf.css", ".mine{margin-top:7px}", "寫死間距"),
    ("web/shelf.js", "\nnode.style.marginTop = '8px';", "程式直接寫樣式"),
    ("web/shelf.js", "\nconst x = el('button', 'mine');", "沒有用元件"),
    ("web/shelf.css", ".mine{margin-top:var(--gr-s2)}\n.gr .gr-btn.mine2{flex:0 0 auto;width:100%}", None),
]

if __name__ == "__main__":
    files = read()
    found = look(files)
    for rule, where, more in found:
        print(f"FAIL {rule}：{where}　{more}")
    print("全部通過" if not found else f"{len(found)} 項沒過")
    missed = 0
    if "--mutants" in sys.argv and not found:
        for path, extra, want in MUTANTS:
            got = [r for r, _, _ in look({**files, path: files[path] + "\n" + extra})]
            hit = got == [want] if want else not got
            missed += not hit
            print("反證", "抓到" if hit else "沒抓到", extra.strip()[:70], "" if hit else got)
    sys.exit(bool(found or missed))
