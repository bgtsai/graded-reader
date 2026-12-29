"""現在是誰在用。一個請求、背景做的一件事，從頭到尾都算在一個人身上。

資料庫裡問「是誰的」一律用 me()（db.py 接上的），不必把人一路傳下去。
另外開執行緒時不會跟著過去（會變回第 1 個人），要用 carry() 包起來。"""
import contextlib
import contextvars

FIRST = 1   # 第 1 個人：以前的資料都是他的，也是管理者
_now = contextvars.ContextVar("person", default=FIRST)


def me():
    return _now.get()


@contextlib.contextmanager
def acting(person):
    token = _now.set(person)
    try:
        yield
    finally:
        _now.reset(token)


def carry(fn):
    """到別的執行緒去做，還是算現在這個人的。"""
    person = me()

    def run(*args, **kw):
        with acting(person):
            return fn(*args, **kw)
    return run


def everyone(db):
    """家裡現在有哪些人，照加入的順序。"""
    return [r["id"] for r in db.all("SELECT id FROM person WHERE gone_at IS NULL ORDER BY id")]
