"""反證抓到過、之後都沒變的，下次跳過。紀錄在 caught.json（跟程式一起進 repo：每次開工都是新的環境，只放本機就等於沒記）。

一條反證的結果看三樣，任何一樣變了就重跑：
1. 測試：這支測試檔，加上 tests/ 裡別的檔它用得到的那幾段（import 的、當成程式跑的），一層一層找下去。
2. 被改壞的那個檔案，整份都算，不是只看要改的那一段：同一個檔案別處多一道防護，舊的反證也會打不到。
3. 這一條反證自己（改哪裡、改成什麼、要抓到什麼）。改了別條不影響它。
防護多在「另一個檔案」時看不出來，所以 GitHub Actions 上一律全跑；要自己全跑加 --all。對照（什麼都沒改壞）每次都跑。
寫了 ONLY= 就是指定要跑那幾條，不跳過。"""
import ast
import contextlib
import functools
import hashlib
import json
import os
import pathlib
import re
import sys
import threading

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
NOTES = pathlib.Path(os.environ.get("CAUGHT") or HERE / "caught.json")
ENDS = (".js", ".py", ".css", ".json", ".html")
EVERY = "--all" in sys.argv or bool(os.environ.get("CI"))
sys.argv[:] = [a for a in sys.argv if a != "--all"]
_lock, _state = threading.Lock(), {}


def place(file):
    """反證表裡寫的檔案在哪裡，不是檔案就是 None。"""
    return next((p for p in (ROOT / file, ROOT / "graded_reader" / file, ROOT / "web/reader" / file) if p.is_file()), None) if file.endswith(ENDS) else None


def where(row, whole=""):
    """（要改的檔案, 原文, 改成什麼）。三種寫法：（檔案, 原文, …）、（說明, 檔案, 原文, …）、整張表改同一個檔案的（原文, …）；
    （模組, 函式, …）是換掉整個函式，改成什麼是 None。看不出是哪個檔案，第一個是 None。"""
    text = [x if isinstance(x, str) else "" for x in row]
    k = next((k for k in (0, 1) if place(text[k])), None)
    if k is not None:
        return place(text[k]), text[k + 1], row[k + 2] if len(row) > k + 2 else None
    if place(whole):
        return place(whole), text[0], row[1]
    return (place(f"{text[0]}.py"), f"def {text[1]}(", None) if place(f"{text[0]}.py") else (None, text[0], None)


def control(row):
    """對照：什麼都沒改壞。"""
    return None in row or "什麼都沒改壞" in row or str(row[0]).startswith("對照") or not any(row[1:3])


def _read(path):
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


@functools.lru_cache(None)
def _tree(path):
    return ast.parse(_read(path))


def _names(stmt):
    """最外層這一句取了哪些名字。"""
    if isinstance(stmt, (ast.FunctionDef, ast.ClassDef)):
        return {stmt.name}
    if isinstance(stmt, (ast.Import, ast.ImportFrom)):
        return {(a.asname or a.name).split(".")[0] for a in stmt.names}
    at = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target] if isinstance(stmt, (ast.AnnAssign, ast.AugAssign)) else []
    return {n.id for t in at for n in ast.walk(t) if isinstance(n, ast.Name)}


def used(path):
    """這支測試用得到的程式：{檔名: 那幾段}。自己整份都算（去掉反證表，每一條自己算自己的）；別的測試檔只算用得到的那幾段，
    不然 test_flow.py 自己多考一項，借用它的四十支都要重跑。"""
    there = {p.name: p for p in HERE.iterdir() if p.is_file() and p.stem != "caught"}
    take, todo, seen = {}, [(path.name, None)], set()

    def ask(file, name=None):   # name 沒寫＝整份
        if file in there and (file, name) not in seen:
            seen.add((file, name))
            todo.append((file, name))

    def walk(file, node):
        body, alias, inside = _tree(there[file]).body, {}, set()
        for s in ast.walk(ast.Module([*(x for x in body if isinstance(x, ast.Import)), node], [])):
            if isinstance(s, ast.Import):
                alias |= {(a.asname or a.name): f"{a.name}.py" for a in s.names}
        says = {id(n.value) for n in ast.walk(node) if isinstance(n, ast.Expr)}   # 說明文字裡提到別的檔，不算用到
        for n in ast.walk(node):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and alias.get(n.value.id) in there:
                inside.add(n.value)
                ask(alias[n.value.id], n.attr)
            elif isinstance(n, ast.ImportFrom):
                for a in n.names:
                    ask(f"{n.module}.py", None if a.name == "*" else a.name)
            elif isinstance(n, ast.Name) and n not in inside:
                ask(alias[n.id]) if alias.get(n.id) in there else ask(file, n.id)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) < 200 and id(n) not in says:   # 當成程式跑的、用名字載入的
                for x in {f"{n.value}.py", *re.findall(r"[\w.]+\.\w+", n.value)}:
                    ask(x)

    while todo:
        file, name = todo.pop(0)
        if there[file].suffix != ".py":
            take[file] = {0: _read(there[file])}
            continue
        lines = _read(there[file]).split("\n")
        for s in _tree(there[file]).body:
            mine = _names(s)
            if any(x.endswith("MUTANTS") for x in mine) or s.lineno in take.get(file, {}):
                continue
            if file != path.name and isinstance(s, ast.If) and "__name__" in ast.dump(s.test):
                continue
            # 沒有取名字的（改路徑、設定環境）只要用到這個檔就算；import 只有自己那份才走進去，別人的等用到那個名字
            if name is None or name in mine or not mine:
                first = min([s.lineno, *(d.lineno for d in getattr(s, "decorator_list", []))])
                take.setdefault(file, {})[s.lineno] = "\n".join(lines[first - 1:s.end_lineno])
                if not isinstance(s, ast.Import):
                    walk(file, s)
    return {f: "\n".join(x for _, x in sorted(parts.items())) for f, parts in sorted(take.items())}


