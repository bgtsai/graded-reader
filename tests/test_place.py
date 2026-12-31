"""資料放哪裡：搬進程式資料夾、換位置、改用另一份，中途失敗時原本的都還在。
python3 tests/test_place.py [--mutants]"""
import http.client
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(os.environ.get("GR_ROOT") or pathlib.Path(__file__).resolve().parents[1])
sys.path[:0] = [str(ROOT), str(pathlib.Path(__file__).parent)]
import caught
from test_desktop import BAD, ONLY, check, until  # noqa: E402

import fixtures as fx  # noqa: E402
from graded_reader import __main__ as entry, db as dbm, desktop, paths, place  # noqa: E402
from graded_reader.server import App  # noqa: E402

DB = "graded-reader.db"


def refuse(name, fn, word):
    try:
        got = fn()
        check(name, False, got)
    except Exception as e:  # noqa: BLE001
        check(name, isinstance(e, (place.PlaceError, desktop.Another)) and word in str(e), str(e))


def old_layout(folder, books=3):
    """這一版以前的樣子：設定跟書架在同一個資料庫。"""
    app = App(folder)
    for i in range(books):
        p = folder.parent / f"src{i}.epub"
        fx.epub(p, title=f"Book {i}", chapters=[f"Words of book number {i}. " * 40])
        with open(p, "rb") as f:
            app.books.add_file(f, p.stat().st_size)
    app.books.icon_sign(1)
    app.db.run("INSERT INTO rewrite VALUES('k','B1','m','p','[\"hi\"]',1)")
    app.db.run("INSERT INTO setting VALUES('level','\"C1\"')")
    app.db.run("INSERT INTO setting VALUES('pages_first','4')")
    app.close()
    for tail in ("", "-wal", "-shm"):
        (folder / f"settings.db{tail}").unlink(missing_ok=True)
    return folder


def state(folder):
    """一個資料夾裡全部檔案的內容，拿來確認沒被動過。"""
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file() and not p.name.startswith("running")}


def tables(path):
    con = sqlite3.connect(path)
    try:
        return dbm._count(con)
    finally:
        con.close()


def titles(app):
    return sorted(b["title"] for b in app.books.shelf())


def wait_move(app):
    until(lambda: not app.place.busy, 20)
    return app.place.state


