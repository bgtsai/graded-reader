"""每一條反證要改的那段原文還在不在程式裡（剛好一處）。程式改寫過之後反證會默默失效，這支 5 秒內就看得出來。
python3 tests/check_mutants.py"""
import importlib
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
SKIP = {"check_mutants", "check_ui", "check_design", "test_windows", "test_windows_update", "test_browser_guard"}   # 一載入就會開始跑的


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
            for file, old, *_ in rows:
                at = next((p for p in (ROOT / file, ROOT / "graded_reader" / file, ROOT / "web/reader" / file) if p.is_file()), None) if isinstance(file, str) and file else None
                if not isinstance(old, str) or not old:
                    continue
                if not at:
                    if isinstance(file, str) and file.endswith((".js", ".py", ".css", ".json")):   # 檔案搬走、改名了；以前這種直接跳過，看起來像都對得上
                        bad += 1
                        print(f"FAIL {path.stem}：找不到檔案 {file}")
                    continue
                seen += 1
                n = at.read_text(encoding="utf-8").count(old)
                if n != 1 and not (n and path.stem.startswith("check_")):   # check_* 換的是第一處，有好幾處沒關係
                    bad += 1
                    print(f"FAIL {path.stem}：{file} 裡有 {n} 處  {old[:120]!r}")
    sys.argv = argv
    print(f"全部通過（{seen} 條）" if not bad else f"{bad} 條對不上")
    return bad


if __name__ == "__main__":
    sys.exit(bool(main()))
