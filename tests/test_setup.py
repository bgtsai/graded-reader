"""第一次使用、操作說明、頁面上的通知、設定裡的「小程式」。
python3 tests/test_setup.py [引擎…] [--shots 資料夾] [--mutants]。ONLY="程式片段|程式片段" 只跑幾條。"""
import hashlib
import http.server
import json
import os
import pathlib
import sys
import tempfile
import threading
import time

import caught
import test_flow as tf
from test_flow import ENGINES, HERE, Case, sync_playwright
from test_position import BAD, check

import fixtures as fx
from graded_reader import download, notice


class Files(http.server.BaseHTTPRequestHandler):
    data, slow = {}, 0.0

    def log_message(self, *a):
        pass

    def do_GET(self):
        raw, asked = self.data[self.path], self.headers.get("Range")
        begin = int(asked[6:-1]) if asked else 0
        self.send_response(206 if begin else 200)
        self.send_header("Content-Length", str(len(raw) - begin))
        self.end_headers()
        for i in range(begin, len(raw), 20000):
            time.sleep(Files.slow)
            try:
                self.wfile.write(raw[i:i + 20000])
            except OSError:
                return


def setup(c):
    pg, js, ok, until = c.pg, c.js, c.ok, c.until
    name = lambda t: pg.locator(".u-box:not([hidden])").get_by_role("button", name=t, exact=True)
    get = c.app.settings.get
    text = "document.querySelector('.u-box:not([hidden])')?.innerText ?? ''"
    c.app.settings.reset(["setup_done", "tips_seen", "model_path", "llama_path"])
    lib = c.tmp / "my lib"
    fx.library(lib)
    os.environ["CALIBRE_CONFIG_DIRECTORY"] = str(c.tmp)
    (c.tmp / "global.py.json").write_text(json.dumps({"library_path": str(lib)}))
    c.app.start_engine()

    # ---- 書庫 ----
    pg.goto(c.base + "/")
    ok("第一次打開就到這裡", until("location.pathname === '/setup' && /這台電腦要怎麼用/.test(document.body?.innerText)"), pg.url)
    name("下一步").click()   # 只用這台；連到主機的在 test_join.py
    ok("只用這台：從第 1 步開始", until("/第 1 步/.test(document.body.innerText)"))
    ok("先選要讀的語言，英文先打開", js("[...document.querySelectorAll('.u-box:not([hidden]) .gr-sw')].map((x) => x.getAttribute('aria-checked')).join()") == "true,false,false,true", js(text))
    pg.get_by_role("switch", name="使用Français", exact=True).click()
    ok("打開法文", until("document.querySelectorAll('.u-box:not([hidden]) .gr-sw[aria-checked=true]').length === 3") and set(c.app.packs.chosen) == {"en", "fr", "zh-Hant"}, c.app.packs.chosen)
    c.shot("0_language")
    name("下一步").click()
    ok("自動用找到的書庫", until(f"/讀到 \\d+ 本/.test({text})") and get("library_path") == str(lib), get("library_path"))
    ok("焦點在下一步", js("document.activeElement.textContent") == "下一步")
    c.shot("1_library")
    name("下一步").click()

    # ---- 模型 ----
    ok("還沒有模型：說要下載多少、剩多少空間", until(f"/要下載 [\\d.]+ [GM]B，這個磁碟剩 [\\d.]+ GB/.test({text})"), js(text))
    ok("沒選模型時不能啟動", js("[...document.querySelectorAll('.s-engine button')][0].getAttribute('aria-disabled')") == "true")
    c.shot("2_model")
    place = pg.get_by_label("放在哪個資料夾")
    place.fill("models")
    place.press("Enter")
    ok("不是完整路徑：講原因、不能下載", until(f"/完整的路徑/.test({text})") and js("document.querySelector('.s-get > .gr-row:not(.gr-field) .gr-btn').getAttribute('aria-disabled')") == "true", js(text))
    place.fill(str(c.tmp / "dl"))
    place.press("Enter")
    ok("換資料夾", until(f"/要下載/.test({text})") and get("download_path") == str(c.tmp / "dl"))
    Files.slow = 0.15  # 太快的話，電腦忙的時候還沒按〔停止〕就下載完了
    name("下載").click()
    ok("下載中：進度", until("parseFloat(document.querySelector('.s-get .gr-bar span').style.width) > 5") and name("停止").is_visible(), js(text))
    ok("模型狀態也寫下載中", until("/模型下載中，\\d+%/.test(document.querySelector('.s-engine').innerText)"), js("document.querySelector('.s-engine').innerText"))
    c.shot("3_download")
    name("停止").click()
    ok("停止後可以接著下載", until(f"/停下來了/.test({text})") and name("下載").is_visible(), js(text))
    Files.slow = 0.01
    name("下載").click()
    name("下一步").click()
    ok("不用等，直接下一步", until("/第 4 步/.test(document.body.innerText)"))

    # ---- 難度 ----
    groups = "[...document.querySelectorAll('section:not([hidden]) .gr-named')].map((x) => x.textContent)"
    ok("寫明是打開書時看到什麼，每種語言一組", "打開書時，想看到什麼畫面？" in js(text) and "打開「English」的書時" in js(groups) and "打開「Français」的書時" in js(groups), js(groups))
    values = "[...document.querySelectorAll('section:not([hidden]) #u-en-0-lang, section:not([hidden]) [id^=u-en-]')].map((x) => x.value)"
    ok("單頁、左頁、右頁三列", js(values) == ["own", "B1", "own", "B1", "own", "original"], js(values))
    made = "document.querySelector('.u-made').innerText"
    ok("英文有例句，先是 B1，寫出英檢對照", "改寫成 B1（英檢中級）" in js(made) and "a lot of money" in js(made) and "It is a truth universally" in js("document.querySelector('.u-from').innerText"), js(made))
    pg.locator("#u-en-0-level").select_option("B2")
    ok("例句跟著選的那一級變", "改寫成 B2" in js(made) and "large fortune" in js(made), js(made))
    pg.locator("#u-fr-0-level").select_option("A2")
    pg.locator("#u-fr-2-lang").select_option("ZH")
    c.shot("4_level")
    js("document.body.classList.toggle('gr-dark')")
    c.rest(300)
    c.shot("5_level_dark")
    js("document.body.classList.toggle('gr-dark')")
    name("上一步").click()
    ok("下載好就自己載入、欄位補上", until("/模型準備好了/.test(document.querySelector('.s-engine').innerText)", 15) and pg.get_by_label("模型檔（.gguf）").input_value() == get("model_path") != "", js(text))
    ok("都有了就不顯示下載", until("document.querySelector('.s-get').hidden"))
    ok("模型準備好：在頁面上說", until("/模型準備好了，可以開始/.test(document.querySelector('.gr-toast').textContent)"), js("document.querySelector('.gr-toast').textContent"))
    c.rest(1200)  # 等超過 SEEN_WAIT_S
    ok("正在看就不跳系統通知", c.pops == [], c.pops)
    c.shot("6_ready")
    name("下一步").click()
    name("開始使用").click()
    ok("到書架，記住了", until("location.pathname === '/' && /我的書架/.test(document.body.innerText)") and get("setup_done") and get("levels") == {"en": "B2", "fr": "A2", "zh-Hant": "B1"} and "fr" in get("languages") and get("sides")["fr"] == ["simple", "zh"] and get("alone")["fr"] == "*", (get("levels"), get("sides"), get("alone")))
    until("document.querySelectorAll('.gr-book').length > 0")
    pg.reload()
    c.rest(600)
    ok("下次不再出現", pg.url == c.base + "/", pg.url)