def first(tmp):
    """更新到這一版後第一次開。"""
    old, home = old_layout(tmp / "local/graded-reader"), tmp / "D/graded-reader/data"
    (old / "logs/run-20260101-000000-001.log").write_text("x", encoding="utf-8")
    (old / "books/9.epub.part").write_bytes(b"half")
    before, count = state(old), tables(old / DB)
    lock = place.hold(old)
    wait, place.WAIT_S = place.WAIT_S, 0.3
    refuse("舊的還開著：先擋下", lambda: place.settle(home, old), "先結束")
    lock.release()
    place.WAIT_S = wait

    real = place.copy_db
    def cut(*a):
        raise OSError(28, "No space left on device")
    place.copy_db = cut
    use, held, told = place.settle(home, old)
    place.copy_db = real
    check("搬到一半失敗：這次用原本的、講原因", use == old and held and "磁碟滿了" in told and not (home / DB).exists() and not (home / place.NOTE).exists(), (use, told))
    held.release()
    spare, place.SPARE = place.SPARE, 1 << 60
    use, held, told = place.settle(home, old)
    place.SPARE = spare
    check("空間不夠：用原本的", use == old and "空間不夠" in told, told)
    held.release()

    use, held, told = place.settle(home, old)
    check("再開一次就搬好", use == home and held is None and "已經複製" in told, (use, told))
    check("每張表的筆數一樣", tables(home / DB) == count, tables(home / DB))
    check("書檔都抄過去、抄到一半的不抄", state(home / "books") == {k[6:]: v for k, v in before.items() if k.startswith("books") and not k.endswith(".part")}, list(state(home / "books")))
    check("主畫面圖示的鑰匙也抄過去", (home / "covers/icon.key").read_bytes() == (old / "covers/icon.key").read_bytes())
    check("當機紀錄也抄過去", (home / "logs/run-20260101-000000-001.log").exists())
    check("原本的一個檔都沒動", state(old) == before)
    app = App(home, program=home.parent)
    v = app.settings.all()
    check("設定搬到自己的檔", v["levels"] == {"en": "C1"} and v["pages_first"] == 4 and (home / "settings.db").exists(), v["levels"])
    check("新的模型放程式資料夾的 models", app.download.where("") == home.parent / "models", app.download.where(""))
    i = app.place.info()
    check("看得到原本的在哪裡", i["before"] == str(old) and i["default"] and i["beside"], i)
    app.settings.reset(["levels", "pages_first"])
    app.close()
    app = App(home, program=home.parent)
    check("恢復預設後不會又從舊的抄回來", app.settings.get("levels").get("en", "B1") == "B1")
    app.settings.update({"levels": {"en": "A2"}, "model_path": str(home.parent / "models/m.gguf")})
    app.close()
    place.remember(old, home)
    check("搬過就不再搬", place.settle(home, old) == (home, None, ""))

    # 解壓縮到另一個新資料夾
    (home.parent / "models").mkdir()
    (home.parent / "models/m.gguf").write_bytes(b"GGUF")
    app = App(home, program=home.parent)
    app.books.remove(1)
    app.close()
    new = tmp / "D/新的 graded-reader/data"
    use, _, told = place.settle(new, old)
    app = App(new, program=new.parent)
    check("換新的程式資料夾：從最近用的那一份接", use == new and titles(app) == ["Book 1", "Book 2"] and app.settings.get("levels").get("en", "B1") == "A2", (told, titles(app)))
    check("提醒模型還在舊的程式資料夾", "先不要刪" in told and app.settings.get("model_path") == str(home.parent / "models/m.gguf"), told)
    app.close()

    # 整個程式資料夾被手動搬走
    away = tmp / "E/graded-reader"
    away.parent.mkdir()
    os.replace(home.parent, away)
    app = App(away / "data", program=away)
    check("手動搬走程式資料夾：書、設定、模型都還對得上", len(titles(app)) == 2 and app.settings.get("model_path") == str(away / "models/m.gguf"), app.settings.get("model_path"))
    app.close()
    place.remember(old, new)
    shutil.rmtree(new)
    check("自己清空的不會又搬回來", place.settle(new, old) == (new, None, ""))
    fresh = tmp / "F/data"
    check("第一次用的人：什麼都不做", place.settle(fresh, tmp / "nothing") == (fresh, None, "") and not fresh.exists())
    return away


