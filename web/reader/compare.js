// 對照模式：左右兩頁、同一批句子、每段開頭對齊、不切斷句子。
// 閱讀器只會把一份內容排成多欄，所以另外用一個蓋在書上的框自己排頁；下面那本書保持原文，負責章節、樣式與位置（CFI）。
// 位置一律是 { b 第幾塊, n 第幾句 }；一塊＝一段、一個標題、一張圖或一個表格。
import { tr } from '/ui/text.js';
import { bookText, foreignText } from '../hanzi.js';
import { between, gapOf } from './tongue.js';
import { top as clear } from './bridge.js';
import { BLOCK, offsetIn, paraText, pointAt } from './paras.js';
import { fill, runsOf } from './marks.js';
import { CSS, keepExtras, sentenceAt } from './position.js';
import { type } from './type.js';

export const MIN_WIDTH = 900;
const WHOLE = 'table,pre,figure,math,svg,hr';
const SKIP = /^(script|style|link|meta|template|title)$|^cwfm-(anchor|marker)/i;
const HEADING = /^h[1-6]$/i;
const EDGE_PX = 16;             // 書頁上下至少留這麼多
const SCROLLED_EDGE_PX = 56;    // 捲動模式的書一路排到視窗邊緣，這裡要讓出工具列
const INDENT_SHARE = 0.2;       // 引文、清單的縮排最多佔一欄的這麼多
const MIN_PAGE_WORDS = 80;
const SCROLL_STEP = 0.85;       // 一句比一頁還高時，按翻頁先捲這麼多
const SWIPE_PX = 50;
const BIG = 1.2;                 // 比內文大這麼多倍才算首字放大
const CAP = { latin: 0.74, han: 0.96 }; // 一個字實際有字級的多高（英文大寫、中文），多留一點
const UNIT = 200;                // 量字型時用幾 px，大一點才準
const HAN = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u;

const PAGE_CSS = `html,body{display:block!important;margin:0!important;padding:0!important;border:0!important;width:auto!important;max-width:none!important;height:100%!important;overflow:hidden!important}
gr-page{position:absolute;inset:0;display:block;box-sizing:border-box;overflow:hidden}
gr-page[data-tall]{overflow-y:auto}
gr-row{display:grid;margin-inline:auto;align-items:start}
gr-cell{display:flow-root;min-width:0;overflow-wrap:break-word}
gr-cell[data-side=original]{opacity:var(--gr-original,1)}
gr-page[data-pick=left] gr-cell:last-child,gr-page[data-pick=right] gr-cell:first-child{-webkit-user-select:none;user-select:none}
gr-w{position:absolute;display:block;pointer-events:none;border-radius:4px;background:var(--gr-word)!important;mix-blend-mode:var(--gr-blend)}
gr-page .gr-plain.gr-plain::first-letter{float:none!important;margin:0!important;padding:0!important;font:inherit!important;color:inherit!important;text-transform:inherit!important;letter-spacing:inherit!important}
gr-big{display:block;text-indent:0;white-space:nowrap}
gr-wait{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;text-indent:0;opacity:.55}
gr-cell img,gr-cell svg{max-width:100%!important;max-height:var(--gr-tall)!important;object-fit:contain}`;

const words = (s) => (s.match(/[A-Za-z]+/g)?.length ?? 0) + Math.ceil((s.match(/[\u0e00-\u0eff\u3040-\u30ff\u3400-\u9fff]/g)?.length ?? 0) / 2);
const before = (a, b) => a.b < b.b || (a.b === b.b && a.n < b.n);
const isEl = (n) => n.nodeType === 1;
const imagesIn = (e) => (e.matches('img') ? [e] : [...e.querySelectorAll('img')]);

/** 整章照順序拆成一塊一塊。i＝可以切句的第幾段；其他的（標題、圖、表格、詩）整塊搬。 */
export function blocksOf(doc, els) {
  const out = [], index = new Map(els.map((p, i) => [p, i]));
  const some = (nodes) => nodes.some((n) => n.textContent.trim() || (isEl(n) && (n.matches('img,svg,hr') || n.querySelector('img,svg,hr'))));
  const add = (nodes, i) => {
    const el = nodes.find(isEl) ?? nodes[0];
    if (i === undefined && (!some(nodes) || (isEl(el) && !el.getClientRects().length))) return; // 空的或藏起來的
    out.push({ nodes, el, i, words: words(nodes.map((n) => n.textContent).join(' ')) });
  };
  const walk = (parent) => {
    let loose = []; // 沒有包在段落裡、直接放在外框裡的字
    const flush = () => { if (loose.length) add(loose); loose = []; };
    for (const c of parent.childNodes) {
      if (isEl(c) ? SKIP.test(c.localName) : c.nodeType !== 3 && c.nodeType !== 4) continue;
      if (index.has(c)) { flush(); add([c], index.get(c)); } else if (isEl(c) && (c.matches(WHOLE) || (c.matches(BLOCK) && !c.querySelector(BLOCK)))) { flush(); add([c]); } else if (isEl(c) && c.querySelector(BLOCK)) { flush(); walk(c); } else loose.push(c);
    }
    flush();
  };
  if (index.has(doc.body)) add([doc.body], index.get(doc.body)); else walk(doc.body);
  return out;
}

