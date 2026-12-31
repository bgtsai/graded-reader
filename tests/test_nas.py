"""跑在沒有螢幕的主機上（graded_reader/nas.py，Docker）：第一組配對碼、誰能做什麼、從哪裡連得進來、關機。
python3 tests/test_nas.py [引擎…] [--no-pages] [--shots 資料夾] [--mutants]（ONLY="程式片段"）。真的容器由 Actions 另外跑（tests/test_docker.py）。"""
import contextlib
import io
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import tempfile
import time
import traceback
import types

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1]), str(pathlib.Path(__file__).parent)]
import caught
import fixtures as fx  # noqa: E402
from graded_reader.engine import model_id  # noqa: E402
from graded_reader import lan, nas, server as srv, vault, who  # noqa: E402
from test_lan import ask  # noqa: E402
from test_flow import BAD, ENGINES, QUIET, ROOT, SHOTS, check  # noqa: E402

CODE = re.compile(r"^     (\d{3}) (\d{3})$", re.M)
CLOSED = ["/api/pick/model", "/api/update", "/api/place", "/api/carry/look", "/api/hand", "/api/host"]


def told(do):
    """做這件事時印在紀錄裡的字。"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        got = do()
    return got, out.getvalue()


def code_in(text):
    m = CODE.findall(text)
    return "".join(m[-1]) if m else ""


class Box:
    """一台主機。go(誰的 cookie, 方法, 路徑, 內容) → (狀態, 內容)"""
    def __init__(self, folder):
        self.app = srv.App(folder, nas=True)
        _, self.log = told(lambda: self.app.lan.host(0))
        self.port = self.app.lan.server.server_port

    def go(self, token, method, path, body=None, host="192.168.1.20:43217", **headers):
        s, d, h = ask("127.0.0.1", self.port, method, path, body, cookie=token, headers={"Host": host, **headers})
        self.head = h
        try:
            return s, json.loads(d)
        except ValueError:
            return s, d

    def pair(self, code, **more):
        s, d = self.go("", "POST", "/api/pair", {"code": code}, **more)
        return (self.head.get("Set-Cookie", "").split(";")[0].partition("=")[2] if s == 200 else ""), d


def first(tmp):
    """第一次：配對碼在紀錄裡，配對的那台就是管理者。"""
    b = Box(tmp / "a")
    try:
        code = code_in(b.log)
        check("配對碼印在紀錄裡，中英文都有", len(code) == 6 and "還沒有管理者" in b.log and "No administrator" in b.log, b.log)
        s, d = b.go("", "GET", "/")
        check("沒配對的轉到配對頁，頁面知道是第一次", s == 302 and 'data-nas="first"' in b.go("", "GET", "/pair")[1])
        check("沒配對的讀不到資料", b.go("", "GET", "/api/words")[0] == 401 and b.go("", "GET", "/api/lan")[0] == 401)
        b.app.lan.uninvite()
        wrong = f"{(int(code) + 1) % 10**6:06}"
        tries, log = told(lambda: [b.pair(wrong)[1] for _ in range(lan.WRONG_MAX)])
        new = code_in(log)
        check("猜錯太多次：鎖住、換一組、新的也印出來", new and new != code and "太多次" in b.pair(new)[1]["message"], log)
        b.app.lan._locked = 0
        check("舊的那一組不能用了", not b.pair(code)[0])
        boss, _ = b.pair(new)
        check("還沒有管理者時不會過期，配對得到", bool(boss))
        check("只能用一次", not b.pair(new)[0])
        check("配對過就不再說是第一次", 'data-nas="more"' in b.go("", "GET", "/pair")[1])
        check("沒人打開〔其他裝置〕：告訴他去哪裡找配對碼", "容器的紀錄" in b.pair("123456")[1]["message"])
        s, d = b.go(boss, "GET", "/")
        check("管理者先走第一次使用", s == 302 and b.head["Location"] == "/setup" and b.go(boss, "GET", "/setup")[0] == 200)
        boss_id = b.app.lan.known(boss)
        _, log = told(lambda: b.app.lan.remove(boss_id))
        check("管理者最後一台也移除：再印一組", code_in(log) and b.pair(code_in(log))[0], log)
        _, log = told(b.app.lan.door)
        check("已經有管理者時，啟動照樣印一組，寫明十分鐘", code_in(log) and "10 分鐘" in log and time.time() < b.app.lan._door["until"] <= time.time() + lan.INVITE_S, log)
    finally:
        b.app.close()


def rights(tmp):
    """管理者能做電腦上才能做的；家裡其他人照舊不行；主機上用不到的都關掉。"""
    b = Box(tmp / "b")
    app = b.app
    try:
        boss, _ = b.pair(code_in(b.log))
        s, d = b.go(boss, "GET", "/api/status")
        check("頁面知道這是主機、可以管理", d["here"] is True and d["nas"] is True and d["can_pick"] is False, d)
        s, d = b.go(boss, "POST", "/api/people", {"name": "小美"})
        check("可以加家裡的人", s == 200, d)
        mei = next(p["id"] for p in d["people"] if p["name"] == "小美")
        s, d = b.go(boss, "POST", "/api/lan/invite", {"person": mei})
        check("網址是現在這個頁面用的，不是容器裡面的", s == 200 and b.go(boss, "GET", "/api/lan")[1]["urls"] == ["http://192.168.1.20:43217/"], d)
        kid, _ = b.pair(d["code"])
        only = [("GET", "/api/lan"), ("GET", "/api/sources"), ("GET", "/api/calibre/libraries"), ("GET", "/setup"), ("GET", "/api/journal")]
        check("原本只有電腦上能做的：管理者可以", all(b.go(boss, m, p)[0] == 200 for m, p in only), [(p, b.go(boss, m, p)[0]) for m, p in only])
        check("家裡其他人不行", all(b.go(kid, m, p)[0] == 403 for m, p in only) and b.go(kid, "GET", "/api/status")[1]["here"] is False and "管理者" in b.go(kid, "GET", "/api/lan")[1]["message"])
        check("用不到的都關掉", all({b.go(boss, m, p, {} if m == "POST" else None)[0] for m in ("GET", "POST")} == {403} for p in CLOSED))
        check("還沒配對的連線不算管理者", srv.Handler.admin.fget(types.SimpleNamespace(lan=True, app=app, device=None)) is False)
        check("管理者不能把自己關在外面", b.go(boss, "PUT", "/api/lan", {"on": False})[0] == 403 and app.lan.on)
        s, d = b.go(boss, "PUT", "/api/settings", {"folder_path": "/books/novels", "mode": "compare", "levels": {"en": "B2"}, "reader": {"font": 30}})
        check("管理者改得了書放在哪裡，也看得到", s == 200 and d["values"]["folder_path"] == "/books/novels" == app.settings.get("folder_path"), d)
        two = app.lan.pair("", app.lan.invite(who.FIRST)["code"], "", False)[0]
        v = b.go(two, "GET", "/api/settings")[1]["values"]
        check("排版、模式每台各記各的，難度共用", v["mode"] != "compare" and v["reader"] == {} and v["levels"]["en"] == "B2" and b.go(boss, "GET", "/api/settings")[1]["values"]["reader"] == {"font": 30} and app.settings.get("reader") == {}, v["reader"])
        check("一個值不對就全部不存", b.go(boss, "PUT", "/api/settings", {"mode": "x", "folder_path": "/y"})[0] == 400 and app.settings.get("folder_path") == "/books/novels")
        b.go(boss, "POST", "/api/settings/reset", {"keys": ["reader", "folder_path"]})
        v = b.go(boss, "GET", "/api/settings")[1]["values"]
        check("恢復預設：自己這台的和全家的都會", v["reader"] == {} and v["folder_path"] == "" and "sealed" not in json.dumps(v["helping"]), v["reader"])
        s, d = b.go(kid, "PUT", "/api/settings", {"folder_path": "/x"})
        check("其他人改不了、也看不到路徑", s == 403 and "folder_path" not in b.go(kid, "GET", "/api/settings")[1]["values"])
        app.settings.update({"setup_done": True})
        app.engine.start()
        check("沒有模型時說的是主機的話", "還沒有電腦來幫忙" in app.engine.message, app.engine.message)
        told(lambda: app.lan.remove(app.lan.known(boss)))
        check("移除後馬上不能管理", b.go(boss, "GET", "/api/lan")[0] == 401)
    finally:
        app.close()


def door(tmp):
    """從哪裡連得進來：家裡的位址與名稱可以；別人的網站改 DNS 指過來的不行。"""
    b = Box(tmp / "c")
    try:
        yes = ["192.168.1.20:43217", "10.0.0.5", "nas:43217", "my-nas", "diskstation.local:8080", "nas.home.arpa", "[fd00::5]:43217", "127.0.0.1:1"]
        no = ["evil.example:43217", "192.168.1.20.evil.example", "8.8.8.8:43217", "", "a.b", "evil.local.example", "134744072", "[::", "nas@evil.example"]
        check("家裡的位址和名稱都進得來", all(b.go("", "GET", "/pair", host=h)[0] == 200 for h in yes), [h for h in yes if b.go("", "GET", "/pair", host=h)[0] != 200])
        check("外面申請得到的名稱不行", all(b.go("", "GET", "/pair", host=h)[0] == 403 for h in no), [h for h in no if b.go("", "GET", "/pair", host=h)[0] != 403])
        check("別的網站送來的不收", b.go("", "POST", "/api/pair", {"code": "1"}, Origin="http://evil.example")[0] == 403 and b.go("", "POST", "/api/pair", {"code": "1"}, Origin="http://192.168.1.20:43217")[1]["error"] == "pair_failed")
        os.environ["GRADED_READER_URL"] = "https://read.example.com/, http://other.example:8080"
        boss, _ = b.pair(code_in(b.log), host="read.example.com", Origin="https://read.example.com")
        check("自己設的網址（反向代理）可以，配對網址也用它", boss and b.go(boss, "GET", "/api/lan", host="read.example.com")[1]["urls"] == ["https://read.example.com/"] and b.go("", "GET", "/pair", host="evil.example")[0] == 403)
    finally:
        os.environ.pop("GRADED_READER_URL", None)
        b.app.close()


def books(tmp):
    """掛進來的資料夾自己找。"""
    top = tmp / "books"
    for p in ("Calibre 書庫", "小說/英文", "@eaDir", "#recycle", ".x"):
        (top / p).mkdir(parents=True)
    (top / "Calibre 書庫" / "metadata.db").touch()
    os.environ["GRADED_READER_BOOKS"] = str(top)
    try:
        check("書庫放在自己的 EPUB 裡面也找得到；外面那一層不列，同一本才不會出現兩次", nas.folders() == ([str(top / "Calibre 書庫")], [str(top / "小說")]), nas.folders())
        (tmp / "cal").mkdir()
        (top / "Calibre 書庫" / "metadata.db").rename(tmp / "cal/metadata.db")
        os.environ["GRADED_READER_CALIBRE"] = str(tmp / "cal")
        check("分開掛：書庫一個、自己的 EPUB 一個，NAS 自己的資料夾不列", nas.folders() == ([str(tmp / "cal")], [str(top), str(top / "Calibre 書庫"), str(top / "小說")]), nas.folders())
        os.environ["GRADED_READER_CALIBRE"] = str(tmp / "nothing")
        os.environ["GRADED_READER_BOOKS"] = str(tmp / "nothing")
        check("沒有掛也不會出錯", nas.folders() == ([], []))
    finally:
        os.environ.pop("GRADED_READER_BOOKS")
        os.environ.pop("GRADED_READER_CALIBRE", None)


def models(tmp):
    """模型檔：自己放的列得出來；沒有掛 /models 就放資料夾裡。"""
    home = tmp / "m"
    (home / "gemma").mkdir(parents=True)
    for n in ("b.gguf", "gemma/a.gguf", "gemma/mmproj-a.gguf", "big-00001-of-00003.gguf", "big-00002-of-00003.gguf", "x.txt"):
        (home / n).touch()
    check("附件與分割檔的後面幾個不列", [pathlib.Path(p).name for p in nas.models(home)] == ["b.gguf", "big-00001-of-00003.gguf", "a.gguf"], nas.models(home))
    check("沒有掛就放資料夾裡，重建容器不會不見", nas.model_home(tmp / "data") == tmp / "data/models")
    os.environ["GRADED_READER_MODELS"] = str(home)
    b = Box(tmp / "e")
    try:
        boss, _ = b.pair(code_in(b.log))
        s, d = b.go(boss, "GET", "/api/download")
        check("下載只要模型檔，不下載 Windows 的 llama.cpp", s == 200 and d["missing"] == ["model"] and d["folder"] == str(home) and len(d["files"]) == 3 and 7500 < d["need"] < 9000 and d["least"] < d["easy"], d)
        exe = tmp / "llama-server"
        exe.write_text("#!/bin/sh\necho 'Available devices:'\necho '  Vulkan0: Intel(R) Arc A380 (4096 MiB, 3900 MiB free)'\necho '  Vulkan1: llvmpipe (LLVM 19) (64000 MiB, 60000 MiB free)'\n")
        exe.chmod(0o755)
        check("看得出有哪張顯示卡、多少記憶體；用處理器假裝的不算", os.name == "nt" or nas.cards(str(exe)) == [{"name": "Intel(R) Arc A380", "total": 4096}], nas.cards(str(exe)))
    finally:
        os.environ.pop("GRADED_READER_MODELS")
        b.app.close()


def keys(tmp):
    """金鑰：重開還在，資料庫裡看不到，沒有那個鑰匙檔就解不開。"""
    keep = vault._file, vault.can_keep
    try:
        vault.keep_in(tmp / "key")
        a, b = vault.seal("sk-秘密" + "x" * 90), vault.seal("sk-秘密" + "x" * 90)
        check("加密後還原得回來，每次不一樣", vault.unseal(a) == vault.unseal(b) == "sk-秘密" + "x" * 90 and a != b and "xxx" not in str(vault.base64.b64decode(a)))
        check("鑰匙檔只有自己讀得到", os.name == "nt" or (tmp / "key").stat().st_mode & 0o077 == 0)
        (tmp / "key").unlink()
        try:
            vault.unseal(a)
            check("換了鑰匙就解不開", False)
        except vault.Locked:
            check("換了鑰匙就解不開", True)
    finally:
        vault._file, vault.can_keep = keep


def process(tmp):
    """真的開起來：聽外面、docker stop 會好好收掉、不會自己結束。"""
    port = 43391
    env = {**os.environ, "GRADED_READER_HOST": "1", "GRADED_READER_DATA": str(tmp / "p"), "PYTHONUNBUFFERED": "1"}
    log = open(tmp / "log.txt", "w+", encoding="utf-8")
    p = subprocess.Popen([sys.executable, "-m", "graded_reader", "--port", str(port)], cwd=ROOT, env=env, stdout=log, stderr=log)
    try:
        end, s = time.time() + 20, 0
        while time.time() < end and s != 200:
            try:
                s = ask("127.0.0.1", port, "GET", "/pair")[0]
            except OSError:
                time.sleep(0.2)
        text = lambda: (tmp / "log.txt").read_text(encoding="utf-8")
        check("開得起來，配對碼在紀錄裡", s == 200 and code_in(text()), text()[-1500:])
        p.send_signal(signal.SIGTERM)
        code = p.wait(15)
        check("docker stop：好好收掉、沒有錯誤", code == 0 and "Traceback" not in text() and not list((tmp / "p").glob("*.db-wal")), (code, text()[-1500:]))
    finally:
        p.kill()
        log.close()


def pages(tmp, name, pw):
    """整個走一遍：輸入紀錄裡的配對碼 → 第一次使用 → 選掛進來的資料夾 → 設定、其他裝置裡只有用得到的。每一頁都用介面自檢的規則量。"""
    from look_rules import BARE, FREE, LOOK
    top = tmp / "books"
    (top / "小說").mkdir(parents=True)
    fx.library(tmp / "Calibre")
    fx.epub(top / "小說" / "b.epub", title="Loose Book")
    os.environ.update(GRADED_READER_BOOKS=str(top), GRADED_READER_CALIBRE=str(tmp / "Calibre"))
    (tmp / "models").mkdir()
    (tmp / "models/mine.gguf").write_bytes(b"GGUF" + b"0" * 100)
    os.environ.update(GRADED_READER_MODELS=str(tmp / "models"), GRADED_READER_LLAMA=os.environ.get("FAKE_LLAMA") or str(ROOT / "tests/fake_llama.py"))
    (tmp / "ctl.json").write_text('{"delay": 0.01, "shrink": true}', encoding="utf-8")   # fake_llama.py 要讀的
    os.environ["FAKE_CTL"] = str(tmp / "ctl.json")
    b = Box(tmp / "d")
    b.app.first_start()
    base, errs = f"http://127.0.0.1:{b.port}", []
    br = getattr(pw, name).launch()
    pg = br.new_context(viewport={"width": 1100, "height": 800}, locale="zh-TW").new_page()
    pg.set_default_timeout(8000)
    pg.on("pageerror", lambda e: errs.append(str(e)) if not any(x in str(e) for x in QUIET) else None)
    pg.on("console", lambda m: errs.append(f"{m.text} {m.location.get('url')}") if m.type == "error" and not any(x in m.text for x in QUIET) else None)
    ok = lambda label, good, got="": check(f"{name} {label}", good, got)
    text = lambda what="dialog[open]": pg.locator(what).last.inner_text()

    def look(label):
        pg.wait_for_timeout(250)
        for size, (w, h) in {"電腦": (1100, 800), "手機": (390, 800)}.items():
            pg.set_viewport_size({"width": w, "height": h})
            pg.wait_for_timeout(150)
            got = pg.evaluate(LOOK, [FREE, BARE])
            ok(f"{label}（{size}）排得整齊", not got, got[:4])
            if SHOTS:
                pg.screenshot(path=str(SHOTS / f"{name}_{label}_{size}.png"))
        pg.set_viewport_size({"width": 1100, "height": 800})
    try:
        pg.goto(base + "/")
        ok("第一次：說明去哪裡找配對碼", "日誌" in text("#app") and "第一次使用" in text("#app"), text("#app"))
        look("1配對")
        pg.get_by_label("配對碼").fill(code_in(b.log))
        pg.get_by_role("button", name="配對").click()
        pg.wait_for_url("**/setup")
        pg.get_by_role("button", name="下一步").click()
        pg.wait_for_function("document.querySelector('#s-library').value.endsWith('Calibre')")
        ok("找到的 Calibre 書庫直接用", b.app.settings.get("library_path") == str(tmp / "Calibre"))
        pg.wait_for_function("document.querySelector('#s-folder').value.endsWith('books')")
        ok("自己的 EPUB 也直接用", b.app.settings.get("folder_path") == str(top))
        pg.locator(".gr-row", has_text="小說").get_by_role("button", name="使用").click()
        pg.wait_for_function("document.querySelector('#s-folder').value.endsWith('小說')")
        ok("要改用裡面的某一個，點一下就好", b.app.settings.get("folder_path") == str(top / "小說"))
        look("2書放在哪裡")
        pg.locator("section:not([hidden])").get_by_role("button", name="下一步").click()
        now = text("section:not([hidden])")
        ok("模型：可以給別台電腦跑、也可以在這台跑，預設不跑", "有顯示卡的電腦來跑" in now and "llama" not in now and "還沒有電腦來幫忙" in now and "mine.gguf" in now and b.app.settings.get("model_path") == "", now)
        look("3模型")
        row = lambda what: pg.locator("li", has_text=what)
        row("mine.gguf").get_by_role("button", name="使用").click()
        pg.wait_for_function("[...document.querySelectorAll('.s-engine button')].some((b) => b.textContent === '暫停模型')")
        end = time.time() + 20
        while time.time() < end and not b.app.local.ready:
            pg.wait_for_timeout(100)
        ok("選了就在這台跑", b.app.local.ready and row("mine.gguf").get_attribute("aria-current") == "true", b.app.local.message)
        row("不在這台跑").get_by_role("button", name="使用").click()
        pg.wait_for_function("!document.querySelector('.s-engine button').offsetParent")
        ok("不在這台跑：模型關掉", b.app.settings.get("model_path") == "" and b.app.local.state == "none", b.app.local.state)
        for p in (tmp / "models").glob("*.gguf"):
            p.unlink()
        pg.reload()
        for _ in range(2):
            pg.locator("section:not([hidden])").get_by_role("button", name="下一步").click()
        pg.wait_for_selector(".s-get:not([hidden])")
        ok("一個模型都沒有：可以在這裡下載，寫明放哪裡", "下載" in text(".s-get:not([hidden])") and str(tmp / "models") in text(".s-get:not([hidden])") and not row("不在這台跑").is_visible(), text(".s-get:not([hidden])"))
        look("3模型_下載")
        nas.cards, was = lambda exe: [{"name": "Intel(R) Arc A380", "total": 4096}], nas.cards
        (tmp / "models/big.gguf").touch()
        os.truncate(tmp / "models/big.gguf", 7 << 30)
        (tmp / "models/near.gguf").touch()
        os.truncate(tmp / "models/near.gguf", 1500 << 20)   # 加上運算空間約 2.6 GB，4 GB 的卡剩 1.4 GB
        (tmp / "models/small.gguf").touch()
        b.app.settings.update({"pace": {model_id(str(tmp / "models/small.gguf")): 21.6}})
        pg.reload()
        for _ in range(2):
            pg.locator("section:not([hidden])").get_by_role("button", name="下一步").click()
        row("big.gguf").wait_for()
        ok("很吃緊的：寫總共、佔多少、剩多少，還是可以用", "很吃緊：顯示卡共 4.0 GB，模型約佔 2.6 GB，只剩 1.4 GB" in row("near.gguf").inner_text() and row("near.gguf").get_by_role("button", name="使用").is_enabled(), row("near.gguf").inner_text())
        ok("跑過的寫一頁大約等幾秒，沒跑過的不寫", "一頁大約等 22 秒" in row("small.gguf").inner_text() and "一頁" not in row("near.gguf").inner_text(), row("small.gguf").inner_text())
        ok("放不下的先講，放得下的寫要多少", "放不下" in row("big.gguf").inner_text() and "4.0 GB" in row("big.gguf").inner_text() and "吃緊" not in row("small.gguf").inner_text() and "放不下" not in row("small.gguf").inner_text() and "A380" in text("section:not([hidden])"), text("section:not([hidden])"))
        look("3模型_放不下")
        nas.cards = was
        pg.locator("section:not([hidden])").get_by_role("button", name="下一步").click()
        pg.get_by_role("button", name="開始使用").click()
        pg.wait_for_url(base + "/")
        pg.wait_for_function("document.querySelectorAll('.gr-book').length >= 2")
        pg.get_by_role("button", name="其他裝置").click()
        pg.wait_for_selector(".l-code")
        now = text()
        ok("其他裝置：網址是現在用的，沒有 Windows 的說明與開關", base + "/" in now and "Windows" not in now and not pg.get_by_role("switch", name="讓其他裝置連進來").is_visible() and "管理者，1 台裝置" in now, now)
        look("4其他裝置")
        pg.keyboard.press("Escape")
        pg.get_by_role("button", name="設定", exact=True).click()
        pg.wait_for_selector(".gr-sides")
        said = {}
        for key in ("general", "library", "model", "data", "about"):
            pg.locator(f".gr-sides-item[data-at={key}]").click()
            pg.wait_for_timeout(150)
            said[key] = text()
            if key in ("library", "model", "about"):
                look("5設定_" + key)
                pg.locator(f".gr-sides-item[data-at={key}]").click() if pg.locator(f".gr-sides-item[data-at={key}]").is_visible() else None
        ok("設定：用不到的都不出現", not any(x in "".join(said.values()) for x in ("llama.cpp", "右下角", "小程式", "檢查更新", "不讓電腦睡著", "幫忙其他使用者的任務\n")), said)
        ok("設定：模型來源、匯出、怎麼更新都在", "自己的模型" in said["model"] and "外部 API" in said["model"] and "匯出" in said["data"] and "重新下載映像檔" in said["about"], said)
        ok("沒有錯誤訊息", not errs, errs[:4])
    except Exception as e:  # noqa: BLE001 — 停在哪一步要看得到
        if SHOTS:
            pg.screenshot(path=str(SHOTS / f"{name}_停住.png"))
        ok("走得完", False, (str(e)[:300], next(f.line[:160] for f in traceback.extract_tb(e.__traceback__) if f.filename == __file__), errs[:3]))
    finally:
        os.environ.pop("GRADED_READER_BOOKS", None)
        os.environ.pop("GRADED_READER_CALIBRE", None)
        os.environ.pop("GRADED_READER_MODELS", None)
        os.environ.pop("GRADED_READER_LLAMA", None)
        br.close()
        b.app.close()


MUTANTS = [
    ("跑過的寫一頁大約等幾秒", "web/sources.js", ", aPage(f.pace)]", "]"),
    ("家裡其他人也能管理", "graded_reader/server.py", "and self.app.lan.person_of(self.device) == who.FIRST", ""),
    ("沒有配對也算管理者", "graded_reader/server.py", "self.app.nas and self.device is not None and", "self.app.nas and"),
    ("用不到的沒有關", "graded_reader/server.py", "if nas.OFF.fullmatch(path) or ", "if "),
    ("可以把自己關在外面", "graded_reader/server.py", ' or (method, path) == ("PUT", "/api/lan")', ""),
    ("什麼名稱都收", "graded_reader/nas.py", 'return f"http://{host}" if ok else None', 'return f"http://{host}"'),
    ("猜錯太多次沒有換掉紀錄裡那組", "graded_reader/lan.py", "self.door() if i is self._door else self._fresh(p)", "self._fresh(p)"),
    ("紀錄裡那組可以一直用", "graded_reader/lan.py", "if used is self._door:", "if False:"),
    ("最後一台移除後不再印", "graded_reader/lan.py", "if self.app.nas and self.server and self.alone():", "if False:"),
    ("網址用容器裡面的", "graded_reader/lan.py", "[base] if base else", "[base] if False else"),
    ("管理者的排版寫進全家的", "graded_reader/server.py", "for k in list(d) if req.device and k in OWN}", "for k in list(d) if False}"),
    ("放不下的沒有講", "graded_reader/engine.py", "return self._need(model) if model else size // gpu.MB + FIRST_EXTRA_MB", "return 0"),
    ("分割檔後面幾個也列", "graded_reader/nas.py", ' and not re.search(r"-(?!00001)', ' or re.search(r"-(?!00001)'),
    ("NAS 也要下載 Windows 的 llama.cpp", "graded_reader/server.py", '(("model",) if app.nas else ("llama", "model"))', '("llama", "model")'),
    ("不接 docker stop", "graded_reader/__main__.py", "signal.signal(signal.SIGTERM, signal.default_int_handler)", "pass"),
]

if __name__ == "__main__":
    if "--mutants" in sys.argv:
        only = os.environ.get("ONLY", "")
        for name, file, old, new in caught.left([("對照：什麼都沒壞", "graded_reader/nas.py", "MOST = 6", "MOST = 6"), *MUTANTS]):
            if only and not any(x in name for x in only.split("|")):
                continue
            with tempfile.TemporaryDirectory() as t:
                import shutil
                shutil.copytree(ROOT, t, dirs_exist_ok=True, symlinks=True, ignore=shutil.ignore_patterns(".git"))
                f = pathlib.Path(t) / file
                code = f.read_text(encoding="utf-8")
                assert code.count(old) == 1, (name, code.count(old))
                f.write_text(code.replace(old, new), encoding="utf-8")
                r = subprocess.run([sys.executable, "tests/test_nas.py", "chromium" if file.startswith("web/") else "--no-pages"], cwd=t, capture_output=True, text=True, timeout=120)
                caught.mark((name, file, old, new), r.returncode)
                print(("對照通過" if r.returncode == 0 else "對照沒過！") if name.startswith("對照") else "抓到" if r.returncode else "沒抓到！", name, [x[5:40] for x in r.stdout.splitlines() if x.startswith("FAIL")][:2], flush=True)
                if name.startswith("對照") and r.returncode:
                    print(r.stdout[-800:], r.stderr[-800:])
                    sys.exit(1)
        sys.exit()
    for part in (first, rights, door, books, models, keys, process):
        with tempfile.TemporaryDirectory() as t:
            part(pathlib.Path(t))
    if "--no-pages" not in sys.argv:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            for engine in [a for a in sys.argv[1:] if a in ("chromium", "firefox", "webkit")] or ENGINES:
                with tempfile.TemporaryDirectory() as t:
                    pages(pathlib.Path(t), engine, p)
    print(f"{len(BAD)} 項沒過" if BAD else "全部通過")
    sys.exit(bool(BAD))