def program(c):
    pg, js, ok, until = c.pg, c.js, c.ok, c.until
    get = c.app.settings.get
    pg.get_by_role("button", name="設定", exact=True).click()
    c.tab("general")
    pg.wait_for_selector("dialog[open]")
    pg.get_by_role("switch", name="模型準備好時通知").click()
    pg.get_by_role("button", name="頁面全關幾分鐘後結束：增加", exact=True).click()
    c.rest(300)
    ok("通知與自動結束可以改", get("notify_ready") is False and get("idle_quit_min") == 15, [get("notify_ready"), get("idle_quit_min")])
    js("document.querySelector('dialog').scrollTo(0, 400)")
    c.shot("7_program")
    c.app.settings.update({"notify_ready": True})
    c.tab("about")
    pg.get_by_role("button", name="操作說明", exact=True).click()
    ok("設定裡可以再看操作說明", until("document.querySelector('dialog[open] h2')?.textContent === '操作說明'"))
    pg.keyboard.press("Escape")
    ok("看過再關", until("!document.querySelector('dialog')"))


def tips(c):
    pg, js, ok, until = c.pg, c.js, c.ok, c.until
    c.app.settings.update({"key_harder": "h"})
    book = c.add(fx.rich_epub(c.tmp / "rich.epub", unique=True))
    c.open(book)
    ok("第一次開書：出現操作說明", until("document.querySelector('dialog[open] h2')?.textContent === '操作說明'"))
    ok("照使用者的快速鍵寫", "、h" in js("document.querySelector('dialog').innerText"))
    c.shot("8_tips")
    before = js("[T.page(), F.level]")
    pg.keyboard.press("h")
    pg.keyboard.press("ArrowRight")
    c.rest(500)
    ok("說明開著時不翻頁、不換難度", js("[T.page(), F.level]") == before)
    pg.get_by_role("button", name="知道了", exact=True).click()
    ok("關掉、記住了", until("!document.querySelector('dialog')") and c.wait(lambda: c.app.settings.get("tips_seen")))
    c.open(book)
    c.rest(400)
    ok("第二次開書不再出現", not js("!!document.querySelector('dialog')"))
    c.pops.clear()
    c.app.notice.say("測試的通知")
    ok("閱讀頁：上方短訊息", until("document.querySelector('.read-notice').textContent === '測試的通知' && document.querySelector('.read-notice').dataset.off === undefined"))
    c.rest(1200)
    ok("閱讀頁有人看：不跳系統通知", c.pops == [], c.pops)
    js("Object.defineProperty(document, 'hidden', { get: () => true, configurable: true })")
    c.app.notice.say("第二則")
    ok("頁面在背景：跳系統通知", c.wait(lambda: c.pops == ["第二則"]), c.pops)


