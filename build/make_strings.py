"""介面文字：從程式碼找出全部要翻的句子，跟語言包的 ui.json 對。
python3 build/make_strings.py              每個母語漏了哪幾句、多了哪幾句（改過中文的會列出最像的那一句）
python3 build/make_strings.py --list       全部句子，一行一句
python3 build/make_strings.py --missing en 漏的句子印成 JSON，翻好貼回 packs/native/en/ui.json
句子怎麼寫看 ui/text.js、graded_reader/text.py；有沒有忘了包由 tests/check_strings.py 擋。"""
import ast
import difflib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
HAN = re.compile(r"[\u3400-\u9fff\u3001-\u303f\uff00-\uffef]")   # 只有全形空白（分隔用）的不算
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}
WORDS_BEFORE_REGEX = {"return", "typeof", "case", "in", "of", "delete", "void", "throw", "new", "else", "do"}


class Found:
    """一句：line、key（對照表的鑰匙）、ok＝包過、calls＝外面一層層是哪些呼叫。"""
    def __init__(self, file, line, key, ok, calls):
        self.file, self.line, self.key, self.ok, self.calls = file, line, key, ok, calls


def _escape(src, i):
    """src[i] 是反斜線後面那個字。回傳 (字, 下一個位置)。"""
    c = src[i]
    if c == "u":
        m = re.compile(r"u\{([0-9a-fA-F]+)\}|u([0-9a-fA-F]{4})").match(src, i)
        return chr(int(m[1] or m[2], 16)), m.end()
    if c == "x":
        return chr(int(src[i + 1:i + 3], 16)), i + 3
    return ("" if c == "\n" else ESCAPES.get(c, c)), i + 1


def in_js(src, file=""):
    """只認得註解、字串、樣板、正規表示式與括號，夠找句子了。"""
    out = []

    def code(i, calls, inside):
        """從 i 讀到最後，或讀到收掉 ${ 的那個 }（inside）。"""
        stack, last = list(calls), ""        # last＝前一個有意義的東西
        while i < len(src):
            c = src[i]
            if c.isspace():
                i += 1
            elif src.startswith("//", i):
                i = (src.find("\n", i) + 1) or len(src)
            elif src.startswith("/*", i):
                i = src.index("*/", i) + 2
            elif c in "'\"":
                start, text = i, ""
                i += 1
                while src[i] != c:
                    if src[i] == "\\":
                        x, i = _escape(src, i + 1)
                        text += x
                    else:
                        text += src[i]
                        i += 1
                i += 1
                note(start, text, bool(stack) and stack[-1] == "tr", stack)
                last = "'"
            elif c == "`":
                i = template(i, stack, last == "tr")
                last = "`"
            elif c == "/" and (not last or last in WORDS_BEFORE_REGEX or not (last[-1].isalnum() or last[-1] in "_$)]}'`")):
                i, group = i + 1, False
                while src[i] != "/" or group:
                    group = src[i] == "[" or (group and src[i] != "]")
                    i += 2 if src[i] == "\\" else 1
                i, last = i + 1, "'"
            elif c.isalnum() or c in "_$":
                m = re.compile(r"[\w$]+(?:\??\.[\w$]+)*").match(src, i)
                i, last = m.end(), m[0]
            else:
                if c in "([{":
                    stack.append(last if c == "(" else "")
                elif c in ")]}":
                    if inside and c == "}" and len(stack) == len(calls):
                        return i + 1
                    stack.pop()
                i, last = i + 1, c
        return i

    def template(i, stack, tagged):
        start, key, n = i, "", 0
        i += 1
        while src[i] != "`":
            if src[i] == "\\":
                x, i = _escape(src, i + 1)
                key += x
            elif src.startswith("${", i):
                key += f"{{{n}}}"
                n += 1
                i = code(i + 2, [*stack, ""], True)
            else:
                key += src[i]
                i += 1
        note(start, key, tagged, stack)
        return i + 1

    def note(start, key, ok, stack):
        if HAN.search(key) or ok:
            out.append(Found(file, src.count("\n", 0, start) + 1, key, ok, [s for s in stack if s]))

    code(0, [], False)
    return sorted(out, key=lambda f: f.line)


def in_py(src, file=""):
    tree, out, above = ast.parse(src), [], {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            above[c] = n
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            key, k = "", 0
            for v in n.values:
                key += v.value if isinstance(v, ast.Constant) else f"{{{k}}}"
                k += not isinstance(v, ast.Constant)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and not isinstance(above.get(n), (ast.JoinedStr, ast.Expr)):
            key = n.value
        else:
            continue
        up, calls = n, []
        while up in above and not isinstance(up, ast.stmt):
            up = above[up]
            if isinstance(up, ast.Call):
                calls.insert(0, ast.unparse(up.func))
        call = above.get(n)
        ok = isinstance(n, ast.Constant) and isinstance(call, ast.Call) and ast.unparse(call.func) in ("tr", "mark") and call.args[0] is n
        if HAN.search(key) or ok:
            out.append(Found(file, n.lineno, key, ok, calls))
    return sorted(out, key=lambda f: f.line)


def in_page(src, file=""):
    """頁面檔標籤中間的字，由 server.py 的 in_native() 換。"""
    return [Found(file, src.count("\n", 0, m.start()) + 1, m[1], True, []) for m in re.finditer(r">([^<>]*[\u4e00-\u9fff][^<>]*)<", src)]


def scan(root=ROOT):
    out = []
    for folder, kind, read in (("web", "*.html", in_page), ("web", "*.js", in_js), ("ui", "*.js", in_js), ("graded_reader", "*.py", in_py)):
        for f in sorted((root / folder).rglob(kind)):
            if "vendor" not in f.parts:
                out += read(f.read_text(encoding="utf-8"), f.relative_to(root).as_posix())
    return out


def keys(found):
    """要翻的句子，照出現的順序。"""
    return list(dict.fromkeys(f.key for f in found if f.ok))


def compare(want, have):
    """[漏的], [(多的, 最像的漏句或空的)]"""
    missing = [k for k in want if k not in have]
    return missing, [(k, (difflib.get_close_matches(k, missing, 1, .6) or [""])[0]) for k in have if k not in set(want)]


def main(args):
    want = keys(scan())
    if args[:1] == ["--list"]:
        print("\n".join(k.replace("\n", "\\n") for k in want))
        return 0
    files = {f.parent.name: json.loads(f.read_text(encoding="utf-8")) for f in sorted((ROOT / "packs/native").glob("*/ui.json"))}
    if args[:1] == ["--missing"]:
        print(json.dumps({k: "" for k in compare(want, files.get(args[1], {}))[0]}, ensure_ascii=False, indent=1))
        return 0
    print(f"程式裡有 {len(want)} 句")
    for code, have in files.items():
        missing, more = compare(want, have)
        print(f"{code}：漏 {len(missing)} 句、多 {len(more)} 句")
        for k in missing:
            print("  漏", repr(k))
        for k, near in more:
            print("  多", repr(k), f"← 改成 {near!r}？" if near else "")
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