def switch(tmp, away):
    """開著的時候換位置。"""
    home = away / "data"
    app = App(home, program=away)
    ref = lambda p="": app.place.look(str(p) if p else "")
    was = state(home)
    before = titles(app)
    refuse("要完整路徑", lambda: ref("書"), "完整的路徑")
    refuse("不能放網路磁碟", lambda: ref("//nas/books"), "NAS")
    refuse("不能放進自己用的資料夾", lambda: ref(home / "books/x"), "程式自己")
    (tmp / "a file").write_text("x")
    refuse("選到檔案", lambda: ref(tmp / "a file"), "請選資料夾")
    check("選程式資料夾＝現在這裡", ref(away)["kind"] == "same" and ref()["kind"] == "same", ref(away))
    mine = tmp / "我的 東西"
    mine.mkdir()
    (mine / "photo.jpg").write_bytes(b"x")
    d = ref(mine)
    check("有別的東西的資料夾：自己開一層", d["path"] == str(mine / place.SUB) and d["kind"] == "free" and d["fits"] and d["need"] > 0, d)
    to = tmp / "G/書架"

    # 搬的途中失敗、停下來
    real = dbm.copy_db
    dbm.copy_db = lambda *a: (_ for _ in ()).throw(sqlite3.DatabaseError("抄過去的資料庫跟原本的不一樣"))
    app.place.start(str(to))
    check("核對不過：還是用原本的", wait_move(app) == "error" and "還是用原本的位置" in app.place.message and app.place.data == home and titles(app) == before, app.place.message)
    dbm.copy_db = real
    save, place.save = place.save, lambda *a: (_ for _ in ()).throw(OSError(5, "I/O error"))
    app.place.start(str(to))
    wait_move(app)
    place.save = save
    app.db.run("INSERT INTO rewrite VALUES('still','B1','m','p','[]',1)")
    check("位置記不下來：還是寫在原本的", app.place.state == "error" and app.db.path == home / DB and place.read(home) == home and tables(home / DB)[1]["rewrite"] == 2, app.place.message)
    (to / DB).unlink()
    gate, copy = threading.Event(), place.copy_file
    place.copy_file = lambda a, b: (gate.wait(5), copy(a, b))
    app.place.start(str(to))
    refuse("正在搬：不能同時改用別的", lambda: app.place.adopt(str(to)), "正在搬")
    threading.Timer(0.3, gate.set).start()
    app.place.stop()
    place.copy_file = copy
    check("停止：還是用原本的", app.place.state == "idle" and app.place.data == home, app.place.message)
    check("抄到一半的資料夾可以接著用", ref(to)["kind"] == "free" and ref(to)["path"] == str(to), ref(to))

    # 搬的同時照常寫
    done, wrote = threading.Event(), [0]

    def write():
        while not done.is_set():
            app.db.run("INSERT INTO rewrite VALUES(?,'B1','m','p','[]',1)", (f"w{wrote[0]}",))
            wrote[0] += 1
    t = threading.Thread(target=write)
    t.start()
    until(lambda: wrote[0] > 20)
    slow = []

    def late(a, b):  # 抄的途中多一本書
        if not slow:
            slow.append(1)
            p = tmp / "late.epub"
            fx.epub(p, title="Late", chapters=["Added while moving. " * 40])
            with open(p, "rb") as f:
                app.books.add_file(f, p.stat().st_size)
        copy(a, b)
    place.copy_file = late
    app.place.start(str(to))
    got = wait_move(app)
    place.copy_file = copy
    n = wrote[0]
    until(lambda: wrote[0] > n + 20)
    done.set()
    t.join()
    check("搬好了，改用新的位置", got == "done" and app.place.data == to and app.db.path == to / DB and place.read(home) == to, app.place.message)
    check("搬的時候寫進去的一筆都沒少", app.db.one("SELECT count(*) n FROM rewrite WHERE key LIKE 'w%'")["n"] == wrote[0], wrote)
    check("搬的時候加的書也在", titles(app) == sorted([*before, "Late"]) and all((to / f"books/{b['id']}.epub").is_file() and app.books.file(b["id"]).parent == to / "books" for b in app.books.shelf()), titles(app))
    now = state(home)
    check("原本的書檔還在", all(now.get(k) == v for k, v in was.items() if k.startswith(("books", "covers"))) and tables(home / DB)[1]["book"] >= 3)
    i = app.place.info()
    check("寫出原本的在哪裡、用了多少", i["before"] == str(home) and i["used"] > 0 and i["free"] > 0 and not i["default"], i)
    app.settings.update({"levels": {"en": "B2"}})
    check("設定留在程式資料夾", not (to / "settings.db").exists() and app.settings.get("levels").get("en", "B1") == "B2")
    refuse("別的程式不能同時用這一份", lambda: Other(tmp / "other", to), "正在被另一個")
    app.close()
    app = App(home, program=away)
    check("重開後還是新的位置", app.place.data == to and titles(app) == sorted([*before, "Late"]) and app.settings.get("levels").get("en", "B1") == "B2")

    # 搬回來：那裡還有原本的一份
    d = ref()
    check("那裡已經有一份：說有幾本", d["kind"] == "has" and d["books"] >= 2 and d["at"], d)
    refuse("不會直接蓋掉", lambda: app.place.start(""), "已經有一份")
    app.place.start("", True)
    check("搬回程式資料夾", wait_move(app) == "done" and app.place.data == home and place.load(home / place.NOTE)["data"] == "" and "Late" in titles(app), app.place.message)
    box = next(home.glob("換掉的 *"), None)
    check("那裡原本的改名留著", box and tables(box / DB)[1]["book"] >= 3 and any((box / "books").iterdir()), list(home.iterdir()))
    check("離開後那個資料夾放開了", (lambda k: k and (k.release() or True))(place.hold(to)))

    # 改用另一份
    app.settings.update({"source": 3})
    lock = place.hold(to)
    refuse("正在被別的程式用的不能改用", lambda: app.place.adopt(str(to)), "正在被另一個")
    lock.release()
    con = sqlite3.connect(to / DB)
    con.execute(f"PRAGMA user_version={len(dbm.MIGRATIONS) + 1}")
    con.close()
    refuse("較新版的那一份不能改用", lambda: app.place.adopt(str(to)), "較新版")
    con = sqlite3.connect(to / DB)
    con.execute(f"PRAGMA user_version={len(dbm.MIGRATIONS)}")
    con.close()
    app.db.run("UPDATE person_book SET on_shelf=0")
    app.place.adopt(str(to))
    check("改用另一份：不沿用外部 API 的編號", app.settings.get("source") == 0)
    app.close()
    app = App(home, program=away)
    check("重開就是那一份", len(titles(app)) == 3, titles(app))
    app.close()

    # 外接的磁碟沒有接
    os.replace(to, tmp / "G/拔掉了")
    refuse("找不到書架：講清楚，不開一份空的", lambda: App(home, program=away), "外接的磁碟")
    check("也不會自己建一個空的", not to.exists())
    os.replace(tmp / "G/拔掉了", to)


