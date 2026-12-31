"""PC 連到主機、把資料搬到主機（join.py、bring.py）：python3 tests/test_join.py [引擎…] [--no-pages] [--shots 資料夾] [--mutants]（ONLY="程式片段"）。
兩個小程式真的用網路連；主機換上資料時真的整個重開。"""
import contextlib
import hashlib
import http.client
import io
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1]), str(pathlib.Path(__file__).parent)]
import caught
import fixtures as fx  # noqa: E402
from graded_reader import bring, desktop, hand, join, lan, place, server as srv, vault, who  # noqa: E402
from graded_reader.db import MIGRATIONS  # noqa: E402
from graded_reader.paths import DB  # noqa: E402
from test_lan import ask  # noqa: E402
from test_flow import BAD, ENGINES, QUIET, ROOT, SHOTS, check  # noqa: E402
from test_nas import code_in  # noqa: E402

hand.AGAIN_S = (0.2,)
join.BACK_S = 15


def until(fn, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.03)
    return False


class Host:
    """主機。重開時換一個新的 App、同一個埠，跟 __main__.py 一樣。"""
    def __init__(self, folder, nas=True):
        self.folder, self.nas, self.port, self.app, self.times = folder, nas, 0, None, 0
        self._open()

    def _open(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.app = srv.App(self.folder, nas=self.nas)
            self.app.restart = self._again
            self.app.lan.host(self.port)
        self.port = self.app.lan.server.server_port

    def _again(self):
        def go():
            time.sleep(0.3)
            self.app.close()
            self._open()
            self.times += 1
        threading.Thread(target=go, daemon=True).start()
        return True

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def go(self, token, method, path, body=None):
        if isinstance(body, bytes):
            con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            con.request(method, path, body, {"Cookie": f"{lan.COOKIE}={token}"})
            r = con.getresponse()
            return r.status, json.loads(r.read())
        s, d, h = ask("127.0.0.1", self.port, method, path, body, cookie=token, headers={"Host": f"127.0.0.1:{self.port}"})
        self.cookie = h.get("Set-Cookie", "").split(";")[0].partition("=")[2]
        try:
            return s, json.loads(d)
        except ValueError:
            return s, d

    def device(self, person=who.FIRST):
        return self.app.lan.pair("", self.app.lan.invite(person)["code"], "", False)[0]

    def close(self):
        self.app.close()


def pc(folder):
    vault.keep_in(folder.parent / "key")   # Linux 沒有 Windows 的加密，借主機那一套
    app = srv.App(folder)
    server = srv.make_server(app, 0)
    srv.serve_in_background(server)
    app.port_ = server.server_port
    app.hand.resume()
    return app, server


def get(app, path, method="GET", body=None):
    s, d, h = ask("127.0.0.1", app.port_, method, path, body, headers={"Host": f"127.0.0.1:{app.port_}"})
    try:
        return s, json.loads(d), h
    except ValueError:
        return s, d, h


def refused(fn, *a):
    try:
        fn(*a)
    except ValueError as e:
        return str(e)
    return ""


def add(app, path):
    with open(path, "rb") as f:
        return app.books.add_file(f, os.path.getsize(path), path.name)["id"]


def fill(app, tmp):
    """一台用過的 PC：兩個人、三本書、單字、排版、外部 API、配對過的裝置。"""
    a, b = add(app, fx.epub(tmp / "a.epub")), add(app, fx.epub(tmp / "b.epub", title="Emma"))
    app.books.set_state(a, {"position": {"cfi": "x"}})
    app.db.run("INSERT INTO word(key,word,ipa,zh,added_at) VALUES('fortune','fortune','','財富',1)")
    mei = app.people.add("小美")
    with who.acting(mei):
        c = add(app, fx.epub(tmp / "c.epub", title="Persuasion"))
    app.db.run("INSERT INTO source(name,url,model,sealed,added_at) VALUES('api','http://x','m',?,1)", (vault.seal("sk-1"),))
    app.db.run("INSERT INTO scan(path,stamp,info) VALUES('D:\\books\\a.epub','','')")
    app.db.run("INSERT INTO grade VALUES('uuid-1','',1,2.0)")
    app.db.run("INSERT INTO device(hash,name,added_at,seen_at,person) VALUES('old','iPad',1,1,1)")
    app.settings.update({"levels": {"en": "B2"}, "library_path": "D:\\Calibre", "reader": {"font": 31}, "compare_gap": 60, "setup_done": True, "source": 1})
    (app.folder / "packs" / "xx").mkdir(parents=True)
    (app.folder / "packs" / "xx" / "pack.json").write_text("{}", encoding="utf-8")
    return a, b, c, mei


def using(tmp):
    """連到主機之後：打開就去主機；這台自己的照樣看得到；重開還記得。"""
    host, (app, server) = Host(tmp / "nas"), pc(tmp / "pc")
    try:
        app.settings.update({"setup_done": True})
        s, d, _ = get(app, "/api/host")
        check("還沒連到主機：照舊是自己的", s == 200 and d["on"] is False and get(app, "/")[0] == 200 and desktop.front(app, 1).endswith(":1/"))
        check("沒配對不能連", get(app, "/api/host/join", "POST", {})[0] == 400 and not app.join.on)
        check("不能從設定直接改", get(app, "/api/settings", "PUT", {"follow_host": True})[0] == 400)
        s, d, _ = get(app, "/api/host/join", "POST", {"url": host.url, "code": host.app.lan.invite()["code"]})
        check("用配對碼連上", s == 200 and d["on"] and d["url"] == host.url, d)
        s, _, h = get(app, "/")
        check("打開就去主機", s == 302 and h["Location"] == "/host" and get(app, "/host")[0] == 200 and desktop.front(app, 1).endswith(":1/host"))
        check("自己的背景處理先停", app.prep.lent)
        app.hand.stop()
        check("不幫忙也一樣先停", app.prep.lent)
        check("這次先看這台的", get(app, "/here")[0] == 200 and get(app, "/")[0] == 200 and not app.prep.lent)
        check("選單多一項可以進這台的設定", "這台電腦的設定" in [i[0] for i in desktop.menu(app, 1, None, None) if i])
        get(app, "/host")
        check("再打開又是主機的", get(app, "/")[0] == 302)
        server.shutdown()
        app.close()
        app, server = pc(tmp / "pc")
        check("重開還記得，沒在幫忙也連得上", app.join.on and not app.hand.on and "/pair#~" in get(app, "/api/host/open", "POST")[1].get("url", ""))
        app.first_start()
        check("沒在幫忙就不載入模型，也不是壞掉", app.engine.state == "paused" and "主機" in app.engine.message, app.engine.message)
        s, d, _ = get(app, "/api/hand/start", "POST", {})
        check("重開之後按〔開始幫忙〕不用重新配對", s == 200 and app.hand.on, d)
        app.hand.stop()
        app.first_start()
        get(app, "/api/host/leave", "POST")
        check("改回只用這台：自己的打得開、模型照常", get(app, "/")[0] == 200 and app.join.url and app.engine.state != "paused" and not app.prep.lent, app.engine.state)
        app.join.join()
        check("配對過就不用再輸入", app.join.on)
        host.app.lan.remove(host.app.db.one("SELECT max(id) AS n FROM device")["n"])
        s, d, _ = get(app, "/api/host/open", "POST")
        check("主機把這台移除了：說要重新配對", s == 400 and "重新配對" in d["message"], d)
        host.app.lan.stop()
        check("主機關著：說沒有回應", "沒有回應" in refused(app.join.open))
        app.hand.stop(forget=True)
        check("忘掉主機：也不再去主機", not app.join.on and get(app, "/")[0] == 200)
    finally:
        server.shutdown()
        app.close()
        host.close()


def passes(tmp):
    """替瀏覽器要的鑰匙。"""
    host, (app, server) = Host(tmp / "nas"), pc(tmp / "pc")
    try:
        app.settings.update({"reader": {"font": 31}, "library_path": "/x"})
        app.join.join(host.url, host.app.lan.invite()["code"])
        key = app.join.open().partition("#~")[2]
        s, _ = host.go("", "POST", "/api/pair", {"key": key})
        mine = host.cookie
        v = host.go(mine, "GET", "/api/settings")[1]["values"]
        check("瀏覽器用鑰匙配對，排版跟著過去", s == 200 and v["reader"] == {"font": 31} and v["library_path"] == "", v["reader"])
        check("只能用一次", host.go("", "POST", "/api/pair", {"key": key})[0] == 403)
        key = app.join.open().partition("#~")[2]
        host.app.lan._passes = {k: (p, time.time() - 1, s) for k, (p, _, s) in host.app.lan._passes.items()}
        check("過期就不行", host.go("", "POST", "/api/pair", {"key": key})[0] == 403)
        key = host.app.lan.pass_for(host.app.lan.known(mine), {"reader": 5, "native": "en", "x": 1, "mode": "compare"})
        host.go("", "POST", "/api/pair", {"key": key})
        v = host.go(host.cookie, "GET", "/api/settings")[1]["values"]
        check("看不懂的、不是排版的都不收", v["reader"] == {} and v["mode"] == "compare" and host.app.settings.get("native") != "en" and not host.app.db.one("SELECT 1 FROM device_setting WHERE key IN ('native','x')"))
        mei = host.app.people.add("小美")
        kid = host.device(mei)
        key = host.go(kid, "POST", "/api/pass", {})[1]["key"]
        host.go("", "POST", "/api/pair", {"key": key})
        check("換到的是同一個人，不會變成管理者", host.app.lan.person_of(host.app.lan.known(host.cookie)) == mei)
        check("沒配對的要不到", host.go("", "POST", "/api/pass", {})[0] == 401 and get(app, "/api/pass", "POST", {})[0] == 404)
        for _ in range(60):
            host.app.lan.pass_for(1, {})
        check("一直要也不會越積越多", len(host.app.lan._passes) <= lan.PASSES)
    finally:
        server.shutdown()
        app.close()
        host.close()


def moving(tmp, nas=True):
    host, (app, server) = Host(tmp / "nas", nas), pc(tmp / "pc")
    try:
        a, b, c, mei = fill(app, tmp)
        app.books.seed_everyone()   # 背景也會抄通用設定給書，先抄好再比
        before = {t: app.db.all(f"SELECT * FROM {t} ORDER BY 1") for t in ("book", "word", "person_book", "person_state", "source", "device")}
        ipad = host.device()
        host.app.settings.update({"folder_path": "/books"})
        old = add(host.app, fx.epub(tmp / "old.epub", title="Old"))
        app.join.join(host.url, host.app.lan.invite()["code"])
        app.hand.stop()
        d = app.join.look()
        check("主機有東西：看得出是什麼", d["empty"] is False and d["has"]["books"] == 1 and d["own"]["books"] == 3 and d["own"]["words"] == 1 and d["own"]["size"] > 0, d)
        app.join.move()
        check("主機有東西就不搬", until(lambda: app.join.state == "error") and "已經有東西" in app.join.message and "主機沒有變" in app.join.message and host.times == 0, app.join.message)
        host.app.books.remove(old)
        check("從書架移除之後就算空的", app.join.look()["empty"])
        app.join.move()
        check("搬好了", until(lambda: app.join.state in ("done", "error"), 30) and app.join.state == "done" and "3 本書、1 個單字" in app.join.message, app.join.message)
        check("有外部 API 的講要重新填金鑰", "金鑰要在主機上重新填" in app.join.message)
        h = host.app
        check("書、書檔、讀到哪裡都在", {r["title"] for r in h.db.all("SELECT title FROM our_book WHERE on_shelf=1")} == {"Pride and Prejudice", "Emma", "Persuasion"} and h.books.state(a)["position"] == {"cfi": "x"}
              and all((h.place.data / "books" / f"{i}.epub").read_bytes() == (app.place.data / "books" / f"{i}.epub").read_bytes() for i in (a, b, c)))
        with who.acting(mei):
            check("家裡其他人的書架也在", [x["title"] for x in h.books.shelf()] == ["Persuasion"])
        check("單字、語言包都在", h.db.one("SELECT zh FROM word")["zh"] == "財富" and (h.folder / "packs/xx/pack.json").exists())
        check("設定過去了，跟那台綁在一起的沒有", h.settings.get("levels") == {"en": "B2"} and h.settings.get("compare_gap") == 60 and h.settings.get("setup_done") and h.settings.get("library_path") == "" and h.settings.get("folder_path") == "/books" and h.settings.get("source") == 0)
        check("解不開的金鑰、那台的路徑拿掉", h.db.one("SELECT sealed FROM source")["sealed"] == "" and not h.db.all("SELECT * FROM scan WHERE path LIKE 'D:%'") and not h.db.all("SELECT * FROM grade WHERE key='uuid-1'"))
        check("主機配對過的還能用，那台配對過的不算", host.go(ipad, "GET", "/api/status")[0] == 200 and not h.db.one("SELECT 1 FROM device WHERE hash='old'"))
        check("搬的這台不用重新配對", app.join.look()["has"]["books"] == 3)
        kept = [p for p in h.place.data.iterdir() if p.name.startswith(place.ASIDE)]
        check("主機原本的那一份留著", len(kept) == 1 and (kept[0] / DB).exists() and (kept[0] / "books" / f"{old}.epub").exists(), kept)
        check("暫存的都清掉", not (h.place.data / bring.BOX).exists() and not (app.place.data / join.OUT).exists())
        check("這台的一樣都沒少", before == {t: app.db.all(f"SELECT * FROM {t} ORDER BY 1") for t in before} and app.settings.get("library_path") == "D:\\Calibre", [(t, [x for x in app.db.all(f"SELECT * FROM {t} ORDER BY 1") if x not in before[t]], [x for x in before[t] if x not in app.db.all(f"SELECT * FROM {t}")]) for t in before])
        app.join.move()
        check("搬過了再按：不會蓋掉", until(lambda: app.join.state == "error") and host.times == 1, app.join.message)
    finally:
        server.shutdown()
        app.close()
        host.close()


def on_pc(tmp):
    """主機是另一台 PC 也可以。"""
    moving(tmp, nas=False)


def door(tmp):
    """主機這一邊只收對的東西。"""
    host = Host(tmp / "nas")
    try:
        me, book = host.device(), fx.epub(tmp / "a.epub").read_bytes()
        kid = host.device(host.app.people.add("小美"))
        check("家裡其他人不能搬", host.go(kid, "GET", "/api/bring")[0] == 403 and host.go(kid, "POST", "/api/bring/start", {})[0] == 403)
        check("加了別人就不算空的", host.go(me, "GET", "/api/bring")[1]["has"]["people"] == 1)
        host.app.people.remove(2)
        sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
        src = srv.App(tmp / "src")
        src.db.copy(tmp / "x.db")
        src.close()
        db = (tmp / "x.db").read_bytes()
        files = [{"name": DB, "size": len(db), "sha256": sha(db)}, {"name": "books/1.epub", "size": len(book), "sha256": sha(book)}]
        start = lambda files=files, **more: host.go(me, "POST", "/api/bring/start", {"protocol": bring.PROTOCOL, "version": len(MIGRATIONS), "files": files, **more})  # noqa: E731
        bad = ["../x", "books/../../x", "books/1.epub/x", "/etc/passwd", "books/a.epub", "packs/../pack.json", "packs/en/x.py", "settings.db", "ready.json", "key", "C:\\x", "covers/..", "backups/x.db"]
        check("奇怪的檔名不收", all(start([*files, {"name": n, "size": 1, "sha256": sha(b"")}])[0] == 409 for n in bad), [n for n in bad if start([*files, {"name": n, "size": 1, "sha256": sha(b"")}])[0] != 409])
        check("比主機新的不收、說要更新主機", start(version=len(MIGRATIONS) + 1)[0] == 409 and "更新主機" in start(version=len(MIGRATIONS) + 1)[1]["message"])
        check("沒有資料庫的不收", start(files[1:])[0] == 409 and start(protocol=99)[0] == 409)
        s, d = start()
        put = lambda number, name, data: host.go(me, "PUT", f"/api/bring/file?id={number}&name={name}", data)  # noqa: E731
        check("說要哪幾個", s == 200 and sorted(d["need"]) == ["books/1.epub", DB], d)
        check("內容不對的不收", put(d["id"], "books/1.epub", b"x" * len(book))[0] == 409 and put(d["id"], "books/1.epub", book[:-1])[0] == 409 and put(d["id"], "books/2.epub", book)[0] == 409 and put("", "books/1.epub", book)[0] == 409)
        check("對的才收", put(d["id"], "books/1.epub", book)[0] == 200)
        check("沒到齊不換", host.go(me, "POST", "/api/bring/finish", {"id": d["id"], "settings": {}})[0] == 409 and host.times == 0)
        s, again = start()
        check("停掉再來：傳過的不用重傳", again["need"] == [DB], again)
        check("舊的那一次不能再傳", put(d["id"], DB, db)[0] == 409)
        put(again["id"], DB, db)
        host.app.db.run("INSERT INTO word(key,word,ipa,zh,added_at) VALUES('a','a','','',1)")
        check("傳的時候主機加了東西：不蓋掉", host.go(me, "POST", "/api/bring/finish", {"id": again["id"], "settings": {}})[0] == 409 and host.times == 0)
        host.app.db.run("DELETE FROM word")
        broken = b"x" * 5000
        s, d = start([{"name": DB, "size": len(broken), "sha256": sha(broken)}])
        put(d["id"], DB, broken)
        s, d2 = host.go(me, "POST", "/api/bring/finish", {"id": d["id"], "settings": {}})
        check("壞掉的資料庫不換", s == 409 and "打不開" in d2["message"] and host.times == 0, d2)
        host.go(me, "POST", "/api/bring/stop", {"id": d["id"]})
        check("停止就清掉", not (host.app.place.data / bring.BOX).exists())
        real, bring.room = bring.room, lambda p: 1000
        check("主機放不下先講", "空間不夠" in start()[1]["message"])
        bring.room = real
        check("看不懂的設定跳過", bring.carried({"levels": 5, "native": "en", "port": 1, "x": 1, "follow_host": True}) == {"setup_done": True, "native": "en"})
    finally:
        host.close()


def halfway(tmp):
    """停在一半：PC 停下來、斷線、換上的時候斷電。"""
    host, (app, server) = Host(tmp / "nas"), pc(tmp / "pc")
    try:
        fill(app, tmp)
        app.join.join(host.url, host.app.lan.invite()["code"])
        app.hand.stop()
        real = app.join._send

        def slow(number, name, path, size):
            if name.startswith("books/2"):
                app.join._stop.set()
            real(number, name, path, size)
        app.join._send = slow
        app.join.move()
        check("按停止：兩邊都沒有變", until(lambda: app.join.state != "running") and app.join.state == "idle" and host.times == 0 and until(lambda: not (host.app.place.data / bring.BOX).exists()), app.join.message)

        def cut(number, name, path, size):
            raise hand.BadHost("傳到一半斷線了")
        app.join._send = cut
        app.join.move()
        check("斷線：說沒有搬成", until(lambda: app.join.state == "error") and "斷線" in app.join.message, app.join.message)
        app.join._send = real
        # 換上的每一步都斷一次電：下次開都接得上，結果一樣
        host.app.restart = None
        saved = join.BACK_S
        join.BACK_S = 0
        app.join.move()
        check("主機沒有重開：不說搬好了、也不說主機沒變", until(lambda: app.join.state == "error") and "還沒有換上" in app.join.message and "主機沒有變" not in app.join.message, app.join.message)
        join.BACK_S = saved
        host.app.close()
        move, steps = bring.shutil.move, 0
        while True:
            shutil.rmtree(tmp / "try", ignore_errors=True)
            shutil.copytree(tmp / "nas", tmp / "try")
            left = [steps]

            def dies(a, b):
                if not left[0]:
                    raise OSError("斷電")
                left[0] -= 1
                return move(a, b)
            bring.shutil.move = dies
            try:
                bring.swap_in(tmp / "try", tmp / "try")
                ended = True
            except OSError:
                ended = False
            bring.shutil.move = move
            with contextlib.redirect_stdout(io.StringIO()):
                one = srv.App(tmp / "try", nas=True)
            good = one.bring.has()["books"] == 3 and one.settings.get("levels") == {"en": "B2"} and (tmp / "try/books/1.epub").exists() and not (tmp / "try" / bring.BOX).exists()
            one.close()
            if not good or ended:
                break
            steps += 1
        check("換到一半斷電，每一步都接得上", good and ended and steps >= 4, steps)
        host._open()
    finally:
        server.shutdown()
        app.close()
        host.close()


def process(tmp):
    """主機是真的另一個行程：換上資料時整個重開、同一個埠回來。"""
    fd = {**os.environ, "GRADED_READER_HOST": "1", "PYTHONUNBUFFERED": "1", "GRADED_READER_BOOKS": str(tmp / "none"), "GRADED_READER_CALIBRE": str(tmp / "none")}
    with socket.socket() as k:
        k.bind(("127.0.0.1", 0))
        port = k.getsockname()[1]
    out = open(tmp / "log", "w+", encoding="utf-8")
    run = subprocess.Popen([sys.executable, "-m", "graded_reader", "--data", str(tmp / "nas"), "--port", str(port)], cwd=ROOT, env=fd, stdout=out, stderr=out)
    app, server = pc(tmp / "pc")
    try:
        log = lambda: (tmp / "log").read_text(encoding="utf-8")  # noqa: E731
        until(lambda: "graded-reader" in log() and code_in(log()), 20)
        fill(app, tmp)
        app.join.join(f"http://127.0.0.1:{port}", code_in(log()))
        app.join.move()
        check("真的主機：搬好、重開、書都在", until(lambda: app.join.state in ("done", "error"), 40) and app.join.state == "done" and run.poll() is None, (app.join.message, log()[-900:]))
        check("幫忙的連線自己接回來", until(lambda: app.hand.state in ("ready", "waiting"), 40), (app.hand.state, app.hand.message))
    finally:
        server.shutdown()
        app.close()
        run.terminate()
        run.wait(20)
        out.close()


def pages(tmp, name, p):
    ok = lambda label, good, got="": check(f"{name} {label}", good, got)  # noqa: E731
    host, (app, server) = Host(tmp / "nas"), pc(tmp / "pc")
    fill(app, tmp)
    app.settings.update({"setup_done": False, "library_path": "", "source": 0})
    app.db.run("UPDATE source SET removed_at=1")
    host.app.settings.update({"setup_done": True})
    old = add(host.app, fx.epub(tmp / "old.epub", title="Old"))
    br = getattr(p, name).launch()
    ctx = br.new_context(viewport={"width": 1000, "height": 900}, locale="zh-TW")
    pg, errs, base = ctx.new_page(), [], f"http://127.0.0.1:{app.port_}"
    pg.set_default_timeout(8000)
    pg.on("pageerror", lambda e: errs.append(str(e)) if not any(x in str(e) for x in QUIET) else None)
    text = lambda: pg.evaluate("document.body.innerText")  # noqa: E731
    button = lambda t, **k: pg.get_by_role("button", name=t, exact=True, **k)  # noqa: E731

    def look(n):
        if SHOTS:
            for dark in (False, True):
                pg.evaluate("d => document.body.classList.toggle('gr-dark', d)", dark)
                pg.wait_for_timeout(120)
                pg.screenshot(path=str(SHOTS / f"{name}_{n}{'_深' if dark else ''}.png"), full_page=True)
            pg.evaluate("document.body.classList.remove('gr-dark')")

    def said(word, seconds=8000):
        try:
            pg.wait_for_function("w => document.body.innerText.includes(w)", arg=word, timeout=seconds)
            return True
        except Exception:  # noqa: BLE001 — 等不到＝沒有寫
            return False
    try:
        pg.goto(base)
        ok("第一次使用先問怎麼用，預設只用這台", said("這台電腦要怎麼用") and pg.locator(".gr-choice[aria-pressed=true]").inner_text().startswith("只用這台") and "共 4 步" not in text(), text())
        look("1怎麼用")
        button("下一步").click()
        ok("只用這台：照原本的四步", said("第 1 步，共 4 步"))
        pg.locator("section:not([hidden])").get_by_role("button", name="上一步").click()
        pg.locator(".gr-choice", has_text="連到主機").click()
        button("下一步").click()
        pg.get_by_label("主機的網址").fill(host.url)
        pg.get_by_label("配對碼").fill("000000" if host.app.lan.invite()["code"] != "000000" else "111111")
        look("2連主機")
        button("連上主機").click()
        ok("配對碼不對：在原地說", said("配對碼不對"))
        pg.get_by_label("配對碼").fill(host.app.lan.invite()["code"])
        button("連上主機").click()
        ok("連上了：可以搬、可以幫忙", said("連上主機了") and said("這台有 3 本書、1 個單字") and pg.get_by_role("switch", name="用這台的模型幫忙").is_visible() and app.hand.on, text())
        look("3連上了")
        button("搬到主機").click()
        ok("主機有東西：寫有什麼、怎麼辦", said("主機上已經有東西了：1 本書。"), text())
        look("4主機有東西")
        host.app.books.remove(old)
        button("再看一次").click()
        ok("空的就先說會怎樣再搬", said("這台的一樣都不刪"))
        look("5要不要搬")
        button("開始搬").click()
        ok("搬好了", said("搬好了：3 本書、1 個單字", 30000), text())
        look("6搬好了")
        button("知道了").click()
        pg.get_by_role("switch", name="用這台的模型幫忙").click()
        ok("關掉就不幫忙", until(lambda: not app.hand.on))
        n = len(host.app.lan.info()["devices"])
        button("打開主機的書架").click()
        pg.wait_for_url(host.url + "/")
        pg.wait_for_function("document.querySelectorAll('.gr-book').length >= 2")
        ok("到主機的書架，書都在，這個瀏覽器自己配對好", "Emma" in text() and len(host.app.lan.info()["devices"]) == n + 1)
        pg.goto(base)
        pg.wait_for_url(host.url + "/")
        ok("再打開一次：不會又多一台裝置", len(host.app.lan.info()["devices"]) == n + 1)
        pg.goto(base + "/here")
        ok("看這台自己的：講清楚這是哪一個", said("這是這台電腦自己的書架"), text())
        look("7這台的書架")
        pg.goto("about:blank")
        pg.goto(base + "/here#set=data")
        pg.wait_for_selector("dialog[open]")
        ok("〔設定〕的「資料」看得到、改得了", said("主機：127.0.0.1"))
        pg.wait_for_timeout(300)
        look("8設定")
        host.app.lan.stop()
        ctx = br.new_context(viewport={"width": 1000, "height": 900}, locale="zh-TW")   # 同一個行程裡關掉再開，舊的連線還接在舊的那個上；真的重開不會
        pg = ctx.new_page()
        pg.set_default_timeout(8000)
        pg.goto(base + "/host")
        ok("主機關著：停在這一頁說原因", said("連不上主機") and "沒有回應" in text(), text())
        look("9連不上")
        host.app.lan.host(host.port)
        pg.wait_for_url(host.url + "/", timeout=15000)
        ok("主機開了：自己過去", True)
        host.app.lan.stop()
        pg.goto(base + "/host")
        said("連不上主機")
        button("先用這台").click()
        ok("先用這台：看得到自己的書", said("這是這台電腦自己的書架"))
        button("設定").click()
        pg.locator(".gr-sides-item[data-at=data]").click()
        pg.locator("dialog").get_by_role("button", name="只用這台", exact=True).click()
        ok("改回只用這台", until(lambda: not app.join.on))
        ok("下面的提示跟著收起來", until(lambda: pg.wait_for_timeout(50) or "這是這台電腦自己的書架" not in text()))
        ok("沒有錯誤訊息", not errs, errs[:4])
    except Exception as e:  # noqa: BLE001 — 停在哪一步要看得到
        if SHOTS:
            pg.screenshot(path=str(SHOTS / f"{name}_停住.png"))
        ok("走得完", False, (str(e)[:300], next(f.line[:160] for f in traceback.extract_tb(e.__traceback__) if f.filename == __file__), errs[:3], text()[:400]))
    finally:
        br.close()
        server.shutdown()
        app.close()
        host.close()


MUTANTS = [
    ("不看主機是不是空的", "graded_reader/bring.py", "if any(has.values()):", "if False:"),
    ("換上之前沒有再看一次", "graded_reader/bring.py", "            self._empty()   # 傳的時候有人在主機上加了東西\n", ""),
    ("沒到齊也換", "graded_reader/bring.py", "if self._got != set(self._want):", "if False:"),
    ("不核對內容", "graded_reader/bring.py", "if h.hexdigest() != sha:", "if False:"),
    ("停掉的還能傳", "graded_reader/bring.py", "if not number or number != self._id:", "if not number:"),
    ("什麼檔名都收", "graded_reader/bring.py", 'NAME.fullmatch(f["name"]) and', ""),
    ("家裡其他人也能搬", "graded_reader/server.py", "if not req.device or app.lan.person_of(req.device) != who.FIRST:", "if not req.device:"),
    ("主機配對過的不見了", "graded_reader/bring.py", 'for t in ("device", "device_setting", "helper")}', "for t in ()}"),
    ("那台配對過的也帶過來", "graded_reader/bring.py", 'new.run("DELETE FROM device")', "None"),
    ("金鑰沒清掉", "graded_reader/bring.py", "new.run(\"UPDATE source SET sealed=''\")", "None"),
    ("路徑也帶過來", "graded_reader/bring.py", "if k in SPEC and k not in STAY:", "if k in SPEC:"),
    ("主機原本的沒留", "graded_reader/bring.py", "                shutil.move(was, to)\n", "                shutil.rmtree(was) if was.is_dir() else was.unlink()\n"),
    ("設定換好才清暫存那一步漏了", "graded_reader/server.py", "            done(self.place.data)\n", ""),
    ("鑰匙可以一直用", "graded_reader/lan.py", "self._passes.pop(key, (0, 0, None)) if key", "self._passes.get(key, (0, 0, None)) if key"),
    ("鑰匙不會過期", "graded_reader/lan.py", "if until > now:", "if until:"),
    ("鑰匙一律是管理者的", "graded_reader/lan.py", "(self.person_of(device), now + PASS_S, ok)", "(who.FIRST, now + PASS_S, ok)"),
    ("不是排版的也收", "graded_reader/lan.py", "            if k in OWN:\n                try:", "            if k in SPEC:\n                try:"),
    ("沒在幫忙重開就忘了通行碼", "graded_reader/hand.py", '        self.lend()\n        if d.get("on"):', '        self._token = self._token if d.get("on") else ""\n        if d.get("on"):'),
    ("先看這台的沒有用", "graded_reader/join.py", "return self.on and not self.aside", "return self.on"),
    ("沒幫忙也載入模型", "graded_reader/server.py", "if self.join.on and not self.hand.on and not self.engine.outside:", "if False:"),
    ("改回只用這台時模型還停著", "graded_reader/join.py", "        if self.held:\n", "        if False:\n"),
    ("沒換上也說搬好了", "graded_reader/join.py", 'if (has["books"], has["words"]) == (own["books"], own["words"]):', "if True:"),
    ("停止沒有用", "graded_reader/join.py", "        if self._stop.is_set():\n            raise Stopped\n", ""),
]

PARTS = [using, passes, moving, on_pc, door, halfway, process]
if __name__ == "__main__":
    if "--mutants" not in sys.argv:
        for part in PARTS:
            if os.environ.get("PART", part.__name__) != part.__name__:
                continue
            with tempfile.TemporaryDirectory() as t:
                try:
                    part(pathlib.Path(t))
                except Exception:  # noqa: BLE001 — 停在哪裡要看得到，其他幾組照樣跑
                    check(f"{part.__name__} 走得完", False, traceback.format_exc()[-900:])
        if "--no-pages" not in sys.argv and not os.environ.get("PART"):
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                for engine in [a for a in sys.argv[1:] if a in ("chromium", "firefox", "webkit")] or ENGINES:
                    with tempfile.TemporaryDirectory() as t:
                        pages(pathlib.Path(t), engine, p)
        print(f"{len(BAD)} 項沒過" if BAD else "全部通過")
        sys.exit(bool(BAD))
    only = os.environ.get("ONLY", "")
    for name, file, old, new in caught.left([("對照：什麼都沒壞", "graded_reader/join.py", "EVERY_S = 0.5", "EVERY_S = 0.5"), *MUTANTS]):
        if only and not any(x in name for x in only.split("|")):
            continue
        with tempfile.TemporaryDirectory() as t:
            shutil.copytree(ROOT, t, dirs_exist_ok=True, symlinks=True, ignore=shutil.ignore_patterns(".git"))
            f = pathlib.Path(t) / file
            code = f.read_text(encoding="utf-8")
            assert code.count(old) == 1, (name, code.count(old))
            f.write_text(code.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, "tests/test_join.py", "--no-pages"], cwd=t, capture_output=True, text=True, timeout=300)
            caught.mark((name, file, old, new), r.returncode)
            print(("對照通過" if r.returncode == 0 else "對照沒過！") if name.startswith("對照") else "抓到" if r.returncode else "沒抓到！", name, [x[5:45] for x in r.stdout.splitlines() if x.startswith("FAIL")][:2], flush=True)
            if name.startswith("對照") and r.returncode:
                print(r.stdout[-800:], r.stderr[-800:])
                sys.exit(1)