/** 裡面第一個有字的地方。 */
function firstText(root) {
  const w = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let t = w.nextNode();
  while (t && !t.data.trim()) t = w.nextNode();
  return t;
}

/** 書有沒有把這一段的第一個字放大，兩種寫法都認：樣式的 ::first-letter、用一個標籤包住那個字。
    只讀「書想要多大」，不看瀏覽器排出來的位置：每種瀏覽器對放大的字算出來的行高、位置都不同，補過三次還是會被頁首切掉。 */
function bigLetterOf(el) {
  const view = el.ownerDocument.defaultView, css = (e, pseudo) => view.getComputedStyle(e, pseudo), size = (x) => parseFloat(x.fontSize);
  const own = css(el), t = firstText(el);
  if (!t) return null;
  let from = null, outer = null; // outer＝包住那個字最外面的標籤，浮動與間距寫在它身上
  for (let e = el; e?.parentElement && firstText(e) === t; e = e.parentElement) { const x = css(e, '::first-letter'); if (size(x) > size(css(e)) * BIG) { from = x; break; } }
  if (!from && size(css(t.parentElement)) > size(own) * BIG) {
    for (let e = t.parentElement; e !== el && e.textContent.trim().length <= 3; e = e.parentElement) outer = css(e);
    if (outer) from = css(t.parentElement);
  }
  if (!from) return null;
  const box = outer ?? from, em = (k) => Math.max(0, parseFloat(box[k]) || 0) / size(from);
  return { tag: !!outer, size: size(from) / size(own), line: (parseFloat(own.lineHeight) || size(own) * 1.2) / size(own), float: box.cssFloat, gap: Math.max(0.06, em('marginRight') + em('paddingRight')),
    look: Object.fromEntries(['font-family', 'font-style', 'font-weight', 'text-transform', ...(from.color === own.color ? [] : ['color'])].map((k) => [k, from.getPropertyValue(k)])) };
}

/** 把第一個字換成自己的元件：高度剛好是整數行。這裡先照一般字型估大小，放進頁面後 fitLetter() 再照真的字型量。
    font＝使用者自己選的字型：放大的字也跟著用，不用書替英文首字挑的那一種。 */
function enlarge(root, big, font) {
  let t = firstText(root);
  if (!t) return;
  if (big.tag) { // 書包住那個字的標籤拿掉，不然會放大兩次
    let e = null;
    for (let x = t.parentElement; x && x !== root && x.localName !== 'gr-s' && x.textContent.trim().length <= 3; x = x.parentElement) e = x;
    e?.replaceWith(t);
  }
  const m = /^(\s*)([\p{P}]*[^\s\p{P}])/u.exec(t.data);
  if (!m) return;
  if (m[1]) t = t.splitText(m[1].length);
  t.splitText(m[2].length);
  const box = root.ownerDocument.createElement('gr-big'), cap = HAN.test(m[2]) ? CAP.han : CAP.latin, put = (k, v) => box.style.setProperty(k, v, 'important');
  t.replaceWith(box);
  box.append(t);
  for (const [k, v] of Object.entries(big.look)) if (k !== 'font-family' || !(font || HAN.test(m[2]))) put(k, v);
  if (big.float === 'none') { put('display', 'inline'); put('font-size', `${big.size}em`); put('line-height', '1'); return; } // 只是比較大，沒有讓文字繞著排
  const need = big.size * cap / big.line, lines = need <= 1.2 ? 1 : Math.max(2, Math.round(need)), tall = lines * big.line, size = Math.min(big.size, tall / cap);
  put('float', big.float);
  put('font-size', `${size}em`);
  put('height', `${tall / size}em`);
  put('line-height', `${tall / size}em`);
  put('margin', '0');
  put('padding', `0 ${big.gap}em 0 0`); // 跟後面的字的距離算在裡面，標底色時才會連成一塊
  box.dataset.lines = lines;
}

/** 放大的字：上緣對齊第一行的字頭，底部對齊最後一行的字腳。每種字型上下留的空白差很多（使用者自己裝的中文字型尤其是），
    照固定比例算會凸出頁首被切掉，所以量這個字真正有墨水的範圍。 */
function fitLetter(box) {
  const doc = box.ownerDocument, css = (e) => doc.defaultView.getComputedStyle(e), mine = css(box), body = css(box.parentElement), n = +box.dataset.lines;
  const pen = (doc.grPen ??= doc.createElement('canvas').getContext('2d')), size = parseFloat(body.fontSize), line = parseFloat(body.lineHeight);
  const upper = mine.textTransform === 'uppercase', text = upper ? box.textContent.toUpperCase() : box.textContent, han = HAN.test(text), like = han ? '國' : 'H';
  const ink = (s, t) => { pen.font = `${s.fontStyle} ${s.fontWeight} ${UNIT}px ${s.fontFamily}`; const m = pen.measureText(t); return { up: m.actualBoundingBoxAscent / UNIT, down: m.actualBoundingBoxDescent / UNIT, above: m.fontBoundingBoxAscent / UNIT, below: m.fontBoundingBoxDescent / UNIT }; };
  const a = ink(mine, text), b = ink(body, like), up = han ? a.up : Math.max(a.up, ink(mine, like).up), down = han ? a.down : 0; // 英文的 Q、J 尾巴照樣可以垂下去
  if (!line || !(up + down > 0.2) || !(a.above > 0) || !(b.up > 0)) return; // 量不到（很舊的瀏覽器）就用估的
  const first = (line - (b.above + b.below) * size) / 2 + b.above * size, top = first - b.up * size; // 第一行的基線、字頭
  const foot = first + (n - 1) * line + (han ? b.down * size : 0), big = (foot - top) / (up + down), base = foot - down * big;
  const put = (k, v) => box.style.setProperty(k, `${v}px`, 'important');
  put('font-size', big);
  put('height', n * line);
  put('line-height', Math.max(0, 2 * base + (a.below - a.above) * big)); // 行高怎麼給，基線才會剛好落在 base
  put('padding-right', big * parseFloat(box.style.paddingRight));
}

