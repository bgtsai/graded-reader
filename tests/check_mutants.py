"""每一條反證要改的那段原文還在不在程式裡（剛好一處）。程式改寫過之後反證會默默失效，這支 5 秒內就看得出來。
python3 tests/check_mutants.py"""
import importlib
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
SKIP = {"check_mutants", "check_ui", "check_design", "test_windows", "test_windows_update", "test_browser_guard"}   # 一載入就會開始跑的

ENDS = (".js", ".py", ".css", ".json", ".html")


def place(file):
    """反證表裡寫的檔案在哪裡，不是檔案就是 None。"""
    return next((p for p in (ROOT / file, ROOT / "graded_reader" / file, ROOT / "web/reader" / file) if p.is_file()), None) if file.endswith(ENDS) else None


def main():
    argv, sys.argv = sys.argv, sys.argv[:1]
    bad, seen = 0, 0
    for path in sorted([*(ROOT / "tests").glob("test_*.py"), *(ROOT / "tests").glob("check_*.py")]):
        if path.stem in SKIP:
            continue
        module = importlib.import_module(path.stem)
        for name, rows in vars(module).items():
            if path.stem.startswith("check_") and name != "MUTANTS":   # check_strings 的 ALLOW 也是三格的表
                continue
            if not isinstance(rows, list) or not rows or not all(isinstance(x, tuple) and len(x) >= 3 for x in rows):
                continue
            for row in rows:
                text = [x if isinstance(x, str) else "" for x in row]
                if not any(text[:2]):   # 對照：什麼都沒改壞
                    continue
                # 三種寫法：（檔案, 原文, …）、（說明, 檔案, 原文, …）、整張表改同一個檔案的（原文, …）加一行 MUTANTS_IN
                k = next((k for k in (0, 1) if place(text[k])), None)
                at, old = (place(text[k]), text[k + 1]) if k is not None else (place(getattr(module, "MUTANTS_IN", "")), text[0])
                if not at and place(f"{text[0]}.py"):   # （模組, 函式, …）：換掉整個函式的
                    at, old = place(f"{text[0]}.py"), f"def {text[1]}("
                if not at:   # 檔案搬走、改名了，或是看不懂的寫法；以前這種直接跳過，看起來像都對得上
                    if name == "MUTANTS" or text[0].endswith(ENDS):
                        bad += 1
                        print(f"FAIL {path.stem}：看不出要改哪個檔案  {text[:2]}")
                    continue
                if not old:
                    continue
                seen += 1
                n = at.read_text(encoding="utf-8").count(old)
                if n != 1 and not (n and path.stem.startswith("check_")):   # check_* 換的是第一處，有好幾處沒關係
                    bad += 1
                    print(f"FAIL {path.stem}：{at.name} 裡有 {n} 處  {old[:120]!r}")
    sys.argv = argv
    print(f"全部通過（{seen} 條）" if not bad else f"{bad} 條對不上")
    return bad


if __name__ == "__main__":
    sys.exit(bool(main()))
