// 舊 iPad：用舊版 WebKit 把每一頁實際開一遍。平常的檢查不跑，改了 web/ 的寫法、發新版之前跑。
// Playwright 1.16 附的 WebKit（15.4 前身）沒有 <dialog>、class static 區塊、正規表示式往回看；
// 它還有的 .at、findLast、structuredClone、hasOwn 在這裡先拿掉，才跟 iOS 15.3 一樣。
// 準備：npm i playwright-core@1.16.3 esbuild；npx playwright-core install webkit；build/make_old.py <esbuild>。
//   那一版要 Ubuntu 20.04 的 libsoup2.4、libicu66、libwebp6，新系統要另外抓來放進它的 minibrowser-wpe/lib。
// 用法：python3 tests/old_webkit.py（會開伺服器再叫這支）
const { webkit } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const [url, key, book, cap, shots] = process.argv.slice(2);
let bad = 0;
const check = (name, ok, got = '') => { console.log(ok ? 'ok  ' : 'FAIL', name, ok ? '' : JSON.stringify(got)); if (!ok) bad += 1; };
const cut = () => {
  for (const p of [Array.prototype, Object.getPrototypeOf(Int8Array.prototype), String.prototype]) for (const n of ['at', 'findLast', 'findLastIndex']) delete p[n];
  delete window.structuredClone; delete Object.hasOwn; delete crypto.randomUUID; delete window.BroadcastChannel;
  // 全螢幕只留 webkit 前綴的，而且不真的切換
  for (const n of ['exitFullscreen', 'fullscreenElement', 'fullscreenEnabled']) delete Document.prototype[n];
  delete Element.prototype.requestFullscreen;
  let on = null;
  const set = (e) => { on = e; document.dispatchEvent(new Event('webkitfullscreenchange')); };
  Object.defineProperty(document, 'webkitFullscreenElement', { get: () => on, configurable: true });
  Object.defineProperty(document, 'webkitFullscreenEnabled', { value: true, configurable: true });
  Object.defineProperty(document, 'webkitExitFullscreen', { value: () => set(null), configurable: true });
  Object.defineProperty(Element.prototype, 'webkitRequestFullscreen', { value() { set(this); }, configurable: true });
};
(async () => {
  const b = await webkit.launch();
  const ctx = await b.newContext({ viewport: { width: 1080, height: 810 }, hasTouch: true, userAgent: 'Mozilla/5.0 (iPad; CPU OS 15_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/15.3 Mobile/15E148 Safari/604.1' });
  await ctx.addInitScript(cut);
  const p = await ctx.newPage(), errs = [], wait = (ms) => p.waitForTimeout(ms);
  p.setDefaultTimeout(15000);
  p.on('pageerror', (e) => errs.push(String(e)));
  p.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()); });
  const shot = (n) => shots && p.screenshot({ path: `${shots}/old_${n}.png` });
  try {
    await p.goto(`${url}pair`);
    check('真的缺那些功能', await p.evaluate(() => window.grOld && !('HTMLDialogElement' in window)), await p.evaluate(() => [window.grOld, 'HTMLDialogElement' in window]));
    check('補上的功能', await p.evaluate(async () => {
      const hex = (x) => [...new Uint8Array(x)].map((n) => n.toString(16).padStart(2, '0')).join(''), te = new TextEncoder();
      const real = crypto.subtle && Object.getOwnPropertyDescriptor(Crypto.prototype, 'subtle');
      if (real) Object.defineProperty(crypto, 'subtle', { value: undefined, configurable: true });
      const sums = await Promise.all(['', 'abc', 'x'.repeat(55), 'x'.repeat(64)].map((s) => grDigest('SHA-1', te.encode(s))));
      return [hex(sums[0]) === 'da39a3ee5e6b4b0d3255bfef95601890afd80709', hex(sums[1]) === 'a9993e364706816aba3e25717850c26c9cd0d89d', new Set(sums.map(hex)).size === 4,
        /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/.test(crypto.randomUUID()), [1, 2, 3].at(-1) === 3, [1, 2, 3].findLast((x) => x < 3) === 2, structuredClone({ a: [new Map([[1, 2]])] }).a[0].get(1) === 2].every(Boolean);
    }));
    check('全螢幕：前綴版接得上', await p.evaluate(async () => {
      let n = 0;
      document.addEventListener('fullscreenchange', () => { n += 1; });
      await document.documentElement.requestFullscreen();
      const on = document.fullscreenElement === document.documentElement;
      await document.exitFullscreen();
      return on && document.fullscreenEnabled && !document.fullscreenElement && n === 2;
    }));
    await p.goto('about:blank');
    await p.goto(`${url}pair#${key}`);
    await p.waitForSelector('.gr-book');
    check('掃 QR 配對、看得到書架', true);
    await shot('1_shelf');
    // 全部書籍：加號加到書架、記號變打勾；垃圾桶移到回收桶、從對話框還原；原文大概哪一級自己補上
    const mine = () => p.evaluate(() => document.querySelectorAll('.gr-book[data-book]').length), until = (f, a) => p.waitForFunction(f, a, { timeout: 15000 }).then(() => true, () => false);
    const add = await p.waitForSelector('.gr-book[data-row] .gr-pick-add').catch(() => null);
    if (add) { await add.scrollIntoViewIfNeeded(); await add.tap(); }
    check('加號：加到書架、變成打勾', !!add && await until(() => document.querySelectorAll('.gr-book[data-book]').length === 3 && document.querySelector('.gr-book[data-row] .gr-pick-in')), await mine());
    check('原文大概哪一級：每本都有', await until(() => { const a = [...document.querySelectorAll('.gr-book .s-grade')]; return a.length >= 4 && a.every((x) => /原文約/.test(x.querySelector('.gr-scale')?.getAttribute('aria-label'))); }), await p.evaluate(() => [...document.querySelectorAll('.gr-book .s-grade')].map((x) => x.innerHTML)));
    await shot('1_all');
    await p.evaluate(() => scrollTo(0, 0));
    await p.tap(`.gr-book[data-book="${cap}"] .gr-pick-out`);
    check('垃圾桶：移到回收桶、有復原', await until(() => document.querySelectorAll('.gr-book[data-book]').length === 2 && /已移到回收桶/.test(document.body.innerText)), await mine());
    await p.tap('button:has-text("回收桶")');
    await p.waitForSelector('.gr-dialog [aria-label^="復原"]');
    await wait(300);
    await shot('1_bin');
    await p.tap('.gr-dialog [aria-label^="復原"]');
    check('回收桶：還原', await until((n) => document.querySelector(`.gr-book[data-book="${n}"]`) && /回收桶是空的/.test(document.querySelector('.gr-dialog').innerText), cap), await mine());
    await p.click('.gr-dialog [aria-label="關閉"]');
    await p.click('button:has-text("設定") >> nth=-1');
    await p.waitForSelector('.gr-dialog');
    await wait(300);
    const box = await p.evaluate(() => { const r = document.querySelector('.gr-dialog').getBoundingClientRect(); return [r.left, innerWidth - r.right, r.top, innerHeight - r.bottom]; });
    check('沒有 <dialog> 也能開對話框，在正中間', Math.abs(box[0] - box[1]) < 2 && Math.abs(box[2] - box[3]) < 2 && box[2] > 0, box);
    await shot('2_dialog');
    await p.click('.gr-dialog [aria-label="關閉"]');
    check('對話框關得掉', await p.evaluate(() => !document.querySelector('.gr-dialog, .gr-shade') && !document.documentElement.style.overflow));
    await p.goto(`${url}read/${book}`);
    await p.waitForFunction('window.__gr?.flow?.ch?.paras');
    await wait(1500);
    if (await p.$('.gr-dialog')) { await shot('3_tips'); await p.click('.gr-dialog [aria-label="關閉"]'); }
    check('打開書、換成改寫', await p.waitForFunction(() => document.body && __gr.flow.pages[0].some((i) => __gr.flow.shown.get(__gr.flow.ch.els[i])), null, { timeout: 8000 }).then(() => true, () => false));
    await shot('4_read');
    check('背景把每一章都排過，尺畫得出來', await p.waitForFunction(() => __gr.counter.ready && !__gr.counter.off && document.querySelectorAll('.gr-ruler>svg text').length > 1 && +document.querySelector('.gr-ruler-now').textContent >= 1, null, { timeout: 20000 }).then(() => true, () => false), await p.evaluate(() => [__gr.counter.ready, __gr.counter.off, document.querySelector('.gr-ruler-at')?.textContent, document.querySelectorAll('.gr-ruler>svg text').length]));
    const first = await p.evaluate(() => __gr.flow.pages[0].join());
    await p.touchscreen.tap(1050, 400);
    await wait(900);
    check('點右邊翻頁', (await p.evaluate(() => __gr.flow.pages[0].join())) !== first, first);
    const spot = await p.evaluate(() => {
      const c = __gr.flow.renderer.getContents()[0], f = c.doc.defaultView.frameElement.getBoundingClientRect(), w = c.doc.createTreeWalker(c.doc.body, 4);
      for (let n = w.nextNode(); n; n = w.nextNode()) for (const m of n.data.matchAll(/\b[a-z]{5,9}\b/g)) {
        const r = c.doc.createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length); const q = r.getClientRects()[0];
        if (q && q.width && q.left + f.left > 250 && q.right + f.left < 830 && q.top + f.top > 80 && q.bottom + f.top < 700) return [q.left + f.left + q.width / 2, q.top + f.top + q.height / 2, m[0]];
      }
      return null;
    });
    if (spot) {
      await p.touchscreen.tap(spot[0], spot[1]);
      check(`點單字出卡片（${spot[2]}）`, await p.waitForFunction((w) => { const c = document.querySelector('.read-card'); return !c.hidden && c.innerText.includes(w); }, spot[2], { timeout: 4000 }).then(() => true, () => false), await p.evaluate(() => document.querySelector('.read-card').innerText));
      await wait(700);
      await shot('5_card');
    } else check('這一頁找得到可以點的字', false);
    const slanted = () => p.waitForFunction(() => { const d = __gr.flow.ch.doc; return [...d.querySelectorAll('gr-p gr-f')].some((e) => d.defaultView.getComputedStyle(e).fontStyle === 'italic'); }, null, { timeout: 8000 }).then(() => true, () => false);
    check('內建的英文字型：正的、斜的都載得進來', await p.waitForFunction(() => { const f = [...__gr.flow.ch.doc.fonts].filter((x) => /Source Serif 4/.test(x.family) && x.status === 'loaded').map((x) => x.style); return f.includes('normal') && f.includes('italic'); }, null, { timeout: 8000 }).then(() => true, () => false), await p.evaluate(() => [...__gr.flow.ch.doc.fonts].map((x) => [x.family, x.style, x.weight, x.status])));
    check('改寫有斜體', await slanted(), await p.evaluate(() => [__gr.flow.mode, __gr.flow.ch.doc.querySelectorAll('gr-p').length, __gr.flow.ch.doc.querySelector('gr-p')?.innerHTML.slice(0, 300)]));
    await p.evaluate(() => __gr.flow.setMode?.('compare'));
    await wait(1500);
    await shot('6_compare');
    // 設定面板：分類、改中文那一組馬上看得到
    await p.evaluate(() => { __gr.flow.setSides('original', 'zh'); document.querySelector('.cwfm-toolbar-top button:is([title="設定"],[aria-label="設定"],[title="Settings"],[aria-label="Settings"])').click(); });
    await p.waitForFunction(() => __gr.flow.waiting('zh') || !__gr.flow.pending('zh').length).catch(() => {});
    await p.evaluate(() => __gr.flow.replace(null)); // 剛翻好的要點一下才換
    await wait(500);
    check('設定面板：停在對照', await p.evaluate(() => document.querySelectorAll('.gr-side .gr-sides-item').length === 10 && __gr.panel.now[0] === 'compare'));
    await p.evaluate(() => { __gr.panel.pick(['compare', 'zh']); const i = document.querySelector('[data-setting=fontSize] [role=spinbutton]'); i.value = '120'; i.dispatchEvent(new Event('change')); });
    await wait(900);
    const sized = await p.evaluate(() => { const d = __gr.flow.cmp.doc, s = (q) => { const e = d.querySelector(q), x = e && d.defaultView.getComputedStyle(e); return x && [parseFloat(x.fontSize), parseFloat(x.lineHeight) / parseFloat(x.fontSize)]; }; return [s('p.gr-zh gr-p'), s('gr-cell[data-side=original] p')]; });
    check('設定面板：中文、英文各用各的', sized[0] && Math.abs(sized[0][0] - 19.2) < 0.2 && Math.abs(sized[0][1] - 1.8) < 0.02 && Math.abs(sized[1][1] - 1.5) < 0.02 && sized[1][0] > 25, sized);
    check('內建的中文字型載得進來', await p.waitForFunction(() => { const d = __gr.flow.cmp.doc, f = d.defaultView.getComputedStyle(d.querySelector('p.gr-zh gr-p')).fontFamily; return /霞鶩文楷/.test(f) && [...d.fonts].some((x) => /霞鶩文楷/.test(x.family) && x.status === 'loaded'); }, null, { timeout: 8000 }).then(() => true, () => false), await p.evaluate(() => [...__gr.flow.cmp.doc.fonts].map((x) => [x.family, x.status])));
    await shot('6_panel');
    // 首字放大的書（Klara and the Sun 的寫法）：對照模式的頁首不能切到那個字
    await p.goto(`${url}read/${cap}`);
    await p.waitForFunction('window.__gr?.flow?.ch?.paras');
    await p.evaluate(() => __gr.flow.setMode?.('compare'));
    await wait(1800);
    for (const [size, height] of [[100, 810], [180, 690], [290, 690]]) {
    await p.setViewportSize({ width: 1080, height });
    await p.evaluate((n) => { for (const t of Object.values(__cwfm.settings.grType)) t.lineSpacing = 1.5; __gr.flow.view.renderer.setStyles(`html{font-size:${n}%!important}p,li,div{line-height:1.5!important}`); document.dispatchEvent(new CustomEvent('cwfm:gm-set', { detail: { key: 'cwfm-settings', value: __cwfm.settings } })); }, size);
    await wait(700);
    const cells = await p.evaluate(() => { const f = document.querySelector('.read-compare'), o = f.getBoundingClientRect(); return [...f.contentDocument.querySelector('gr-row').children].map((x) => ({ x: o.left + x.getBoundingClientRect().left, y: o.top + __gr.flow.cmp.top - 12, h: x.querySelector('gr-big')?.getBoundingClientRect().height ?? 0 })); });
    for (const c of cells) {
      const png = (await p.screenshot({ clip: { x: c.x, y: c.y, width: 55 * size / 100, height: 18 + (c.h || 100) } })).toString('base64');
      const ink = await p.evaluate(async (src) => {
        const i = new Image(); i.src = `data:image/png;base64,${src}`; await i.decode();
        const v = document.createElement('canvas'); v.width = i.width; v.height = i.height;
        const g = v.getContext('2d'); g.drawImage(i, 0, 0);
        const d = g.getImageData(0, 0, i.width, i.height).data, out = [];
        for (let y = 0; y < i.height; y++) for (let x = 0; x < i.width; x++) if (d[(y * i.width + x) * 4] < 90) { out.push(y); break; }
        return out;
      }, png);
      check(`首字放大沒有被頁首切掉（${size}%）`, ink.length && ink[0] >= 6 && ink[ink.length - 1] < c.h + 18 && ink[ink.length - 1] - ink[0] > c.h / 2, [ink[0], ink[ink.length - 1], c.h]);
    }
    await shot(`8_cap_${size}`);
    }
    for (const path of ['words', 'review']) {
      await p.goto(url + path);
      await wait(900);
      check(`/${path} 有內容`, (await p.innerText('body')).length > 20 && !/太舊|沒有載入/.test(await p.innerText('body')), await p.innerText('body'));
      await shot(`7_${path}`);
    }
  } catch (e) { check('測試中斷', false, String(e).slice(0, 600)); await shot('stopped'); }
  const real = errs.filter((e) => !/ResizeObserver|access control|503|calibre/.test(e));
  check('沒有錯誤訊息', !real.length, real.slice(0, 5));
  await b.close();
  process.exit(bad ? 1 : 0);
})();