/** 抄出來的東西：不能帶程式，也不能有重複的 id。圖片先寫好尺寸，不然載好之前量到的高度是錯的，頁界會跑掉。
    from：抄的來源，圖片的順序一樣。 */
function clean(root, from) {
  const sizes = from ?? [];
  [...root.querySelectorAll('img')].forEach((x, k) => {
    const o = sizes[k];
    if (!o?.naturalWidth) return;
    // 書裡排出來多大就多大。只寫 width／height 屬性不夠：Firefox 載入中會照比例撐滿整欄
    const w = o.offsetWidth || o.naturalWidth, h = o.offsetHeight || o.naturalHeight;
    for (const [k, v] of [['width', `${w}px`], ['height', 'auto'], ['aspect-ratio', `${w} / ${h}`]]) x.style.setProperty(k, v, 'important');
  });
  for (const e of [...root.querySelectorAll('*')]) {
    if (SKIP.test(e.localName)) { e.remove(); continue; }
    for (const a of [...e.attributes]) if (a.name === 'id' || /^on/i.test(a.name)) e.removeAttribute(a.name);
  }
  return root;
}

export class Compare {
  constructor(flow) {
    this.flow = flow;
    this.view = flow.view;
    this.on = false;
    this.who = new WeakMap(); // 畫面上的句子或格子 → { i, n, side, b }
    this.reset();
    const f = this.frame = document.createElement('iframe');
    f.className = 'read-compare';
    f.title = tr`對照`;
    f.hidden = true;
    document.body.append(f);
    // 不寫一次的話，有的瀏覽器稍後會換成另一份空白文件
    const doc = this.doc = f.contentDocument;
    doc.open();
    doc.write('<!doctype html><html><head></head><body></body></html>');
    doc.close();
    this.page = doc.createElement('gr-page');
    this.listen();
  }

  reset() {
    Object.assign(this, { blocks: null, start: null, end: null, target: null, trail: [], spans: [], waits: [], marked: null });
  }

  listen() {
    const { doc, view } = this, { renderer } = view;
    // 位置由這裡報，下面那本書自己報的一律擋掉。捕獲階段的會先收到
    renderer.addEventListener('relocate', (e) => { if (this.on && !e.detail.compare) e.stopImmediatePropagation(); }, true);
    // 書的框（決定上下留白）可能比視窗晚一步定下來，兩個都要看
    this.sizes = new ResizeObserver(() => { if (this.on && this.start && this.flow.ch.doc.defaultView && this.measure().key !== this.geometry) this.again(); });
    this.sizes.observe(view);
    document.addEventListener('cwfm:gm-set', ({ detail }) => { if (detail.key === 'cwfm-settings') this.again(true); });
    // 樣式不是只有存設定時才變：上傳的字型要從瀏覽器裡拿，剛打開書時比第一頁晚到，那時不會存設定
    document.addEventListener('gr:styled', () => this.again(true));

    // 焦點在這個框裡時，按鍵送到外面，閱讀器的翻頁鍵與我們的快速鍵才收得到
    doc.addEventListener('keydown', (e) => {
      const { key, code, ctrlKey, shiftKey, altKey, metaKey, repeat, isComposing } = e;
      if (!document.dispatchEvent(new KeyboardEvent('keydown', { key, code, ctrlKey, shiftKey, altKey, metaKey, repeat, isComposing, bubbles: true, cancelable: true }))) e.preventDefault();
    });
    let last = -Infinity;
    doc.addEventListener('wheel', (e) => {
      const d = Math.sign(e.deltaY), now = performance.now();
      if (!d || e.ctrlKey || this.room(d) || document.querySelector('.cwfm-panel.cwfm-open') || now - last < (window.__cwfm.settings.pageFlipDebounceMs || 100)) return;
      last = now;
      if (d > 0) view.next(); else view.prev();
    }, { passive: true });
    // 只選得到按下去的那一欄，不會兩欄混在一起
    doc.addEventListener('pointerdown', (e) => {
      const cell = e.target.closest?.('gr-cell');
      this.page.dataset.pick = !cell ? '' : cell.previousElementSibling ? 'right' : 'left';
    });
    let from = null;
    doc.addEventListener('touchstart', (e) => { from = e.touches.length === 1 ? e.touches[0] : null; }, { passive: true });
    doc.addEventListener('touchend', (e) => {
      const t = e.changedTouches[0], x = from ? t.clientX - from.clientX : 0, y = from ? t.clientY - from.clientY : 0;
      from = null;
      if (Math.abs(x) < SWIPE_PX || Math.abs(x) < Math.abs(y) * 2 || !doc.getSelection().isCollapsed) return;
      if (x < 0) view.goRight(); else view.goLeft();
    }, { passive: true });
    doc.addEventListener('click', (e) => {
      const a = e.target.closest?.('a[href]');
      if (!a) return;
      e.preventDefault();
      // 交給書裡原本的那個連結，跳轉與註腳照閱讀器的做法
      const { b } = this.who.get(a.closest('gr-cell')) ?? {}, href = a.getAttribute('href');
      const links = (this.blocks?.[b]?.nodes ?? []).filter(isEl).flatMap((n) => (n.matches('a[href]') ? [n] : [...n.querySelectorAll('a[href]')]));
      (links.find((x) => x.getAttribute('href') === href && x.textContent === a.textContent) ?? links.find((x) => x.getAttribute('href') === href))?.click();
    });
  }

