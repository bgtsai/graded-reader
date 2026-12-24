"""真的瀏覽器：自己的頁面能用 API、別的網站不能。python3 tests/test_browser_guard.py [引擎…]"""
import functools
import http.server
import pathlib
import sys
import tempfile
import threading

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright  # noqa: E402

from graded_reader import server as srv  # noqa: E402

BAD = []


def check(name, ok, got=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {got!r}"))
    if not ok:
        BAD.append(name)


TRY = """async (base) => {
  const out = {};
  const t = async (k, f) => { try { out[k] = await f() } catch (e) { out[k] = 'blocked' } };
  await t('get', async () => (await fetch(base + '/api/settings')).status);
  await t('nocors', async () => { await fetch(base + '/api/settings/reset', {method: 'POST', mode: 'no-cors', body: '{"keys":["level"]}'}); return 'sent' });
  await t('put', async () => (await fetch(base + '/api/settings', {method: 'PUT', body: '{"level":"C1"}'})).status);
  out.script = await new Promise(r => { const s = document.createElement('script'); s.src = base + '/api/settings'; s.onload = () => r('loaded'); s.onerror = () => r('blocked'); document.head.append(s) });
  return out }"""

with tempfile.TemporaryDirectory() as t, sync_playwright() as pw:
    app = srv.App(pathlib.Path(t) / "data")
    app.settings.update({"setup_done": True})
    server = srv.make_server(app)
    srv.serve_in_background(server)
    me = f"http://127.0.0.1:{server.server_port}"

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT / "ui")))
    threading.Thread(target=other.serve_forever, daemon=True).start()
    for name in sys.argv[1:] or ["firefox", "chromium", "webkit"]:
        br = getattr(pw, name).launch()
        app.settings.update({"levels": {"en": "B2"}})
        pg = br.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(me + "/ui/preview.html")
        pg.wait_for_selector(".gr-ring[data-state=busy]", state="attached", timeout=8000)
        check(f"{name} 元件頁載得進來（js 型別對）", not errs, errs)
        got = pg.evaluate("async()=>[(await fetch('/api/settings')).status,(await fetch('/api/settings',{method:'PUT',body:'{\"mark_seconds\":5}'})).status,(await (await fetch('/api/dict?w=misfortunes')).json()).entries[0].word]")
        check(f"{name} 自己的頁面能用", got == [200, 200, "misfortune"], got)
        for host in ("127.0.0.1", "localhost"):
            app.settings.update({"levels": {"en": "B2"}})
            pg.goto(f"http://{host}:{other.server_port}/preview.html")
            got = pg.evaluate(TRY, me)
            check(f"{name} 別的網站（{host}）讀不到也改不動", got["get"] == got["put"] == got["script"] == "blocked" and app.settings.get("levels").get("en", "B1") == "B2", (got, app.settings.get("levels").get("en", "B1")))
        br.close()
    server.shutdown()
    app.close()
print("全部通過" if not BAD else f"{len(BAD)} 項沒過")
sys.exit(bool(BAD))
