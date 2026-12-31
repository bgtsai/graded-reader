"""資料庫升級：第 1～20 版每一種舊資料各升級一次，逐筆比對沒有少、沒有變。
python3 tests/test_upgrade.py [--mutants]。ONLY="檢查名稱|…" 只跑幾條反證。

舊資料是照那一版的結構自動填的，所以以後加新的表不用改這裡；內容會被升級改掉的只有 CHANGED 寫的那幾種。"""
import hashlib
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1])
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).parent)]
import caught
from test_desktop import BAD, ONLY, check  # noqa: E402

from graded_reader import db as dbm  # noqa: E402

# 已經發布出去的每一段（v1.1.0 是到第 17 版，v1.2.0 是到第 20 版）。改了一個字，別人的舊資料就會升級成不一樣的樣子
PUBLISHED = {1: "10b917fc5100ecf7", 2: "f61b631e53480947", 3: "2e413dfc8338a826", 4: "4ecb57b35256fcf9", 5: "d11a67d51133a106", 6: "a7a2f5eb1671d599", 7: "35a2b265e6ddae42", 8: "c510b1083ec33f2b", 9: "5bf48298a6baffb5", 10: "7fbbd841577ef378", 12: "ba62e7d64198563e", 13: "c9b41fe10c2103c1", 14: "bc05c76415c9b927", 15: "519e54c1f7f30d14", 17: "f191946d31283b21", 18: "c6677851affb77af", 19: "4d65078cbe55b71f", 20: "6fe6f4abf7046eec"}
LAST = 20
ROWS = 4
JSON = {("batch", "source"): "[]", ("rewrite", "out"): '["他說。",null]', ("rewrite_bin", "out"): '["他說。",null]', ("book", "info"): '{"kind":"text","lang":"en"}'}
STATES = {  # 真的會記在書上的
    1: {"position": {"cfi": "/6/4", "fraction": 0.25}, "bookmarks": {"a": {"cfi": "x"}}, "navhist": [1, 2], "level": "B2", "view": "rewrite", "lang": "en", "prep": {"mode": "pick", "kinds": ["B1"], "paid": True}},
    2: {"level": "C1", "prep_hold": "self", "prep_first": 17.5, "prep_at": "k"},
    3: {"levels": {"fr": "A2"}, "lang": "fr"},
}
SHARED = {"lang"}   # 這幾種全家共用，不抄到各人的
OWNED = ["word", "story", "source", "usage", "device", "feedback", "name_change"]   # 多一欄「是誰的」


def schema(con):
    """每張表有哪些欄位、哪些是主鍵；自動編號用的不算。"""
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]
    return {t: [tuple(r) for r in con.execute(f"PRAGMA table_info({t})")] for t in names}


def fill(con):
    """每張表放幾列：每一欄都有值，最後一列可以空的都空著。"""
    for table, cols in schema(con).items():
        if table == "book_state":
            for book, said in STATES.items():
                con.executemany("INSERT INTO book_state VALUES(?,?,?,?)", [(book, k, json.dumps(v), book + 0.5) for k, v in said.items()])
            continue
        links = {r[3] for r in con.execute(f"PRAGMA foreign_key_list({table})")}
        for n in range(1, ROWS + 1):
            row = []
            for _, name, kind, notnull, _default, pk in cols:
                if n == ROWS and not notnull and not pk:
                    v = None
                elif (table, name) in JSON:
                    v = JSON[table, name]
                elif name in links or kind == "INTEGER":
                    v = n % 2 if name in ("on_shelf", "known", "mine", "exact", "translated") else n
                else:
                    v = n + 0.5 if kind == "REAL" else f"{table}.{name}.{n}　字"
                row.append(v)
            con.execute(f"INSERT OR REPLACE INTO {table} VALUES({','.join('?' * len(row))})", row)   # 第 1 個人是升級時建的，已經有一列
    con.commit()


def rows(con, table, cols):
    return sorted((tuple(r) for r in con.execute(f"SELECT {','.join(cols)} FROM {table}")), key=repr)