def _hash(*parts):
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


def _main():
    return pathlib.Path(sys.modules["__main__"].__file__).resolve()


@functools.lru_cache(None)
def _test(path):
    return _hash(*(f"{name}\n{text}" for name, text in used(path).items()))


def look(row, test=None, whole=None):
    """（這一條的名字, 現在的樣子）。看不出改哪個檔案、或表裡有函式的，樣子是空的：不敢跳過。"""
    test = test or _main()
    at, _, _ = where(row, getattr(sys.modules["__main__"], "MUTANTS_IN", "") if whole is None else whole)
    name = _hash(repr(row))
    if not at or not all(x is None or isinstance(x, (str, int)) for x in row):
        return name, ""
    return name, _hash(_test(test), str(at.relative_to(ROOT)), _read(at), repr(row))


def _notes():
    try:
        return json.loads(_read(NOTES))
    except FileNotFoundError:
        return {}


@contextlib.contextmanager
def _alone():
    """好幾支測試同時跑，寫的是同一個檔。"""
    with _lock, open(NOTES.with_suffix(".lock"), "w") as f:
        try:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        except ImportError:   # Windows：只有 Actions 在跑，紀錄用完就丟
            pass
        yield


def left(rows, pick=lambda x: x, part=""):
    """還要跑的那幾條。樣子在開始跑之前就記下來：跑到一半改了檔案，記的還是真的跑過的那一份。
    pick：rows 的每一格不是反證本身時（enumerate），怎麼拿到它。part：一支測試有兩張表時，這一張叫什麼。"""
    rows, test = list(rows), _main().stem + part
    was, out, now = _notes().get(test, {}), [], set()
    for x in rows:
        row = tuple(pick(x))
        name, state = look(row)
        _state[row] = name, state, test
        now.add(name)
        if EVERY or os.environ.get("ONLY") or not state or was.get(name) != state:
            out.append(x)
    if len(out) < len(rows):
        print(f"反證 跳過 {len(rows) - len(out)} 條：上次抓到之後，測試與被改的檔案都沒變（要全跑加 --all）", flush=True)
    if not os.environ.get("ONLY"):   # 表裡拿掉的，紀錄也拿掉
        _write(test, lambda mine: [mine.pop(k) for k in list(mine) if k not in now])
    return out


def _write(test, change):
    with _alone():
        all_ = _notes()
        mine = all_.setdefault(test, {})
        before = dict(mine)
        change(mine)
        if mine != before:
            all_ = {k: dict(sorted(v.items())) for k, v in sorted(all_.items()) if v}
            part = NOTES.with_suffix(".part")
            part.write_text(json.dumps(all_, indent=0) + "\n", encoding="utf-8", newline="\n")
            part.replace(NOTES)


def mark(row, hit):
    """跑完一條：抓到就記住，沒抓到就忘掉。"""
    row = tuple(row)
    if control(row):   # 不記，所以每次都跑
        return
    name, state, test = _state[row]
    _write(test, lambda mine: mine.__setitem__(name, state) if hit and state else mine.pop(name, None))


def marking(one):
    """一次跑好幾條的寫法用：one(反證) 回的第一格是有沒有抓到。"""
    def run(row):
        out = one(row)
        mark(row, out[0])
        return out
    return run
