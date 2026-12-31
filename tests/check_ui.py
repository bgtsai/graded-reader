"""設計系統檢查：python3 tests/check_ui.py [截圖資料夾]。只改樣式（gr-ui.css）時跑這一支、看展示頁的截圖就好，不用重跑功能測試。
展示頁（ui/preview.html）：每一條樣式都有東西用到、用跟真的頁面同一份規則（look_rules.py）看過，中文、最寬的字、假的長字 × 深淺。靜態：色碼只准在 token 區。畫面：格線、間距、對比、光圈、焦點、減少動態。"""
import functools, http.server, json, pathlib, re, sys, threading
from playwright.sync_api import sync_playwright

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1]), str(pathlib.Path(__file__).parent)]
from check_strings import longer, widest  # noqa: E402
from look_rules import BARE, FREE, LOOK  # noqa: E402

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


# gr-ui.css 每一條樣式在展示頁都要有東西用到（:hover、焦點這類要動手才有的，看拿掉之後的）。回傳沒有用到的
UNUSED = """() => {
 const out = [], bare = (s) => s.replace(/::?(?:hover|active|focus-visible|focus-within|focus|before|after|placeholder|backdrop|-webkit-[\\w-]+|-moz-[\\w-]+)/g, '').replace(/:not\\(\\)/g, '').trim();
 const split = (s) => { const r = []; let d = 0, at = 0; for (let i = 0; i < s.length; i++) { if ('(['.includes(s[i])) d++; else if (')]'.includes(s[i])) d--; else if (s[i] === ',' && !d) { r.push(s.slice(at, i)); at = i + 1; } } return [...r, s.slice(at)]; };
 const see = (list) => { for (const r of list) { if (r.selectorText) for (const one of split(r.selectorText)) { let q = bare(one); if (/[>+~\\s]$/.test(q) || !q) q += '*'; let hit = false; try { hit = !!document.querySelector(q); } catch (e) { hit = false; } if (!hit) out.push(one.trim()); } if (r.cssRules?.length && !r.selectorText) see(r.cssRules); } };
 for (const s of document.styleSheets) if (s.href?.endsWith('gr-ui.css')) see(s.cssRules);
 return [...new Set(out)]; }"""
# 展示頁不會有的，每一條寫理由
NOT_SHOWN = {
    ".gr-plain": "沒有 <dialog> 的舊 iPad 才有，跟對話框同一個樣子", ".gr-shade": "同上，自己墊的那一層暗的",
    "cwfm-hide-": "目錄收起某一種書籤：藏起來的，沒有樣子可看", "cwfm-search-hide-": "搜尋只看一種：同上", ".gr-found > div:empty": "空的就藏起來",
    "[data-wide]": "", "html:not([data-wide])": "",  # 兩種語言各跑一次，合起來看
}
# 這幾條量的是「放在頁面上」的位置，展示頁把固定在視窗上的東西直接排進頁面，量了沒有意義；真的頁面照量
NOT_HERE = ("沒有對齊", "上下錯開", "選項裡面沒對齊", "並排的不一樣高", "不在書架的格線上", "浮出的卡片", "箭頭沒有指著封面", "下緣被蓋住", "上緣被蓋住", "拉霸和數字框", "兩個按鈕太近", "右緣沒對齊", "同一組字數", "並排的沒對齊")

def showcase(pw):
    """展示頁：每種元件 × 狀態 × 深淺 × 中文與最寬的字，用跟真的頁面同一份規則看。只改樣式時看這一頁就好。"""
    left, wide = None, widest()
    br = pw.chromium.launch()
    words = {k: v for k, v in json.loads((ROOT / "packs/en/ui.json").read_text(encoding="utf-8")).items()}
    for lang, how in (("中文", None), ("widest", wide), ("long", longer)):
        for theme in ("light", "dark"):
            pg = br.new_page(viewport={"width": 1280, "height": 900}, has_touch=True)
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            if how:
                pg.add_init_script("window.grText = " + json.dumps({"lang": "eo" if how is longer else "la", "words": {k: how(k) for k in words}}, ensure_ascii=False))
            pg.goto(base + ("?dark" if theme == "dark" else "?light"))
            pg.wait_for_function("window.__ready", timeout=15000)
            pg.wait_for_timeout(300)
            name = f"展示頁（{lang}、{theme}）"
            check(f"{name}沒有程式錯誤", not errs, errs)
            un = set(pg.evaluate(UNUSED))
            pg.evaluate("__ring.set('ok')")
            un &= set(pg.evaluate(UNUSED))
            left = un if left is None else left & un
            if not how and theme == "light":   # 反證：設計系統多一條、展示頁沒有的，要抓得到
                pg.evaluate("[...document.styleSheets].find((s) => s.href?.endsWith('gr-ui.css')).insertRule('.gr .gr-nobody[data-x]{color:red}')")
                check("反證 抓到 展示頁沒有的樣式", ".gr .gr-nobody[data-x]" in pg.evaluate(UNUSED))
            got = [x for x in pg.evaluate(LOOK, [FREE, BARE, True]) if not x.startswith(NOT_HERE)]
            if how is longer:
                got += pg.evaluate("() => [...document.querySelectorAll('#app *')].filter((e) => !e.closest('[data-user],h1,.gr-ruler') && [...e.childNodes].some((n) => n.nodeType === 3 && /[\\u3400-\\u9fff]/.test(n.data))).map((e) => `還有中文：${e.className} ${e.textContent.slice(0, 20)}`)")
            check(f"{name}每一格都好好的", not got, got)
            if OUT:
                OUT.mkdir(parents=True, exist_ok=True)
                pg.screenshot(path=str(OUT / f"展示_{lang}_{theme}.png"), full_page=True)
            pg.close()
    br.close()
    left = sorted(x for x in left if not any(k in x for k, why in NOT_SHOWN.items() if why))
    check("設計系統的每一條樣式，展示頁都有", not left, left)

with sync_playwright() as pw:
    br = pw.chromium.launch()
    for theme in ('light', 'dark'):
        pg = br.new_page(viewport={'width': 1200, 'height': 900})
        errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.goto(base + ('?dark' if theme == 'dark' else '?light'))
        pg.wait_for_function('window.__ready')
        check(f'{theme} 沒有程式錯誤', not errs, errs)
        ws = pg.eval_on_selector_all('.p-row>.gr-btn:not(.gr-btn2),.p-row>.gr-pill', 'es=>es.map(e=>e.getBoundingClientRect().width+"x"+e.getBoundingClientRect().height)')
        check(f'{theme} 按鈕與標籤同尺寸 73x28', set(ws) == {'73x28'}, set(ws))
        half = pg.evaluate("()=>[...document.querySelectorAll('.p-row>button,.p-row>.gr-seg>button,.p-row .gr-dot,.gr-panel')].filter(e=>{const r=e.getBoundingClientRect(),o=e.closest('.p-one').getBoundingClientRect();return [r.x-o.x,r.y-o.y,r.width,r.height].some(v=>Math.abs(v-Math.round(v))>.01)}).map(e=>e.className+e.textContent.slice(0,8)+JSON.stringify(e.getBoundingClientRect()))")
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
with sync_playwright() as pw:
    showcase(pw)
print('全部通過' if not bad else f'{len(bad)} 項沒過')
sys.exit(bool(bad))