def changed(version, table, cols, old):
    """升級本來就會改掉的：第 17 版把沒有選過怎麼看的 level 改名。"""
    if table != "book_state" or version >= 17:
        return old
    chosen = {r[0] for r in old if r[1] == "view"}
    return sorted(((b, "level_old" if k == "level" and b not in chosen else k, *rest) for b, k, *rest in old), key=repr)


def one(folder, version):
    path = folder / f"v{version}.db"
    old = dbm.Database(path, dbm.MIGRATIONS[:version])
    old.close()
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys=ON")
    fill(con)
    was = schema(con)
    names = {t: [c[1] for c in cols] for t, cols in was.items()}
    want = {t: rows(con, t, cols) for t, cols in names.items()}
    con.close()
    dbm.Database(path).close()
    con = sqlite3.connect(path)
    tag = f"第 {version} 版"
    lost = {t: names[t] for t in names if t not in schema(con) or not set(names[t]) <= {c[1] for c in schema(con)[t]}}
    check(f"{tag}：每張表、每一欄都還在", not lost, lost)
    for t, cols in names.items():
        if t not in lost:
            got, wish = rows(con, t, cols), changed(version, t, cols, want[t])
            check(f"{tag}：{t} 逐筆一樣", got == wish and len(got) >= 1, [x for x in got if x not in wish][:2] + [x for x in wish if x not in got][:2])
    check(f"{tag}：升級完對得起來", con.execute("PRAGMA foreign_key_check").fetchall() == [] and con.execute("PRAGMA quick_check").fetchone()[0] == "ok"
          and con.execute("PRAGMA user_version").fetchone()[0] == len(dbm.MIGRATIONS))
    saved = list((folder / "backups").glob(f"v{version}_v{version}_*.db"))
    check(f"{tag}：升級前的備份跟原本一模一樣", len(saved) == 1 and same(saved[0], names, want), saved)
    if version < 18:
        people(con, tag)
    if version == 18:
        check(f"{tag}：外部 API 預設只給自己", {r[0] for r in con.execute("SELECT share FROM source")} == {0})
    if version < 20:
        check(f"{tag}：以前的紀錄都算大家的", {r[0] for r in con.execute("SELECT person FROM batch")} <= {0})
    con.close()
    return path


def same(path, names, want):
    con = sqlite3.connect(path)
    try:
        return all(rows(con, t, cols) == want[t] for t, cols in names.items())
    finally:
        con.close()


def people(con, tag):
    """現有的資料全部算第 1 個人。"""
    now = schema(con)
    if "person" not in now:
        check(f"{tag}：分人的表都有", False)
        return
    check(f"{tag}：只有第 1 個人，是管理者", con.execute("SELECT id, admin, gone_at FROM person").fetchall() == [(1, 1, None)])
    owners = {t: {r[0] for r in con.execute(f"SELECT person FROM {t}")} for t in OWNED if t in now}
    check(f"{tag}：原本的東西都是第 1 個人的", set(owners) == set(OWNED) and all(v <= {1} for v in owners.values()), owners)
    got = con.execute("SELECT person, book_id, on_shelf, added_at, read_at, removed_at FROM person_book ORDER BY book_id").fetchall()
    check(f"{tag}：書架抄過去了", got == con.execute("SELECT 1, id, on_shelf, added_at, read_at, removed_at FROM book ORDER BY id").fetchall() and got, got)
    mine = con.execute("SELECT person, book_id, key, value, updated_at FROM person_state ORDER BY book_id, key").fetchall()
    wish = [r for r in con.execute("SELECT 1, book_id, key, value, updated_at FROM book_state ORDER BY book_id, key").fetchall() if r[2] not in SHARED]
    check(f"{tag}：讀到哪裡、書籤這些抄過去了", mine == wish and wish, [x for x in wish if x not in mine][:2])
    check(f"{tag}：只給自己的、幫手、各人的設定先是空的", all(con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0 for t in ("rewrite_own", "helper", "person_setting")))


