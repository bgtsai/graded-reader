"""選中那一格的玻璃（ui/gr-ui.js 的 rungs）：python3 tests/test_pane.py [瀏覽器…] [--mutants]
只開 ui/ 的元件，不用小程式。看的是畫出來的像素：顏色對不對、有沒有折、什麼時候重畫、上面的字夠不夠清楚。"""
import functools, http.server, io, pathlib, sys, threading
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS, CSS, THEME = 'ui/gr-ui.js', 'ui/gr-ui.css', 'web/theme.js'
MUTANTS = {  # 名稱：（檔案, 原文, 換成, 應該抓到的那一條）
    '什麼都沒壞': (JS, 'const PANE_RIM = 6', 'const PANE_RIM = 6', None),
    '不折': (JS, 'PANE_BEND = 3,', 'PANE_BEND = 0,', '靠近邊緣會折'),
    '往裡折': (JS, 'const push = PANE_BEND *', 'const push = -PANE_BEND *', '靠近邊緣會折'),
    '折太多': (JS, 'PANE_BEND = 3,', 'PANE_BEND = 9,', '三角形落在交界，玻璃裡是一個不是兩個'),
    '內容變了不重畫': (JS, '    bendSoon(node);\n', '', '狀態變了跟著變色'),
    '換深淺不重畫': (THEME, "dispatchEvent(new Event('gr:scheme'));", '', '換深淺跟著變色'),
    '寬度變了不重畫': (JS, '  sized.observe(node);\n', '', '從藏起來變成看得到就有畫'),
    '縮放不重畫': (JS, 'dense = devicePixelRatio; everyPane();', 'dense = devicePixelRatio;', '畫面縮放後照新的細緻度畫'),
    '沒選的也留著': (JS, 'if (!on) pane.remove(); else if (', 'if (on && ', '沒有選中就沒有玻璃'),
    '玻璃擋住按鈕': (CSS, 'overflow:hidden;pointer-events:none}\n.gr-pane>canvas', 'overflow:hidden;pointer-events:none;z-index:9}\n.gr-pane>canvas', '淺色 書架 玻璃上的字夠清楚'),
    '玻璃太透': (CSS, '--gr-pane-fg:#ffffff', '--gr-pane-fg:#9a9a9a', '深色 書架 玻璃上的字夠清楚'),
}
SETUP = """async () => {
  const { el, rungs } = await import('/ui/gr-ui.js'), { followScheme, setShelfScheme } = await import('/web/theme.js');
  document.body.replaceChildren();
  const all = el('div', 'gr'); all.style.cssText = 'display:flex;gap:16px;padding:24px;background:var(--gr-page);width:900px';
  document.body.append(all);
  const NAMES = ['A2', 'B1', 'B2', 'C1'];
  window.t = { clicks: 0, setShelfScheme, list: (on, state = 'busy') => NAMES.map((_, i) => ({ state: i === on ? state : i === 1 ? 'ok' : 'none', n: i === on ? '67%' : '', say: 'x', on: i === on })) };
  followScheme(all); setShelfScheme('light');
  const make = (peek) => { const box = el('div', peek ? 'gr-peek' : ''), tile = el('div', 'gr-tile'), r = rungs(NAMES, 'x', () => t.clicks++); box.style.cssText = 'position:relative;left:0;width:154px;flex:none;animation:none'; tile.append(r.node); if (peek) { const inside = el('div', 'gr-peek-in'); inside.append(tile); box.append(inside); } else box.append(tile); all.append(box); return Object.assign(r, { box }); };
  t.shelf = make(false); t.peek = make(true); t.late = make(false);
  t.late.box.style.display = 'none';
  t.shelf.set(t.list(2), 2.02); t.peek.set(t.list(2), 2.5); t.late.set(t.list(2), 2.5);
  // 玻璃裡某一點的顏色（x、y 是離玻璃左上角多少 px）
  t.at = (r, x, y) => { const c = r.node.querySelector('canvas'); if (!c) return null; const z = c.width / c.clientWidth; return [...c.getContext('2d').getImageData(Math.floor(x * z), Math.floor(y * z), 1, 1).data]; };
  t.band = (r, i) => getComputedStyle(r.node.querySelectorAll('.gr-rung>b')[i]).backgroundColor;
}"""