  // ---- 開、關、換章 ----
  /** at：原文的範圍或位置；沒給就從下面那本書現在的位置開始。 */
  open(at) {
    this.on = true;
    this.frame.hidden = false;
    this.view.style.visibility = 'hidden';
    this.reset();
    this.dressed = null;
    this.land(at);
  }
  close() {
    this.on = false;
    this.frame.hidden = true;
    this.view.style.visibility = '';
    this.reset();
    this.page.remove();
  }
  /** 換到別章了：舊的那一頁留在畫面上，等新的排好。 */
  leave() { this.reset(); }
  land(target) {
    this.target = target ?? 0;
    return this.draw();
  }
  /** 有等著要去的地方，而且這一章切好句子了，就排出來。回傳有沒有排。 */
  draw() {
    const { ch } = this.flow, { target } = this;
    if (!this.on || target === null || !ch?.paras) return false;
    this.dress();
    this.blocks ??= blocksOf(ch.doc, ch.els);
    this.target = null;
    this.trail = [];
    this.flow.take();
    if (target === 'end') this.showBefore({ b: this.blocks.length, n: 0 }, 'navigation');
    else this.show(this.find(target), 'navigation');
    return true;
  }
  /** 視窗大小或閱讀器的設定變了：從同一句重新排。 */
  again(restyle) {
    if (restyle) this.dressed = null;
    if (!this.on || this.waiting) return;
    this.waiting = requestAnimationFrame(() => {
      this.waiting = 0;
      if (!this.on || !this.start || !this.flow.ch.doc.defaultView) return; // 正在換章
      this.dress();
      this.trail = [];
      this.show(this.start, 'anchor');
    });
  }

  // ---- 樣式 ----
  measure() {
    const { view } = this, { compare_edge: edge } = this.flow.settings, o = view.getBoundingClientRect(), f = this.flow.ch.doc.defaultView.frameElement.getBoundingClientRect(), { scrolled } = view.renderer;
    const top = (edge && Math.max(edge, clear(window.__cwfm.settings.autoHideToolbar, edge))) || Math.max(EDGE_PX, scrolled ? SCROLLED_EDGE_PX : f.top - o.top), bottom = edge || Math.max(EDGE_PX, scrolled ? SCROLLED_EDGE_PX : o.bottom - f.bottom);
    return { o, top, bottom, key: [o.left, o.top, o.width, o.height, top, bottom].join() };
  }
  dress() {
    const { doc, view, frame, page } = this, book = this.flow.ch.doc, set = this.flow.settings;
    if (this.dressed !== book) {
      this.dressed = book;
      for (const b of this.blocks ?? []) delete b.style; // 字級、邊距可能變了
      const box = book.defaultView.frameElement;
      if (this.watched !== box) { if (this.watched) this.sizes.unobserve(this.watched); this.sizes.observe(this.watched = box); }
      const css = [...book.querySelectorAll('style,link[rel~="stylesheet"]')].map((n) => {
        const s = doc.createElement('style');
        if (n.media) s.media = n.media;
        try { s.textContent = n.localName === 'style' ? n.textContent : [...n.sheet.cssRules].map((r) => r.cssText).join('\n'); } catch (e) { console.error('[gr] 書的樣式讀不到', e); }
        return s;
      });
      const mine = doc.createElement('style');
      mine.textContent = CSS + PAGE_CSS;
      doc.head.replaceChildren(...css, mine);
      for (const [to, from] of [[doc.documentElement, book.documentElement], [doc.body, book.body]]) {
        for (const name of ['lang', 'dir', 'class']) if (from.hasAttribute(name)) to.setAttribute(name, from.getAttribute(name)); else to.removeAttribute(name);
      }
      doc.body.replaceChildren(page);
      // 書自己的字型在這個框裡要重新載入，載好後寬度會變
      const { style } = this;
      const late = () => { if (this.on && this.dressed === book && this.style === style) this.again(); };
      doc.fonts?.ready.then(late);
      // 剛換上樣式、還沒排版時 ready 可能馬上就好；使用者的字型自己叫它載入，載好再照真的字型排
      const mineFonts = new Set(['en', 'zh'].map((l) => type.of(window.__cwfm.settings, l).fontFamily).filter(Boolean));
      if (mineFonts.size) Promise.all([...mineFonts].map((n) => doc.fonts?.load(`16px ${JSON.stringify(n)}`, 'Aa中'))).then(late, (e) => console.error('[gr] 字型載不進來', e));
      // 書頁底色：跟閱讀器一樣先看書，都透明就往外找
      const seen = (e) => { const c = e.ownerDocument.defaultView.getComputedStyle(e).backgroundColor; return /^rgba\(.*, 0\)$|^transparent$/.test(c) ? '' : c; };
      let bg = seen(book.body) || seen(book.documentElement);
      for (let e = view; !bg && e; e = e.parentElement) bg = seen(e);
      frame.style.background = bg || '#fff';
    }
    const { o, top, bottom, key } = this.measure();
    this.geometry = key;
    Object.assign(frame.style, { left: `${o.left}px`, top: `${o.top}px`, width: `${o.width}px`, height: `${o.height}px` });
    page.style.padding = `${top}px ${set.compare_margin}px ${bottom}px`;
    page.style.setProperty('--gr-original', 1 - set.compare_dim / 100);
    this.height = o.height - top - bottom;
    this.top = top;
    page.style.setProperty('--gr-tall', `${Math.floor(this.height)}px`);
    this.columns = `minmax(0,${set.compare_ratio}fr) minmax(0,${100 - set.compare_ratio}fr)`;
    this.columnWidth = (o.width - set.compare_margin * 2 - set.compare_gap) / 2;
  }