def run(folder):
    for n, want in PUBLISHED.items():
        step = dbm.MIGRATIONS[n - 1]
        check(f"發布過的第 {n} 段一字不變", not callable(step) and hashlib.sha256(step.encode()).hexdigest()[:16] == want, None if callable(step) else hashlib.sha256(step.encode()).hexdigest()[:16])
    fresh = dbm.Database(folder / "new.db")
    fresh.close()
    con = sqlite3.connect(folder / "new.db")
    new = schema(con)
    con.close()
    for v in range(1, LAST + 1):
        path = one(folder, v)
        con = sqlite3.connect(path)
        check(f"第 {v} 版：升級完跟全新的結構一樣", schema(con) == new)
        con.close()


MUTANTS = [
    ("db.py", "ALTER TABLE source ADD COLUMN share INTEGER NOT NULL DEFAULT 0;", "ALTER TABLE source ADD COLUMN share INTEGER NOT NULL DEFAULT 1;", "第 18 版：外部 API 預設只給自己"),
    ("db.py", "ALTER TABLE batch ADD COLUMN person INTEGER NOT NULL DEFAULT 0;", "ALTER TABLE batch ADD COLUMN person INTEGER NOT NULL DEFAULT 1;", "第 17 版：以前的紀錄都算大家的"),
    ("db.py", "", "", ""),  # 對照：什麼都沒改壞，要全部通過
    ("db.py", "FROM book_state WHERE key<>'lang';", "FROM book_state WHERE key NOT IN ('lang','bookmarks');", "第 17 版：讀到哪裡、書籤這些抄過去了"),
    ("db.py", "INSERT INTO person_book SELECT 1, id, on_shelf, added_at, read_at, removed_at FROM book;", "INSERT INTO person_book SELECT 1, id, on_shelf, added_at, read_at, removed_at FROM book WHERE on_shelf=1;", "第 9 版：書架抄過去了"),
    ("db.py", "ALTER TABLE usage ADD COLUMN person INTEGER NOT NULL DEFAULT 1;", "ALTER TABLE usage ADD COLUMN person INTEGER NOT NULL DEFAULT 0;", "第 6 版：原本的東西都是第 1 個人的"),
    ("db.py", "    CREATE INDEX word_person ON word(person);\n", "    CREATE INDEX word_person ON word(person); DELETE FROM click WHERE book_id IS NULL;\n", "第 3 版：click 逐筆一樣"),
    ("db.py", "    CREATE INDEX word_person ON word(person);\n", "    CREATE INDEX word_person ON word(person); UPDATE rewrite SET at=round(at);\n", "第 2 版：rewrite 逐筆一樣"),
    ("db.py", "ALTER TABLE book ADD COLUMN removed_at REAL;", "ALTER TABLE book ADD COLUMN removed_at REAL ;", "發布過的第 7 段一字不變"),
    ("db.py", "            self._backup(now)\n", "            pass\n", "第 12 版：升級前的備份跟原本一模一樣"),
]


def mutants():
    def one(m):
        file, old, new, want = m
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            shutil.copytree(ROOT / "graded_reader", root / "graded_reader", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "packs", root / "packs")
            if old:
                p = root / "graded_reader" / file
                s = p.read_text(encoding="utf-8")
                assert s.count(old) == 1, (file, old, s.count(old))
                p.write_text(s.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, __file__], env={**os.environ, "GR_ROOT": t}, capture_output=True, text=True, encoding="utf-8", timeout=300)
            fails = [x[5:].split("  ")[0] for x in r.stdout.splitlines() if x.startswith("FAIL ")]
            return (want in fails) if old else r.returncode == 0, want or "對照", fails, r.stderr[-300:]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as ex:
        out = list(ex.map(caught.marking(one), caught.left([m for m in MUTANTS if not ONLY or not m[1] or any(x in m[3] for x in ONLY.split("|"))])))
    for ok, want, fails, err in out:
        if not ok:
            print("沒抓到", want, fails[:4], err)
    print(f"反證 {sum(o[0] for o in out)}/{len(out)} 抓到")
    return all(o[0] for o in out)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as t:
        try:
            run(pathlib.Path(t).resolve())
        except BaseException:
            print(f"測試中斷；已找到 {BAD}")
            raise
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    if BAD:
        sys.exit(1)
    if "--mutants" in sys.argv:
        sys.exit(not mutants())