def run(pw, name, tmp, mutant=None):
    zipped = tmp / "z"
    zipped.mkdir()
    import io
    import zipfile
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        info = zipfile.ZipInfo("llama-server")
        info.external_attr = 0o755 << 16
        f.writestr(info, (HERE / "fake_llama.py").read_bytes())
        f.writestr("fake_story.py", (HERE / "fake_story.py").read_bytes())  # fake_llama.py 要用
    Files.data = {"/l.zip": z.getvalue(), "/m.gguf": b"GGUF" + os.urandom(800_000)}
    files = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Files)
    threading.Thread(target=files.serve_forever, daemon=True).start()
    download.ITEMS[:] = [{"id": i, "label": i, "file": p[1:], "size": len(Files.data[p]), "url": f"http://127.0.0.1:{files.server_port}{p}", "sha256": hashlib.sha256(Files.data[p]).hexdigest()} for i, p in (("llama", "/l.zip"), ("model", "/m.gguf"))]
    download.CHUNK, download.EVERY_S, notice.SEEN_WAIT_S = 20000, 0.1, 1.0
    c = Case(pw, name, tmp, mutant)
    c.pops = []
    c.app.notice.popup = c.pops.append

    def wait(fn, seconds=6):
        end = time.time() + seconds
        while time.time() < end and not fn():
            c.rest(30)
        return fn()
    c.wait = wait
    make = download._server_in

    def runnable(folder):  # Python 的 zipfile 不還原「可執行」，Windows 不需要
        got = make(folder)
        if got:
            (got / "llama-server").chmod(0o755)
        return got
    download._server_in = runnable
    try:
        setup(c)
        program(c)
        tips(c)
        errs = [e for e in c.errs if "Failed to load resource" not in e]
        c.ok("沒有錯誤訊息", not errs, errs[:4])
    except Exception:
        c.shot("stopped")
        raise
    finally:
        download._server_in = make
        c.close()
        files.shutdown()


MUTANTS = [
    ("web/setup.js", "let from = null, last = null, pages = [], use = null,", "let from = null, last = null, pages = [] , use = null,", None),
    ("web/sources.js", "if (first && !values.library_path && list[0]) box.save(list[0]);", "if (false) ;", "自動用找到的書庫"),
    ("web/sources.js", "if (download) paint(download);", "", "下載中：進度"),
    ("web/sources.js", "[...fields, place].forEach((f) => f?.show());", "", "下載好就自己載入、欄位補上"),
    ("web/sources.js", "box.hidden = !busy && (!room.missing.length || nas && !room.left && !!room.files.length);", "box.hidden = false;", "都有了就不顯示下載"),
    ("web/setup.js", "{ ...views, languages", "{ languages", "到書架，記住了"),
    ("web/live.js", "api('POST', `/api/notice/${e.id}/seen`, {}).catch(() => {});", "", "正在看就不跳系統通知"),
    ("web/live.js", "if (document.hidden || !document.hasFocus()) return;", "", "頁面在背景：跳系統通知"),
    ("web/tips.js", "box.node.addEventListener('keydown', (e) => e.stopPropagation());", "", "說明開著時不翻頁、不換難度"),
    ("web/read.js", "{ tips_seen: true }", "{}", "關掉、記住了"),
]


if __name__ == "__main__":
    if tf.SHOTS:
        tf.SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        def once(name, mutant=None):
            with tempfile.TemporaryDirectory() as t:
                try:
                    run(pw, name, pathlib.Path(t), mutant)
                except Exception as e:  # noqa: BLE001 — 一種瀏覽器中斷，其他的照跑
                    check(f"{name} 測試中斷", False, str(e))
        for name in ENGINES:
            begin = time.time()
            once(name)
            print(f"     {name} {time.time() - begin:.0f} 秒", flush=True)
        if "--mutants" in sys.argv and not BAD:
            missed, only = 0, os.environ.get("ONLY", "")
            for m in caught.left([m for m in MUTANTS if not only or any(x in m[1] for x in only.split("|"))]):
                BAD.clear()
                once(ENGINES[0], m)
                hit = any(m[3] in b for b in BAD) if m[3] else not BAD
                caught.mark(m, hit)
                missed += not hit
                print("反證", "抓到" if hit else "沒抓到", m[1][:60], "" if hit else BAD[:3], flush=True)
            BAD[:] = ["反證"] * missed
    print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
    sys.exit(bool(BAD))