def Other(home, data):
    home.mkdir()
    place.note(home, data, home)
    wait, place.WAIT_S = place.WAIT_S, 0.3
    try:
        return App(home)
    finally:
        place.WAIT_S = wait


def where(tmp):
    """預設放哪裡。"""
    program = tmp / "P"
    program.mkdir()
    keep = {k: os.environ.pop(k, None) for k in ("GRADED_READER_DATA", "LOCALAPPDATA")}
    os.environ["LOCALAPPDATA"] = str(tmp / "local2")
    sys.frozen, exe, sys.executable = True, sys.executable, str(program / "graded-reader.exe")
    try:
        check("打包後放在程式旁邊", paths.data_dir() == program.resolve() / "data", paths.data_dir())
        paths.usable.cache_clear()
        net, paths.on_network = paths.on_network, lambda p: True
        shutil.rmtree(program / "data")
        check("程式放在網路磁碟：退回使用者資料夾", paths.data_dir() == tmp / "local2/graded-reader", paths.data_dir())
        paths.on_network = net
        paths.usable.cache_clear()
        (program / "data").write_text("x")
        check("程式資料夾不能寫：退回使用者資料夾", paths.data_dir() == tmp / "local2/graded-reader", paths.data_dir())
        os.environ["GRADED_READER_DATA"] = str(tmp / "env")
        check("有指定就照指定的", paths.data_dir() == tmp / "env" and paths.program_dir() is None)
    finally:
        del sys.frozen
        sys.executable = exe
        paths.usable.cache_clear()
        for k, v in keep.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
    check("開發時不會在 repo 裡長出 data", paths.program_dir() is None)