  // ---- 一列：同一塊的左右兩格 ----
  sentences(b) { const { i } = this.blocks[b]; return i === undefined ? null : this.flow.ch.paras[i].sentences; }
  count(b) { return this.sentences(b)?.length ?? 1; }

  row(b, from, first) {
    const { doc } = this, block = this.blocks[b], { flow } = this, set = flow.settings;
    const row = doc.createElement('gr-row'), view = flow.ch.doc.defaultView, el = isEl(block.el) ? block.el : block.el.parentElement;
    const style = block.style ??= (() => {
      const s = view.getComputedStyle(el), own = isEl(block.el), pad = [0, 0];
      for (let e = el.parentElement; e && e !== flow.ch.doc.body && e !== flow.ch.doc.documentElement; e = e.parentElement) {
        const x = view.getComputedStyle(e);
        pad[0] += parseFloat(x.marginLeft) + parseFloat(x.paddingLeft);
        pad[1] += parseFloat(x.marginRight) + parseFloat(x.paddingRight);
      }
      return { top: own ? parseFloat(s.marginTop) : 0, bottom: own ? parseFloat(s.marginBottom) : 0, indent: s.textIndent, pad, big: own ? bigLetterOf(el) : null };
    })();
    row.style.gridTemplateColumns = this.columns;
    row.style.columnGap = `${set.compare_gap}px`;
    row.style.marginTop = first ? '0' : `${Math.max(style.top, this.below, 0)}px`;
    const spans = [];
    for (const side of [set.compare_left, set.compare_right]) {
      const cell = doc.createElement('gr-cell');
      cell.dataset.side = side;
      cell.style.paddingLeft = `${Math.min(style.pad[0], this.columnWidth * INDENT_SHARE)}px`;
      cell.style.paddingRight = `${Math.min(style.pad[1], this.columnWidth * INDENT_SHARE)}px`;
      this.who.set(cell, { i: block.i, n: from, side, b });
      cell.append(this.inside(block, side, from, style, spans));
      row.append(cell);
    }
    return { row, b, from, spans, bottom: style.bottom };
  }

  /** 一格的內容：外面照樣套上書裡的外框（只留給樣式認，不佔位置）。 */
  inside(block, side, from, style, spans) {
    const { flow, doc } = this, { el, i, nodes } = block;
    let body;
    if (i === undefined) {
      body = doc.createDocumentFragment();
      body.append(...nodes.map((n) => n.cloneNode(true)));
      clean(body, nodes.filter(isEl).flatMap(imagesIn));
    } else {
      body = el.cloneNode(false);
      if (body.localName === 'body') body = doc.createElement('div');
      const { sentences } = flow.ch.paras[i], got = side === 'original' || !flow.wanted(i, side) ? undefined : flow.outOf(i, side) ?? null;
      // 左右是改寫和中文時，改寫還沒好就先放原文，不然整頁都是空白、沒有東西可以讀
      const out = got === null && side === 'simple' && flow.readsOriginal ? undefined : got;
      if (out === null) {
        const w = doc.createElement('gr-wait');
        w.textContent = this.waitText?.[side] ?? (flow.foreign(side) ? tr`翻譯中` : tr`改寫中`);
        w.dataset.kind = side;
        body.append(w);
        this.waits.push(w);
      } else {
        const mine = [], text = out && paraText(el), lang = out && flow.langOf(side), chinese = !!lang, box = chinese ? doc.createElement('gr-p') : body, runs = out && runsOf(el);
        if (chinese) { body.lang = lang; body.classList.add('gr-zh'); body.dataset.grSet = type.groupOf(lang); body.append(box); } // 字型與斷行照中文，排版照中文那一組
        for (let n = from; n < sentences.length; n++) {
          const s = doc.createElement('gr-s');
          if (out) {
            fill(s, out[n] ?? text.slice(...sentences[n]).replace(/\s+/g, ' '), chinese && out[n] != null ? null : runs, text, sentences[n], chinese && out[n] != null ? foreignText(lang) : bookText);
            if (out[n] == null) s.className = 'gr-gap';
          } else s.append(this.original(el, sentences, n));
          if (this.marked?.i === i && this.marked.n === n) s.classList.add('gr-mark');
          mine[n] = s;
          spans.push({ i, n, side, el: s, made: out?.[n] != null, gap: out?.[n] === null });
          this.who.set(s, { i, n, side, b: this.blocks.indexOf(block) });
        }
        if (out) { keepExtras(el, sentences, mine); for (const s of mine) if (s) clean(s, [...s.querySelectorAll('img')].map((x) => imagesIn(el).find((o) => o.src === x.src))); }
        for (const s of mine) if (s) box.append(s, (chinese && !s.className.includes('gr-gap') ? gapOf(lang) : between()) || '');
      }
    }
    const top = body.nodeType === 11 ? body.firstElementChild : body;
    if (top) {
      top.removeAttribute('id');
      // 搬出來之後書的樣式可能認錯（:first-child），所以一律關掉，要放大的自己放
      top.classList.add('gr-plain');
      if (style.big && !from && !top.querySelector('gr-wait')) enlarge(top, top.matches('.gr-zh:not(h1,h2,h3,h4,h5,h6)') ? { ...style.big, line: type.of(window.__cwfm.settings, top.dataset.grSet).lineSpacing } : style.big, type.of(window.__cwfm.settings, top.dataset.grSet ?? type.book).fontFamily);
      const put = (k, v) => top.style.setProperty(k, v, 'important');
      put('margin-top', '0');
      put('margin-bottom', '0');
      put('text-indent', from || style.big && style.big.float !== 'none' ? '0' : style.indent); // 「標題後面那段不縮排」這種樣式，搬出來就認不到了
      if (top.localName === 'li') { if (from) put('list-style', 'none'); else if (el.parentElement.localName === 'ol') top.value = el.value || (el.parentElement.start || 1) + [...el.parentElement.children].filter((x) => x.localName === 'li').indexOf(el); }
    }
    for (let e = nodes[0].parentElement; e && e !== flow.ch.doc.body && e !== flow.ch.doc.documentElement; e = e.parentElement) {
      const box = e.cloneNode(false);
      box.removeAttribute('id');
      box.style.setProperty('display', 'contents', 'important');
      box.append(body);
      body = box;
    }
    return body;
  }

