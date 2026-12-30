"""兩條執行緒各握一個鎖、互相等對方，整個程式就不動了（死結）。真的撞上要剛好同時，跑一百次才幾次；這支看的是「拿鎖的先後順序」，跑一次就看得出來。
LOCKS=/tmp/locks.json python3 tests/lock_order.py tests/test_zh_book.py --no-pages    跟平常一樣跑那支測試，結束時印出有沒有「甲→乙、乙→甲」兩種順序都出現過"""
import atexit
import json
import os
import pathlib
import runpy
import sys
import threading

HERE = pathlib.Path(__file__).resolve().parent
PROGRAM = str(HERE.parent / "graded_reader")
KEEP = pathlib.Path(os.environ.get("LOCKS", ""))
real, realr = threading.Lock, threading.RLock
mine, edges, guard = threading.local(), {}, real()


def stack(skip):
    f, out = sys._getframe(skip), []
    while f and len(out) < 6:
        name = f.f_code.co_filename
        if name.startswith(PROGRAM):
            out.append(f"{name[len(PROGRAM) + 1:]}:{f.f_lineno} {f.f_code.co_name}")
        f = f.f_back
    return " ← ".join(out)


class Watched:
    def __init__(self, lock, name):
        self.lock, self.name = lock, name

    def acquire(self, *a, **k):
        held = mine.__dict__.setdefault("held", [])
        # 自己已經握著的（RLock 再拿一次）不會等；不等的（blocking=False）也不會卡住
        if not any(h is self for h in held) and (a[0] if a else k.get("blocking", True)):
            for h in held:
                if h.name != self.name and (h.name, self.name) not in edges:
                    with guard:
                        edges.setdefault((h.name, self.name), stack(2))
        got = self.lock.acquire(*a, **k)
        if got:
            held.append(self)
        return got

    def release(self):
        held = mine.__dict__.setdefault("held", [])
        for i in range(len(held) - 1, -1, -1):
            if held[i] is self:
                del held[i]
                break
        self.lock.release()

    __enter__ = acquire

    def __exit__(self, *_):
        self.release()

    def __getattr__(self, k):   # Condition 要用的 _is_owned、_release_save、locked
        return getattr(self.lock, k)


def watched(make):
    def new():
        f = sys._getframe(1)
        while f and f.f_code.co_filename == threading.__file__:   # Condition() 自己做的鎖，算在寫它的那一行
            f = f.f_back
        name = f.f_code.co_filename
        return Watched(make(), f"{name[len(PROGRAM) + 1:]}:{f.f_lineno}") if name.startswith(PROGRAM) else make()
    return new


def loops():
    """每一圈互相等的鎖，只列一次。"""
    to, found = {}, set()
    for a, b in edges:
        to.setdefault(a, set()).add(b)

    def walk(path):
        for n in sorted(to.get(path[-1], ())):
            if n == path[0]:
                found.add(tuple(path))
            elif n > path[0] and n not in path and len(path) < 5:
                walk([*path, n])
    for a in sorted(to):
        walk([a])
    return sorted(found)


def report(leave=os._exit):
    if KEEP.is_file():   # LOCKS=檔案：把好幾支測試看到的合起來算，一支只走到「甲→乙」、另一支只走到「乙→甲」也看得出來
        edges.update({tuple(k): v for k, v in json.loads(KEEP.read_text(encoding="utf-8")) if tuple(k) not in edges})
    if KEEP.name:
        KEEP.write_text(json.dumps([[k, v] for k, v in edges.items()], ensure_ascii=False), encoding="utf-8")
    got = loops()
    for way in got:
        print("FAIL 拿鎖的順序會互相等：")
        for a, b in zip(way, (*way[1:], way[0])):
            print(f"     握著 {a} 去拿 {b}：{edges[a, b]}")
    print(f"拿鎖的順序：{len(edges)} 種，" + (f"{len(got)} 圈會互相等" if got else "沒有會互相等的"), flush=True)
    if got:
        leave(1)


if __name__ == "__main__":
    threading.Lock, threading.RLock = watched(real), watched(realr)
    atexit.register(report)
    leave = os._exit
    os._exit = lambda code: (report(leave), leave(code))   # 有幾支測試最後直接離開，不會走到 atexit
    sys.argv = sys.argv[1:]
    sys.path.insert(0, str(HERE))
    runpy.run_path(sys.argv[0], run_name="__main__")