def again(tmp):
    """改用另一份時整個重開：同一個埠、頁面接得上。"""
    home, other = tmp / "one/data", old_layout(tmp / "two/data", 2)
    opened, ports = [], []
    show, desktop.show_page = desktop.show_page, opened.append
    real = entry.Program.__init__

    def init(self, *a, **k):
        real(self, *a, **k)
        ports.append(self)
    entry.Program.__init__ = init
    t = threading.Thread(target=entry.main, args=(["--data", str(home), "--port", "0"],), daemon=True)
    t.start()

    def ask(method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", ports[0].port, timeout=10)
        try:
            c.request(method, path, None if body is None else json.dumps(body))
            r = c.getresponse()
            return r.status, json.loads(r.read())
        except OSError:
            return 0, {}
        finally:
            c.close()
    until(lambda: opened, 15)
    run = ask("GET", "/api/status")[1]["run"]
    check("還沒有書", ask("GET", "/api/shelf")[1]["books"] == [])
    s, d = ask("POST", "/api/place/look", {"path": f' "{other}" '})
    check("網址：看得到那一份", s == 200 and d["kind"] == "has" and d["books"] == 2, d)
    s, d = ask("POST", "/api/place/look", {"path": "x"})
    check("網址：錯誤是中文", s == 409 and "完整的路徑" in d["message"], d)
    s, d = ask("POST", "/api/place/use", {"path": str(other)})
    check("按了就重開", s == 200 and d["restarting"], d)
    check("同一個網址接得上，換成那一份", until(lambda: ask("GET", "/api/status")[1].get("run", run) != run, 20) and len(ask("GET", "/api/shelf")[1]["books"]) == 2 and ports[-1].port == ports[0].port)
    check("不會再開一個頁面", len(opened) == 1, opened)
    ports[-1].quit()
    t.join(15)
    check("之後照常結束、鎖都放開", not t.is_alive() and all((lambda k: k and (k.release() or True))(place.hold(x)) for x in (home, other)))
    entry.Program.__init__, desktop.show_page = real, show


def carry(tmp):
    """換「新下載的模型」的位置時，正在用的模型一起搬。"""
    from graded_reader import carry as cy
    old, here, away = tmp / "D/graded-reader-models", tmp / "D/新的 模型", tmp / "E/models"
    app = App(tmp / "P/data")
    begun = []
    app.start_engine = lambda: begun.append(app.settings.get("model_path"))
    exe = "llama-server.exe" if os.name == "nt" else "llama-server"

    def fill(folder, lib="llama-b13418"):
        (folder / lib).mkdir(parents=True, exist_ok=True)
        (folder / "a-00001-of-00002.gguf").write_bytes(b"GGUF" + b"1" * (3 << 20))
        (folder / "a-00002-of-00002.gguf").write_bytes(b"GGUF" + b"2" * 999)
        (folder / "other.gguf").write_bytes(b"not mine")
        for n in (exe, "ggml-base.dll", "LICENSE"):
            (folder / lib / n).write_bytes(n.encode())
        app.settings.update({"model_path": str(folder / "a-00001-of-00002.gguf"), "llama_path": str(folder / lib), "download_path": str(folder)})

    def go(to, wait=True):
        app.carry.start(str(to))
        if wait:
            until(lambda: not app.carry.busy, 20)
        return app.carry.state
    names = lambda f: sorted(str(p.relative_to(f)).replace("\\", "/") for p in f.rglob("*") if p.is_file()) if f.exists() else []
    mine = sorted(["a-00001-of-00002.gguf", "a-00002-of-00002.gguf", f"llama-b13418/{exe}", "llama-b13418/ggml-base.dll", "llama-b13418/LICENSE"])
    at = lambda f: (app.settings.get("model_path"), app.settings.get("llama_path"), app.settings.get("download_path")) == (str(f / "a-00001-of-00002.gguf"), str(f / "llama-b13418"), str(f))

    check("沒有模型：不用問", app.carry.look(str(here))["items"] == [])
    fill(old)
    d = app.carry.look(str(here))
    check("看得出要搬哪些、多大，同一個磁碟不用另外的空間", d["items"] == ["model_path", "llama_path"] and d["size"] > 3 << 20 and d["need"] == 0 and d["fits"] and d["from"] == str(old) and not d["theirs"] and not d["left"], d)
    check("位置沒變：不用問", app.carry.look(str(old))["items"] == [])
    refuse("不能放進書檔的資料夾", lambda: app.carry.look(str(app.place.data / "books")), "程式自己在用")
    app.local.state = "ready"
    ino = (old / "a-00001-of-00002.gguf").stat().st_ino
    check("同一個磁碟：直接改位置，沒有複製", go(here) == "done" and (here / "a-00001-of-00002.gguf").stat().st_ino == ino and names(here) == mine, (app.carry.message, names(here)))
    check("別的東西不碰、空資料夾收掉", names(old) == ["other.gguf"] and not (old / "llama-b13418").exists(), names(old))
    check("設定跟著改、模型自己再載入", at(here) and begun == [str(here / "a-00001-of-00002.gguf")] and "重新載入" in app.carry.message, (app.settings.get("llama_path"), begun))

    # 別的磁碟：用假的「不同磁碟」
    disk, cy._same_disk = cy._same_disk, lambda a, to: False
    begun.clear()
    app.local.state = "ready"
    d = app.carry.look(str(away))
    check("不同磁碟：算出要多少空間", d["need"] == d["size"] > 3 << 20, d)
    room, cy.room = cy.room, lambda p: 1 << 20
    refuse("空間不夠：不開始", lambda: app.carry.start(str(away)), "空間不夠")
    cy.room = room
    seen, real = [], place.copy_file
    gate = threading.Event()

    def slow(a, b, tick=None):
        seen.append((app.local.state, a.exists(), app.settings.get("model_path")))
        gate.wait(8)
        return real(a, b, tick)
    cy.copy_file = slow
    go(away, False)
    until(lambda: seen, 5)
    check("複製的時候模型照常開著、設定還沒動", seen[0] == ("ready", True, str(here / "a-00001-of-00002.gguf")), seen)
    c = app.carry
    threading.Timer(0.2, gate.set).start()
    c.stop()
    check("停止：原本的都在、半個檔不留", c.state == "idle" and names(here) == mine and names(away) == [] and at(here) and not begun, (c.state, c.message, names(away)))
    cy.copy_file = real

    def broken(a, b, tick=None):
        if a.name == "ggml-base.dll":
            raise OSError(28, "No space left on device")
        return real(a, b, tick)
    cy.copy_file = broken
    check("複製到一半失敗：原本的都在、抄過去的清掉", go(away) == "error" and "磁碟滿了" in c.message and names(here) == mine and names(away) == [] and at(here), (c.message, names(away)))
    cy.copy_file = real
    app.settings.update({"llama_path": ""})
    cy.copy_file = lambda a, b, tick=None: (real(a, b, tick), app.settings.update({"model_path": str(old / "other.gguf")}))
    check("中途換了模型：不搬", go(away) == "error" and "換了模型" in c.message and app.settings.get("model_path") == str(old / "other.gguf") and names(away) == [], c.message)
    cy.copy_file = real
    app.settings.update({"model_path": str(here / "a-00001-of-00002.gguf"), "llama_path": str(here / "llama-b13418")})
    app.local.state = "ready"
    big = []
    push, app.hub.send = app.hub.send, lambda t, **d: (big.append(d) if t == "carrying" else None, push(t, **d))
    check("不同磁碟：搬好、原本的刪掉", go(away) == "done" and names(away) == mine and names(here) == [] and at(away) and begun, (c.message, names(here)))
    app.hub.send = push
    check("進度走到底", big[-1]["done"] == big[-1]["total"] and [x["n"] for x in big] == sorted({x["n"] for x in big}), big)

    # 那裡本來就有
    fill(here)
    check("那裡有一樣的：直接用那一份，這裡的刪掉", go(away) == "done" and names(away) == mine and names(here) == ["other.gguf"] and at(away), (c.message, names(here)))
    fill(here)
    (away / "a-00002-of-00002.gguf").write_bytes(b"GGUF" + b"3" * 999)
    check("大小一樣、內容不同：不蓋掉", go(away) == "error" and "不一樣" in c.message and at(here) and len(names(here)) == 6, c.message)
    (away / "a-00002-of-00002.gguf").write_bytes(b"x")
    check("同名、大小不同：先說", app.carry.look(str(away))["clash"] == "a-00002-of-00002.gguf")
    refuse("同名、大小不同：不開始", lambda: app.carry.start(str(away)), "不一樣")
    cy._same_disk = disk

    # 混在別的東西裡的 llama.cpp 不動
    (here / "llama-b13418/我的筆記.docx").write_bytes(b"x")
    third = tmp / "D/third"
    d = app.carry.look(str(third))
    check("llama.cpp 的資料夾裡有別的東西：只搬模型、講出來", d["items"] == ["model_path"] and d["left"] == str(here / "llama-b13418"), d)
    move, tries = os.rename, []

    def locked(a, b):
        if str(b).startswith(str(third)):
            tries.append(a)
            if len(tries) != 1:
                raise PermissionError(13, "used by another process")
        return move(a, b)
    busy, cy.BUSY_S, cy.os.rename = cy.BUSY_S, 0.3, locked
    begun.clear()
    app.local.state = "ready"
    check("搬到一半檔案被占用：放回去、模型照舊開", go(third) == "error" and names(third) == [] and "a-00001-of-00002.gguf" in names(here) and at(here) and begun, (c.message, names(here)))
    cy.BUSY_S, cy.os.rename = busy, move
    check("被占用時會等一下再試", len(tries) > 2, len(tries))
    app.settings.update({"download_path": str(away)})
    check("模型不在下載的資料夾裡：提醒別的程式可能也在用", app.carry.look(str(third))["theirs"])
    app.download.state = "running"
    refuse("正在下載：先不搬", lambda: app.carry.start(str(third)), "正在下載")
    app.download.state = "idle"
    app.close()


def run(tmp):
    os.environ["LOCALAPPDATA"] = str(tmp / "nobody")
    away = first(tmp / "a")
    switch(tmp / "a", away)
    where(tmp)
    again(tmp / "b")
    carry(tmp / "c")


MUTANTS = [
    ("place.py", "", "", ""),  # 對照：什麼都沒壞
    ("place.py", "    if not lock:\n        raise desktop.Another(", "    if False:\n        raise desktop.Another(", "舊的還開著：先擋下"),
    ("place.py", "            if room(home) < left + SPARE:", "            if False:", "空間不夠：用原本的"),
    ("place.py", "p.is_file() and p.suffix != \".part\"", "p.is_file()", "書檔都抄過去、抄到一半的不抄"),
    ("place.py", "if last and same(last, home):", "if False:", "自己清空的不會又搬回來"),
    ("place.py", "src = pathlib.Path(last) if last and pathlib.Path(last, SETTINGS).exists() else old", "src = old", "換新的程式資料夾：從最近用的那一份接"),
    ("place.py", "                    changes[k] = str(new)", "                    pass", "手動搬走程式資料夾：書、設定、模型都還對得上"),
    ("place.py", "                copy_files(was, to, done=seen)\n", "", "搬的時候加的書也在"),
    ("place.py", "                books.use(to)", "                pass", "搬的時候加的書也在"),
    ("place.py", "            if on_network(p):", "            if False:", "不能放網路磁碟"),
    ("place.py", "            if not (self.data / DB).exists():\n                raise PlaceError(tr(\"書架放在", "            if False:\n                raise PlaceError(tr(\"書架放在", "也不會自己建一個空的"),
    ("place.py", '            if d["kind"] == "has" and not over:', "            if False:", "不會直接蓋掉"),
    ("place.py", "            if taken:\n                aside(to)", "            if False:\n                aside(to)", "那裡原本的改名留著"),
    ("place.py", 'self.app.settings.update({"source": 0})', "pass", "改用另一份：不沿用外部 API 的編號"),
    ("place.py", "            if d[\"version\"] > len(MIGRATIONS):", "            if False:", "較新版的那一份不能改用"),
    ("db.py", "                commit()\n            except", "                pass\n            except", "位置記不下來：還是寫在原本的"),
    ("db.py", "        con.backup(dst)", "        con.backup(dst); dst.execute('DELETE FROM rewrite'); dst.commit()", "每張表的筆數一樣"),
    ("settings.py", "            self.db.run(\"INSERT INTO about VALUES('split','1')\")", "            pass", "恢復預設後不會又從舊的抄回來"),
    ("paths.py", "    if on_network(folder):\n        return False\n", "", "程式放在網路磁碟：退回使用者資料夾"),
    ("__main__.py", "same_port(self.app, port) if again else make_server(self.app, port)", "make_server(self.app, None if again else port)", "同一個網址接得上，換成那一份"),
    ("carry.py", " or [model]\n", " and [model]\n", "同一個磁碟：直接改位置，沒有複製"),
    ("carry.py", "if not b.exists() and not _same_disk(a, to)", "", "看得出要搬哪些、多大，同一個磁碟不用另外的空間"),
    ("carry.py", "if b.exists() or not _same_disk(a, to)]", "]", "同一個磁碟：直接改位置，沒有複製"),
    ("carry.py", "all(p.is_file() and LLAMA_FILES.fullmatch(p.name) for p in folder.iterdir())", "True", "llama.cpp 的資料夾裡有別的東西：只搬模型、講出來"),
    ("carry.py", "if any(s[i.key] != i.was for i in items):", "if False:", "中途換了模型：不搬"),
    ("carry.py", "        for b in made:\n            _gone(b)\n", "", "複製到一半失敗：原本的都在、抄過去的清掉"),
    ("carry.py", "_digest(a, alive) != _digest(b, alive)", "False", "大小一樣、內容不同：不蓋掉"),
    ("carry.py", "                _patient(lambda a=a, b=b: os.rename(b, a))\n", "                pass\n", "搬到一半檔案被占用：放回去、模型照舊開"),
    ("carry.py", "        rest = [a for a, b in copied if not _gone(a)]\n", "        rest = []\n", "不同磁碟：搬好、原本的刪掉"),
    ("place.py", "        if tick:  # 幾 GB 的半個檔不能留著占空間\n            part.unlink(missing_ok=True)\n", "", "停止：原本的都在、半個檔不留"),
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
        out = list(ex.map(caught.marking(one), caught.left([m for m in MUTANTS if not ONLY or any(x in m[3] for x in ONLY.split("|"))])))
    for ok, want, fails, err in out:
        if not ok:
            print("沒抓到", want, fails[:4], err)
    print(f"反證 {sum(o[0] for o in out)}/{len(out)} 抓到")
    return all(o[0] for o in out)


if __name__ == "__main__":
    os.environ["CALIBRE_CONFIG_DIRECTORY"] = os.devnull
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