  /** 原文第 n 句，連同斜體、圖片、註腳號碼。 */
  original(p, sentences, n) {
    const r = p.ownerDocument.createRange();
    r.selectNodeContents(p);
    if (n) { const q = pointAt(p, sentences[n][0]); r.setStart(q.node, q.offset); }
    if (n + 1 < sentences.length) { const q = pointAt(p, sentences[n + 1][0]); r.setEnd(q.node, q.offset); }
    const box = this.doc.createElement('div');
    box.append(r.cloneContents());
    const out = this.doc.createDocumentFragment(), all = imagesIn(p).filter((x) => r.intersectsNode(x));
    out.append(...clean(box, all).childNodes);
    return out;
  }

  // ---- 排一頁 ----
  fits(row) { return row.getBoundingClientRect().bottom <= this.top + this.height + 0.5; }

  /** 從 from 開始放到放不下為止，回傳下一頁的開頭。至少會放一句。stop：往回翻時不超過這裡，兩頁才不會重複。 */
  fill(from, stop = { b: this.blocks.length, n: 0 }) {
    const { page, blocks } = this, rows = [];
    page.replaceChildren();
    page.scrollTop = 0;
    delete page.dataset.tall;
    this.waits = [];
    this.below = 0;
    let end = stop;
    for (let b = from.b; b < stop.b || (b === stop.b && stop.n); b++) {
      const at = b === from.b ? from.n : 0, one = this.row(b, at, !rows.length), last = b === stop.b ? stop.n : this.count(b), many = last - at;
      for (const s of one.spans.filter((x) => x.n >= last)) s.el.remove();
      one.spans = one.spans.filter((x) => x.n < last);
      page.append(one.row);
      one.row.querySelectorAll('gr-big[data-lines]').forEach(fitLetter);
      rows.push(one);
      this.below = one.bottom;
      if (this.fits(one.row)) continue;
      // 放得下幾句：兩邊同一批，所以一起藏一起量
      const keep = (k) => { for (const s of one.spans) s.el.style.display = s.n < at + k ? '' : 'none'; return this.fits(one.row); };
      let lo = 0, hi = many;
      if (one.spans.length) while (hi - lo > 1) { const k = (lo + hi) >> 1; if (keep(k)) lo = k; else hi = k; }
      if (!lo && rows.length > 1) {
        rows.pop().row.remove();
        end = { b, n: at };
        // 標題不要單獨留在頁尾
        while (rows.length > 1 && HEADING.test(blocks[rows.at(-1).b].el.localName ?? '')) { end = { b: rows.at(-1).b, n: 0 }; rows.pop().row.remove(); }
        break;
      }
      const k = Math.max(1, lo);
      keep(k);
      if (!lo) page.dataset.tall = ''; // 一句就比一頁高：這一頁可以捲
      for (const s of one.spans.filter((x) => x.n >= at + k)) s.el.remove();
      one.spans = one.spans.filter((x) => x.n < at + k);
      end = at + k < this.count(b) ? { b, n: at + k } : { b: b + 1, n: 0 };
      break;
    }
    this.spans = rows.flatMap((r) => r.spans);
    this.waits = this.waits.filter((w) => w.isConnected);
    return end;
  }