def run(pw, name, mutant=None):
    bad = []
    def ok(what, good, got=''):
        print(('ok   ' if good else 'FAIL ') + f'{name} {what}' + ('' if good else f'  {got}'), flush=True)
        if not good: bad.append(what)
    class Files(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            path = self.path.split('?')[0].lstrip('/')
            if not mutant or path != mutant[0]: return super().do_GET()
            text = (ROOT / path).read_text(encoding='utf-8')
            assert text.count(mutant[1]) == 1, f'原文對不上：{mutant[1]}'
            body = text.replace(mutant[1], mutant[2]).encode()
            self.send_response(200); self.send_header('Content-Type', 'text/css' if path.endswith('css') else 'text/javascript'); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Files, directory=str(ROOT)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    br = getattr(pw, name).launch()
    pg = br.new_page(viewport={'width': 1000, 'height': 400}, device_scale_factor=2)
    pg.set_default_timeout(4000)
    errors = []
    pg.on('pageerror', lambda e: errors.append(str(e)))
    calm = lambda: pg.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 60))))")
    at = lambda r, x, y: pg.evaluate(f't.at(t.{r}, {x}, {y})')
    band = lambda r, i: [int(float(v)) for v in pg.evaluate(f't.band(t.{r}, {i})')[4:-1].split(',')]
    try:
        pg.goto(f'http://127.0.0.1:{srv.server_port}/ui/preview.html')
        pg.evaluate(SETUP); calm()
        ok('中間照原樣：色帶的顏色跟後面的一樣', at('shelf', 18, 12) == band('shelf', 2) + [255], (at('shelf', 18, 12), band('shelf', 2)))
        # 玻璃最左邊 2 px 後面是兩格中間的空隙；往外折之後看到的是隔壁那一格的色帶
        ok('靠近邊緣會折', at('shelf', .5, 12)[:3] == band('shelf', 1) and at('shelf', .5, 12)[3] > 200, at('shelf', .5, 12))
        row = [pg.evaluate(f't.at(t.shelf, {x / 2}, 4.25)')[3] > 128 for x in range(1, 72)]  # 折太多時玻璃裡的三角形會離開左緣，跟外面那半個變成兩個
        ok('三角形落在交界，玻璃裡是一個不是兩個', any(row[:2]) and sum(1 for a, b in zip([False] + row, row) if b and not a) == 1, row)
        ok('在按鈕的正中央點到的是按鈕', pg.evaluate("(() => { const b = t.shelf.node.querySelector('[data-on]'), r = b.getBoundingClientRect(); return document.elementFromPoint(r.x + r.width / 2, r.y + 12).closest('button') === b; })()"))

        def clear(scheme):
            for which, where in (('shelf', '書架'), ('peek', '浮出的卡片')):
                pg.evaluate("document.head.insertAdjacentHTML('beforeend', '<style id=no>.gr-rung[data-on]>span{color:transparent!important}</style>')")
                box = pg.evaluate(f"(() => {{ const r = t.{which}.node.querySelector('.gr-pane').getBoundingClientRect(); return {{ x: r.x + 3, y: r.y + 15, width: r.width - 6, height: r.height - 19 }}; }})()")
                shot = Image.open(io.BytesIO(pg.screenshot(clip=box))).convert('RGB')
                fg = [int(v) for v in pg.evaluate(f"(document.querySelector('#no').remove(), getComputedStyle(t.{which}.node.querySelector('[data-on]')).color)")[4:-1].split(',')]
                shown = Image.open(io.BytesIO(pg.screenshot(clip=box))).convert('RGB')
                light = lambda c: sum(k * ((v / 255 / 12.92) if v / 255 <= .03928 else ((v / 255 + .055) / 1.055) ** 2.4) for k, v in zip((.2126, .7152, .0722), c))
                ratio = min((max(light(c), light(fg)) + .05) / (min(light(c), light(fg)) + .05) for _, c in shot.getcolors(1 << 20))
                inked = max(abs(a - b) for a, b in zip(shot.tobytes(), shown.tobytes()))
                ok(f'{scheme} {where} 玻璃上的字夠清楚', ratio >= 7 and inked > 90, (round(ratio, 2), inked))
        clear('淺色')
        pg.evaluate("t.shelf.set(t.list(2, 'ok'), 2.02)"); calm()
        ok('狀態變了跟著變色', at('shelf', 18, 12)[:3] == band('shelf', 2) == band('shelf', 1), at('shelf', 18, 12))
        pg.evaluate("t.shelf.set(t.list(0), .5)"); calm()
        ok('換一格，玻璃跟著過去', pg.evaluate("t.shelf.node.querySelectorAll('.gr-pane').length === 1 && !!t.shelf.node.querySelector('.gr-rung[data-on]>.gr-pane')") and at('shelf', 18, 12)[:3] == band('shelf', 0), at('shelf', 18, 12))
        pg.evaluate("t.late.box.style.display = ''"); calm()
        ok('從藏起來變成看得到就有畫', at('late', 18, 12)[:3] == band('late', 2), at('late', 18, 12))
        pg.evaluate("t.late.box.style.width = '234px'"); calm()
        ok('變寬之後照新的寬度畫', pg.evaluate("(() => { const c = t.late.node.querySelector('canvas'); return Math.abs(c.width - c.getBoundingClientRect().width * devicePixelRatio) <= 1; })()") and at('late', 50, 12)[:3] == band('late', 2), at('late', 50, 12))
        was = band('shelf', 0)
        pg.evaluate("t.setShelfScheme('dark')"); calm()
        ok('換深淺跟著變色', was != band('shelf', 0) and at('shelf', 18, 12)[:3] == band('shelf', 0), (at('shelf', 18, 12), band('shelf', 0)))
        clear('深色')
        b = pg.locator('.gr-rung[data-on]').first.bounding_box()
        pg.mouse.move(b['x'] + 16, b['y'] + 10); pg.mouse.down()
        pg.evaluate("new Promise((r) => { let k = 0; const id = setInterval(() => { t.shelf.set(t.list(0, k % 2 ? 'ok' : 'busy'), .5); if (++k > 20) { clearInterval(id); r(); } }, 15); })")
        pg.mouse.up()
        ok('按著的時候內容一直變，照樣按得到', pg.evaluate('t.clicks') == 1, pg.evaluate('t.clicks'))
        # 縮放：瀏覽器的縮放在這裡做不出來，換掉 devicePixelRatio 再發 resize
        pg.evaluate("(Object.defineProperty(window, 'devicePixelRatio', { value: 3, configurable: true }), dispatchEvent(new Event('resize')))"); calm()
        ok('畫面縮放後照新的細緻度畫', pg.evaluate("(() => { const c = t.shelf.node.querySelector('canvas'); return Math.abs(c.width / c.clientWidth - 3) < .1; })()"))
        pg.evaluate("t.shelf.set(t.list(-1), null)"); calm()
        ok('沒有選中就沒有玻璃', pg.evaluate("!t.shelf.node.querySelector('.gr-pane')"))
        ok('沒有程式錯誤', not errors, errors)
    except Exception as e:
        ok('跑到最後', False, str(e).split('\n')[0])
    br.close(); srv.shutdown()
    return bad


args = [a for a in sys.argv[1:] if not a.startswith('--')]
with sync_playwright() as pw:
    if '--mutants' in sys.argv:
        missed = []
        for name, (path, old, new, want) in MUTANTS.items():
            print(f'— {name}', flush=True)
            got = run(pw, (args or ['firefox'])[0], (path, old, new))
            if (want is None and got) or (want is not None and want not in got): missed.append(name)
        print('反證全部抓到' if not missed else f'沒抓到：{missed}')
        sys.exit(bool(missed))
    bad = [b for n in args or ['chromium', 'firefox', 'webkit'] for b in run(pw, n)]
print('全部通過' if not bad else f'{len(bad)} 項沒過：{bad}')
sys.exit(bool(bad))
