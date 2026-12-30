"""設計系統檢查：python3 tests/check_ui.py [截圖資料夾]
靜態：色碼只准在 token 區。畫面：格線、間距、對比、光圈、焦點、減少動態。"""
import functools, http.server, pathlib, re, sys, threading
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
bad = []
def check(name, ok, got=''):
    print(('ok   ' if ok else 'FAIL ') + name + ('' if ok else f'  {got}'))
    if not ok: bad.append(name)

css = (ROOT / 'ui/gr-ui.css').read_text(encoding='utf-8')
after = css.split('token：結束')[1]
colors = [c for c in re.findall(r'#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)', after) if c != '#fff']  # #fff＝遮罩，不是顏色
check('色碼只在 token 區', not colors, colors)
used, defined = set(re.findall(r'var\((--gr-[\w-]+)\)', css)), set(re.findall(r'(--gr-[\w-]+):', css))
# 有備援值的（var(--gr-en-size,…)）是頁面執行時才給的
check('引用的 token 都有定義', used <= defined, used - defined)

JS_CONTRAST = """() => {
 const cv=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
 const over=(...cs)=>{cv.clearRect(0,0,1,1);for(const c of cs){cv.fillStyle=c;cv.fillRect(0,0,1,1)}return [...cv.getImageData(0,0,1,1).data]};
 const lum=c=>{const f=c.slice(0,3).map(v=>{v/=255;return v<=.03928?v/12.92:((v+.055)/1.055)**2.4});return .2126*f[0]+.7152*f[1]+.0722*f[2]};
 const cr=(a,b)=>{const x=lum(a),y=lum(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05)};
 const s=getComputedStyle(document.querySelector('.gr')),v=n=>s.getPropertyValue(n).trim(),o={};
 for(const n of ['fg','dim','warn','bad','ok','busy','accent'])for(const b of ['bg','page'])o[n+'/'+b]=cr(over(v('--gr-'+b),v('--gr-'+n)),over(v('--gr-'+b)));
 for(const n of ['fg'])o['fg lift '+n]=cr(over(v('--gr-bg'),v('--gr-lift-'+n)),over(v('--gr-bg'),v('--gr-lift')));
 o['fg/raise']=cr(over(v('--gr-bg'),v('--gr-raise'),v('--gr-fg')),over(v('--gr-bg'),v('--gr-raise')));return o}"""

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(ROOT)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{srv.server_port}/ui/preview.html'

with sync_playwright() as pw:
    br = pw.chromium.launch()
    for theme in ('light', 'dark'):
        pg = br.new_page(viewport={'width': 1200, 'height': 900})
        errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.goto(base + ('?dark' if theme == 'dark' else '?light'))
        pg.wait_for_selector('.gr-ring[data-state=busy]')
        check(f'{theme} 沒有程式錯誤', not errs, errs)
        ws = pg.eval_on_selector_all('.gr-btn:not(.gr-btn2,.gr-picks>*),.gr-pill', 'es=>es.map(e=>e.getBoundingClientRect().width+"x"+e.getBoundingClientRect().height)')
        check(f'{theme} 按鈕與標籤同尺寸 73x28', set(ws) == {'73x28'}, set(ws))
        half = pg.evaluate("()=>[...document.querySelectorAll('.gr button:not(.gr-fold,.gr-node,.gr-leaf),.gr-dot,.gr-panel')].filter(e=>{const r=e.getBoundingClientRect();return r.x%1||r.y%1||r.width%1||r.height%1}).map(e=>e.className+e.textContent.slice(0,8)+JSON.stringify(e.getBoundingClientRect()))")
        check(f'{theme} 沒有半像素', not half, half[:4])
        inner = pg.evaluate("()=>{const p=document.querySelector('.gr-panel'),s=getComputedStyle(p);return p.clientWidth-parseFloat(s.paddingLeft)*2}")
        check(f'{theme} 面板內容 316', inner == 316, inner)
        shape = pg.evaluate("()=>{const g=(q)=>[...document.querySelectorAll(q)].map(e=>getComputedStyle(e).cornerTopLeftShape);return [[...new Set(g('.gr-btn,.gr-panel,.gr-seg,.gr-seg>button,.gr-step,.gr-box,.gr-cover'))],[...new Set(g('.gr-dot,.gr-sw,.gr-sw>span,.gr-level>i'))]]}")
        check(f'{theme} 連續圓角，全圓的除外', shape in ([['squircle'], ['round']], [['superellipse(2)'], ['superellipse(1)']], [['superellipse(2)'], ['round']]), shape)
        seg = pg.evaluate("()=>{const g=e=>{const s=getComputedStyle(e);return s.backgroundColor+s.boxShadow};return g(document.querySelector('.gr-seg>[aria-pressed=true]'))===g(document.querySelector('.gr-btn'))}")
        check(f'{theme} 選中格跟按鈕同一種浮起', seg)
        for k, v in pg.evaluate(JS_CONTRAST).items():
            need = 7 if k.startswith('fg') and k != 'fg lift ok' else 4.5
            check(f'{theme} 對比 {k} ≥ {need}', v >= need, round(v, 2))
        hit = pg.evaluate("()=>document.elementFromPoint(600,1)?.closest('.gr-ring')===null")
        check(f'{theme} 光圈不擋點擊', hit)
        if OUT:
            OUT.mkdir(parents=True, exist_ok=True)
            pg.wait_for_timeout(600)
            pg.screenshot(path=str(OUT / f'{theme}.png'))
            pg.evaluate("__ring.set('ok')"); pg.wait_for_timeout(500)
            pg.screenshot(path=str(OUT / f'{theme}_ok.png'))
        pg.close()
    ctx = br.new_context(reduced_motion='reduce'); pg = ctx.new_page(); pg.goto(base)
    pg.wait_for_selector('.gr-ring')
    check('減少動態：流動光關掉', pg.evaluate("getComputedStyle(document.querySelector('.gr-ring-g')).display") == 'none')
    br.close()
print('全部通過' if not bad else f'{len(bad)} 項沒過')
sys.exit(bool(bad))
