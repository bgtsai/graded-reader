// 接上閱讀器（mod）。閱讀器執行前先裝好 window.__gr，建置時換進去的幾處會呼叫這裡。
import * as aside from './aside.js';
import { said } from './said.js';
import { convertDoc, convertsBook } from '../hanzi.js';
import { scaleCapitals } from './capital.js';
import { counter } from './counter.js';
import { held, watchHold } from './hold.js';
import { type } from './type.js';
import { CSS, Positions, cfiFilter, restore, show, shownText } from './position.js';

export const positions = new Positions();
let mod = null, ready, cover = () => null;
let pinned = null; // 捲動模式剛換完內容時要停的位置；閱讀器自己記的可能是捲動前的
const FULL_WAIT_MS = 400;
/** 左右點擊區最窄幾 px。 */
export const NARROWEST = 20;
/** 翻頁時的箭頭多大：scale＝閱讀器照螢幕算的，blank＝內文旁邊的留白多寬（flow.arrowAt），glyph＝箭頭在 scale 1 時多寬。最寬占留白一半，左右各留四分之一。 */
const ARROW_SHARE = 0.5;
const arrow = (scale, blank, glyph) => Math.min(scale, blank * ARROW_SHARE / glyph);
/** 箭頭停在哪裡（螢幕座標）。看起來在正中央的是外框那個三角形的重心，它比箭頭的中間偏平的那一邊，所以往尖角移：
    外框＝中線的三角形（寬 w、半高 h）往外長線寬的一半 r（圓頭），重心離中間多遠用面積分算出來，r＝0 時剛好是寬度的 1/6。
    x＝留白的正中央，full＝畫布實際有幾個像素。只在最後對齊像素，而且兩邊都從自己那一側的邊緣算，左右才會剛好對稱。 */
export const lean = (w, h, r) => w * (w * h / 6 + h * r + r * r * Math.atan2(h, w)) / (w * h + 2 * h * r + 2 * r * Math.hypot(w, h) + Math.PI * r * r);
const arrowX = (x, dir, full, w, h, r) => { const k = devicePixelRatio || 1, d = Math.round(((dir === 'left' ? x : innerWidth - x) - lean(w, h, r)) * k) / k; return dir === 'left' ? d : full / k - d; };
const PIN_MS = 300; // 換完後瀏覽器還會再排一次
/** 對照模式開著時，「這一頁看得到哪裡」由它回答（fn 回傳原文的範圍，沒開就回傳 null）。 */
export function coverWith(fn) { cover = fn; }
/** 閱讀器交出來之後才會完成。 */
export const attached = new Promise((r) => { ready = r; });

// iPad 全螢幕時系統的時間、電量和三個小圓點還在，疊在網頁最上面，網頁量不到它的高度（safe-area 是 0）。read.css 的 --gr-status 要一樣
const STATUS_PX = 24, BAR_PX = 48, BAR_NEAR_PX = 8;
const status = () => (document.documentElement.classList.contains('cwfm-ipad-fs') ? STATUS_PX : 0);
/** 書的字從上緣算起要讓開多少：系統那一列，加上工具列。工具列會自己收起來時本來可以不讓，
    但上緣留的空白（want）原本就放得下 48 的工具列的話，iPad 全螢幕時工具列低了 24，也要跟著讓，叫出來才不會蓋到第一行。 */
const free = (hides, want) => hides && !(status() && want >= BAR_PX - BAR_NEAR_PX);
const top = (hides, want = 0) => status() + (free(hides, want) ? 0 : BAR_PX);
/** 照螢幕算高度時，最多能排多高（want＝想排多高）。上下留一樣多。 */
const room = (hides, height, want = height) => { const edge = (height - want) / 2; return hides && !status() ? Infinity : height - 2 * (top(hides, edge) + (free(hides, edge) ? 0 : BAR_NEAR_PX)); };
export { top };

/** onToolbar(工具列, 中間的空位)：閱讀器做好那一塊時呼叫。panel：重新分類設定面板的那個物件。 */
export function install(onToolbar, panel) {
  window.__gr = { said, aside, shownText, attach, toolbar: onToolbar, panel, counter, type, top, room, arrow, arrowX, NARROWEST, held, watchHold, scaleCapitals, script: { on: convertsBook(), doc: convertDoc } };
}