  show(at, reason, stop) {
    const same = this.start && !before(this.start, at) && !before(at, this.start), { page } = this;
    // 一句比一頁高時可以捲：只是重排（字型晚到、換了設定），停在原本捲到的地方
    const down = same && reason === 'anchor' && page.dataset.tall !== undefined ? page.scrollTop / page.scrollHeight : 0;
    this.end = this.fill(at, stop);
    if (down && page.dataset.tall !== undefined) page.scrollTop = down * page.scrollHeight;
    this.start = at;
    this.late();
    this.report(same && reason !== 'navigation' ? 'anchor' : reason);
  }

  /** 排出剛好接到 to 的那一頁：找最前面、又能一路排到 to 的開頭。 */
  showBefore(to, reason) {
    const { blocks, flow } = this, spots = [];
    // 往前收集大約三頁的句子就夠了
    const enough = Math.max(MIN_PAGE_WORDS, this.pageWords ?? 400) * 3;
    let n = 0;
    for (let b = to.n ? to.b : to.b - 1; b >= 0 && n < enough; b--) {
      const s = this.sentences(b), last = b === to.b ? to.n : this.count(b);
      for (let k = last - 1; k >= 0; k--) { spots.push({ b, n: k }); n += s ? words(flow.ch.texts[blocks[b].i].slice(...s[k])) : blocks[b].words + 1; }
    }
    let lo = 0, hi = spots.length;
    while (hi - lo > 1) { const k = (lo + hi) >> 1; if (before(this.fill(spots[k]), to)) hi = k; else lo = k; }
    const at = spots[lo] ?? { b: 0, n: 0 };
    this.show(at, reason, at.b || at.n ? to : undefined); // 章首那一頁照樣排滿
  }

  /** 還有地方可以捲（一句比一頁還高的時候）。 */
  room(d) {
    const p = this.page;
    return p.dataset.tall !== undefined && (d > 0 ? p.scrollTop + p.clientHeight < p.scrollHeight - 2 : p.scrollTop > 2);
  }

  async turn(d) {
    const { flow, page, blocks } = this;
    if (!this.start) return;
    if (this.room(d)) { page.scrollTop += d * page.clientHeight * SCROLL_STEP; return; }
    if (d > 0 ? this.end.b >= blocks.length : !this.start.b && !this.start.n) { await this.chapter(d); return; }
    flow.take();
    const now = this.start;
    if (d > 0) {
      this.trail.push(now);
      this.show(this.end, 'page');
      return;
    }
    // 走過的頁照原本的頁界；內容變長了就接不上，重新倒著排
    const old = this.trail.pop();
    if (old && !before(this.fill(old), now)) { this.show(old, 'page', now); return; }
    this.trail = [];
    this.showBefore(now, 'page');
  }

  async chapter(d) {
    const { sections } = this.view.book;
    let k = this.flow.ch.index + d;
    while (sections[k] && sections[k].linear === 'no') k += d;
    if (sections[k]) await this.view.renderer.goTo({ index: k, anchor: d > 0 ? 0 : 1, end: d < 0 });
  }

  /** 圖片載好後高度跟預估的不同，就再排一次。 */
  late() {
    for (const x of this.page.querySelectorAll('img')) {
      const h = x.offsetHeight;
      if (!x.complete) x.onload = x.onerror = () => { if (x.isConnected && Math.abs(x.offsetHeight - h) > 0.5) this.again(); };
    }
  }

  // ---- 位置 ----
  /** 原文的位置（範圍、元素、或這一章的幾分之幾）→ 第幾塊第幾句。 */
  find(anchor) {
    const { ch } = this.flow, { blocks } = this, last = { b: Math.max(0, blocks.length - 1), n: 0 };
    let x = typeof anchor === 'function' ? anchor(ch.doc) : anchor;
    if (!x || typeof x === 'number') {
      let left = (x || 0) * blocks.reduce((n, b) => n + b.words, 0);
      for (let b = 0; b < blocks.length; b++) {
        if (left < blocks[b].words) return { b, n: Math.min(this.count(b) - 1, Math.floor((left / blocks[b].words) * this.count(b))) };
        left -= blocks[b].words;
      }
      return x ? last : { b: 0, n: 0 };
    }
    if (!('startContainer' in x)) { const r = ch.doc.createRange(); r.setStart(x, 0); x = r; }
    const { startContainer: node, startOffset: offset } = x, r = ch.doc.createRange();
    r.setStart(node, offset);
    r.collapse(true);
    const b = blocks.findIndex(({ nodes, el }) => nodes.some((m) => m.contains(node)) || r.comparePoint(el, 0) >= 0);
    if (b < 0) return last;
    const { el, i } = blocks[b];
    return { b, n: i === undefined || !el.contains(node) ? 0 : sentenceAt(this.sentences(b), offsetIn(el, node, offset)) };
  }
  pointOf({ i, n }) { return { b: this.blocks.findIndex((x) => x.i === i), n }; }

