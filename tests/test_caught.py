"""反證的跳過（caught.py）對不對：沒變的跳過、變了的一定重跑。拿一個小小的假專案真的跑，3 秒。--mutants 約 40 秒。"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_doubt  # noqa: E402

BAD = []
FILES = {
    "graded_reader/a.py": "ONE = 1\nTWO = 2\n\n\ndef more():\n    return ONE\n",
    "graded_reader/b.py": "THREE = 3\n",
    "tests/test_shared.py": "def helper(x):\n    return x\n\n\ndef other():\n    return 1\n\n\nif __name__ == '__main__':\n    other()\n",
    "tests/test_toy.py": '''"""假的測試；說明裡提到 test_shared.py 不算用到。"""
import caught
from test_shared import helper

MUTANTS = [
    ("a.py", "ONE = 1", "ONE = 1  # 對照", None),
    ("a.py", "ONE = 1", "ONE = 9", "一"),
    ("a.py", "TWO = 2", "TWO = 9", "二"),
    ("b.py", "THREE = 3", "THREE = 9", "三"),
]
WRONG = ""


for m in caught.left(MUTANTS):
    print("RAN", helper(m[3] or "對照"))
    caught.mark(m, m[3] != WRONG)
''',
}


def check(name, good, more=""):
    if not good:
        BAD.append(name)
    print("ok  " if good else "FAIL", name, "" if good else f"  {more}", flush=True)


def run(root):
    def write(file, old, new):
        p = root / file
        s = p.read_text(encoding="utf-8")
        assert s.count(old) == 1, (file, old)
        p.write_text(s.replace(old, new), encoding="utf-8")

    def go(*args, **env):
        clean = {k: v for k, v in os.environ.items() if k not in ("CI", "ONLY", "CAUGHT")}
        r = subprocess.run([sys.executable, "tests/test_toy.py", *args], cwd=root, env={**clean, "PYTHONIOENCODING": "utf-8", **env}, capture_output=True, text=True, encoding="utf-8")
        assert not r.returncode, r.stderr
        return " ".join(x[4:] for x in r.stdout.splitlines() if x.startswith("RAN ")), r.stdout

    for file, text in FILES.items():
        (root / file).parent.mkdir(exist_ok=True)
        (root / file).write_text(text, encoding="utf-8")
    shutil.copy(HERE / "caught.py", root / "tests")
    all_ = "對照 一 二 三"

    def same(name, want, *args, **env):
        got, out = go(*args, **env)
        check(name, got == want, (got, want))
        return out
    same("第一次全部跑", all_)
    out = same("都沒改：只剩對照", "對照")
    check("說跳過幾條", "跳過 3 條" in out, out)
    write("graded_reader/a.py", "    return ONE\n", "    return ONE + 0\n")
    same("改了程式：同一個檔的都重跑，別的檔跳過", "對照 一 二")
    same("重跑過就記住", "對照")
    write("tests/test_toy.py", 'print("RAN"', 'print( "RAN"')
    same("改了測試：全部重跑", all_)
    write("tests/test_shared.py", "    return x\n", "    return str(x)\n")
    same("改了借用的那一段：全部重跑", all_)
    write("tests/test_shared.py", "def other():\n    return 1", "def other():\n    return 2")
    same("別的測試檔裡沒用到的那一段：跳過", "對照")
    write("tests/test_toy.py", "TWO = 9", "TWO = 8")
    same("改了一條反證：只跑那一條", "對照 二")
    same("--all 全部跑", all_, "--all")
    same("Actions 上全部跑", all_, CI="true")
    same("ONLY 指定的照跑", all_, ONLY="x")
    write("tests/test_toy.py", 'WRONG = ""', 'WRONG = "三"')
    same("沒抓到的那一次", all_)
    same("沒抓到的不記住", "對照 三")
    write("tests/test_toy.py", '    ("b.py", "THREE = 3", "THREE = 9", "三"),\n', "")
    same("表裡拿掉一條，其他照樣跳過", "對照")
    notes = json.loads((root / "tests/caught.json").read_text(encoding="utf-8"))
    check("拿掉的紀錄也拿掉", len(notes["test_toy"]) == 2, notes)


MUTANTS = [
    ("tests/caught.py", "import contextlib\n", "import contextlib  # 對照\n", None),
    ("tests/caught.py", "str(at.relative_to(ROOT)), _read(at), repr(row)", "str(at.relative_to(ROOT)), repr(row)", "改了程式"),
    ("tests/caught.py", "_hash(_test(test), str(", "_hash(str(", "改了測試"),
    ("tests/caught.py", "                    ask(f\"{n.module}.py\", None if a.name == \"*\" else a.name)", "                    pass", "改了借用的那一段"),
    ("tests/caught.py", "name is None or name in mine or not mine", "True", "沒用到的那一段"),
    ("tests/caught.py", 'any(x.endswith("MUTANTS") for x in mine) or ', "", "改了一條反證"),
    ("tests/caught.py", "if hit and state else mine.pop(name, None)", "", "沒抓到的不記住"),
    ("tests/caught.py", "if EVERY or ", "if ", "--all"),
    ("tests/caught.py", ' or bool(os.environ.get("CI"))', "", "Actions 上"),
    ("tests/caught.py", ' or os.environ.get("ONLY") or not state', " or not state", "ONLY 指定的"),
    ("tests/caught.py", "    if control(row):", "    if False:", "只剩對照"),
    ("tests/caught.py", "for k in list(mine) if k not in now", "for k in ()", "拿掉的紀錄"),
    ("tests/caught.py", " and id(n) not in says", "", "沒用到的那一段"),
]


if __name__ == "__main__":
    if "--mutants" in sys.argv:
        test_doubt.MUTANTS = MUTANTS
        sys.exit(bool(test_doubt.mutants("tests/test_caught.py")))
    with tempfile.TemporaryDirectory() as t:
        run(pathlib.Path(t))
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