function attach(m) {
  mod = m;
  const { view } = m;
  counter.view = view;
  const old = window.__cwfm.cfiFilter;
  window.__cwfm.cfiFilter = (n) => cfiFilter(n) ?? old(n);

  const getCFI = view.getCFI.bind(view);
  view.getCFI = (index, range) => {
    if (!range?.startContainer) return getCFI(index, range);
    const cfi = getCFI(index, positions.toOriginal(range));
    positions.remember(cfi, range);
    return cfi;
  };
  const shown = (nav, cfi) => (typeof nav?.anchor === 'function' ? { ...nav, anchor: (doc) => positions.toShown(nav.anchor(doc), cfi) } : nav);
  const resolveCFI = view.resolveCFI.bind(view);
  view.resolveCFI = (cfi) => shown(resolveCFI(cfi), cfi);
  const resolveNavigation = view.resolveNavigation.bind(view);
  view.resolveNavigation = (target) => shown(resolveNavigation(target), typeof target === 'string' ? target : null);

  // 重新排版後要停在哪個字。閱讀器自己的對位關掉、或是捲動模式時，它回傳 null，由這裡補
  const { renderer } = view;
  // 尺寸變化可能比 fullscreenchange 早到，那時還不知道要讓開系統那一列
  let was = status();
  document.addEventListener('fullscreenchange', () => setTimeout(() => { if (was !== status()) { was = status(); m.restyle(); } }, FULL_WAIT_MS));
  const visible = renderer.getVisibleRange.bind(renderer);
  renderer.getVisibleRange = () => cover() ?? firstChar(renderer, visible());
  const align = renderer.cwfmResolveAnchor;
  renderer.cwfmResolveAnchor = () => {
    const r = align();
    if (r) return r;
    const cfi = renderer.scrolled ? pinned ?? view.lastLocation?.cfi : m.getLock();
    const c = renderer.getContents()[0];
    if (!cfi || !c) return null;
    try {
      const nav = view.resolveCFI(cfi);
      return nav.index === c.index ? nav.anchor(c.doc) : null;
    } catch (e) { console.error('[gr] 找不到原本的位置', e); return null; }
  };
  renderer.addEventListener('relocate', ({ detail: { reason } }) => { if (reason !== 'anchor') pinned = null; });
  view.addEventListener('load', ({ detail: { doc } }) => prepare(doc));
  const now = renderer.getContents()[0];
  if (now) prepare(now.doc);
  ready(m);
}

/** 頁首是被連字號切開的半個字時（sim-ple 的 ple），引擎報的位置會晚一個字。往前找到真正的第一個字，
    不然重新排版後那個字會掉到前一頁。 */
function firstChar(renderer, range) {
  const n = range?.startContainer;
  if (renderer.scrolled || n?.nodeType !== 3 || !range.startOffset) return range;
  const left = renderer.start - renderer.size, r = range.cloneRange();
  let at = range.startOffset;
  for (; at > 0; at--) {
    r.setStart(n, at - 1);
    r.setEnd(n, at);
    const c = [...r.getClientRects()].findLast((x) => x.width); // Chromium 對換行後第一個字會多給一個上一行尾的空框
    if (!c || c.left < left - 1 || c.right > left + renderer.size + 1) break;
  }
  if (at === range.startOffset) return range;
  const out = range.cloneRange();
  out.setStart(n, at);
  return out;
}

function prepare(doc) {
  positions.clear();
  const s = doc.createElement('style');
  s.textContent = CSS;
  (doc.head ?? doc.documentElement).append(s);
}

/** 只換內容、不重新排版：章節剛載入、還沒排版時用。 */
export function place(changes) {
  for (const { p, sentences, out, lang } of changes) if (out) show(p, sentences, out, lang); else restore(p);
}

/** 換一批段落，畫面停在原本的字。changes：[{ p, sentences, out }]，out 是 null 就換回原文。
    at：改停在這個位置（原文的 CFI）。 */
export function change(changes, at) {
  mod.removeMarker('換改寫'); // 對位用的標記可能插在這些段落裡
  place(changes);
  const { view } = mod, { renderer } = view;
  if (at) { mod.setLock(at); pinned = at; }
  renderer.render();
  // 捲動模式排好之後停在 lastLocation，不看鎖定的位置，要自己捲過去
  if (at && renderer.scrolled) {
    renderer.scrollToAnchor(view.resolveCFI(at).anchor(renderer.getContents()[0].doc));
    pinned = at; // 上面那一行會被當成跳轉而清掉
  }
  setTimeout(() => { if (pinned === at) pinned = null; }, PIN_MS);
  settle(changes);
}

/** 抄過去的圖片通常馬上就有，偶爾要重新解碼：量位置時還沒有寬度，載好後字會往後擠，要再對位一次。 */
function settle(changes) {
  const { renderer } = mod.view, doc = renderer.getContents()[0]?.doc;
  const late = changes.flatMap(({ p, out }) => (out ? [...p.querySelectorAll('gr-p img')] : [])).filter((x) => !x.complete);
  if (!late.length) return;
  Promise.all(late.map((x) => new Promise((d) => { x.onload = x.onerror = d; }))).then(() => {
    if (renderer.getContents()[0]?.doc === doc) renderer.render();
  });
}