  /** 第幾塊第幾句在原文的哪裡。 */
  spot(b, n = 0, end = false) {
    const { el, i, nodes } = this.blocks[b];
    if (i !== undefined) return pointAt(el, this.sentences(b)[n][end ? 1 : 0], end);
    const w = this.flow.ch.doc.createTreeWalker(isEl(el) ? el : el.parentElement, NodeFilter.SHOW_TEXT), text = [];
    for (let t = w.nextNode(); t; t = w.nextNode()) if (t.data.trim() && nodes.some((m) => m.contains(t))) text.push(t);
    const t = end ? text.at(-1) : text[0];
    return t ? { node: t, offset: end ? t.data.length : 0 } : { node: el.parentNode, offset: [...el.parentNode.childNodes].indexOf(el) + (end ? 1 : 0) };
  }
  /** 這一頁在原文裡的範圍：書籤、進度、目錄都看它。 */
  range() {
    if (!this.on || !this.start) return null;
    const { start, end } = this, r = this.flow.ch.doc.createRange(), a = this.spot(start.b, start.n);
    const z = end.n ? this.spot(end.b, end.n - 1, true) : this.spot(end.b - 1, this.count(end.b - 1) - 1, true);
    r.setStart(a.node, a.offset);
    r.setEnd(z.node, z.offset);
    return r;
  }
  /** 關掉對照時書要停在哪：這一頁第一個有字的地方。 */
  leaveAt() {
    if (!this.start) return null;
    const { b, n } = this.start, k = this.blocks.findIndex((x, j) => j >= b && x.words), q = k < 0 ? this.spot(b, n) : this.spot(k, k === b ? n : 0), r = this.flow.ch.doc.createRange();
    r.setStart(q.node, q.offset);
    r.collapse(true);
    return this.view.getCFI(this.flow.ch.index, r);
  }
  cfiOf(node) {
    const { b, i } = this.who.get(node.parentElement.closest('gr-cell')) ?? {};
    if (b === undefined) return '';
    const q = this.spot(b, i === undefined ? 0 : this.who.get(node.parentElement.closest('gr-s'))?.n ?? 0), r = this.flow.ch.doc.createRange();
    r.setStart(q.node, q.offset);
    r.collapse(true);
    return this.view.getCFI(this.flow.ch.index, r);
  }

  /** 每一句大約幾個字，用來估進度與後面幾頁。 */
  wordsUntil({ b, n }) {
    let sum = 0;
    for (let k = 0; k < b; k++) sum += this.blocks[k].words;
    return n ? sum + this.blocks[b].words * (n / this.count(b)) : sum;
  }
  report(reason) {
    const all = Math.max(1, this.wordsUntil({ b: this.blocks.length, n: 0 })), a = this.wordsUntil(this.start), z = this.wordsUntil(this.end);
    this.pageWords = z - a;
    this.at = { reason, start: a, end: z, all, last: this.end.b >= this.blocks.length };
    this.view.renderer.dispatchEvent(new CustomEvent('relocate', { detail: { reason, range: this.range(), index: this.flow.ch.index, fraction: a / all, size: (z - a) / all, compare: true } }));
  }

  /** [[段落編號…]…]：目前頁與後面估的幾頁。 */
  pages(count) {
    if (!this.start) return [[]];
    const { blocks, start, end } = this, per = Math.max(MIN_PAGE_WORDS, this.pageWords), pages = [[]];
    const stop = end.n ? end.b : end.b - 1;
    for (let b = start.b; b <= stop; b++) if (blocks[b].i !== undefined) pages[0].push(blocks[b].i);
    let page = [], n = 0;
    for (let b = end.b; b < blocks.length && pages.length < count; b++) {
      if (blocks[b].i !== undefined) page.push(blocks[b].i);
      n += blocks[b].words * (b === end.b ? 1 - end.n / this.count(b) : 1);
      if (n >= per) { pages.push(page); page = []; n = 0; }
    }
    if (page.length && pages.length < count) pages.push(page);
    return pages;
  }

  // ---- 給別人問 ----
  /** 點到的是第幾段第幾句；點在留白寫「改寫中」那一格，算那一格的第一句。 */
  hit(node) {
    const e = isEl(node) ? node : node.parentElement, x = this.who.get(e.closest('gr-s')) ?? this.who.get(e.closest('gr-cell'));
    return x?.i === undefined ? null : { i: x.i, n: x.n, side: x.side };
  }
  /** 這一句在畫面上的每一份（左右各一）。 */
  find2({ i, n }) { return this.spans.filter((s) => s.i === i && s.n === n); }
  /** 滑鼠在不在中文字上。 */
  onChinese(x, y) { const s = this.doc.elementFromPoint(x, y)?.closest('gr-s'); const at = s && this.who.get(s)?.side; return !!at && at !== 'original' && this.flow.foreign(at); }
  gaps(i, kind) { return this.spans.filter((s) => s.i === i && s.gap && (!kind || s.side === kind)).length; }

  /** 在這幾段字上面蓋一塊底色，回傳蓋上去的東西。 */
  cover(ranges) {
    const { page, doc } = this, o = page.getBoundingClientRect();
    return ranges.flatMap((r) => [...r.getClientRects()]).map((c) => {
      const w = doc.createElement('gr-w');
      Object.assign(w.style, { left: `${c.left - o.left}px`, top: `${c.top - o.top + page.scrollTop}px`, width: `${c.width}px`, height: `${c.height}px` });
      page.append(w);
      return w;
    });
  }

  /** 留白那邊寫什麼：{ simple, zh }。 */
  status(texts) {
    this.waitText = texts;
    for (const w of this.waits) if (w.textContent !== texts[w.dataset.kind]) w.textContent = texts[w.dataset.kind];
  }
}
