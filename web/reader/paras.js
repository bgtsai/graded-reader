// 哪些是「一段」，以及段落的文字。文字的位置（UTF-16）跟小程式切句的位置是同一套。
// 簡繁換過的書，畫面上的字跟原本的不一樣：這裡給的文字與位置一律照原本的（hanzi.js）。
import { rawAt, rawOf, shownAt } from '../hanzi.js';

const PARA = 'p,li,dd,dt,blockquote,div,section,article,body,td';
export const BLOCK = 'p,li,dd,dt,blockquote,div,section,article,h1,h2,h3,h4,h5,h6,table,ul,ol,dl,pre,figure,hr,aside,header,footer,nav';
const NEVER = 'table,pre,code,figure,figcaption,nav,h1,h2,h3,h4,h5,h6,caption,header,footer,math,svg,cwfm-ins';
const POEM_BREAKS = 2; // 一段裡有這麼多個換行就當成詩，不改寫

export const isOurs = (n) => /^(gr-p|cwfm-)/.test(n.localName || '');

const NOTE_MARK = /^\s*[[(]?(\d{1,4}|[*†‡§¶]{1,3}|[a-z])[\])]?\s*$/i;
/** 註腳號碼：黏在前一個字後面，會讓句尾認不出來，也不該送去改寫。 */
export function isNote(el) {
  if (!/^(a|sup|sub)$/i.test(el.localName) || !NOTE_MARK.test(el.textContent)) return false;
  return el.localName === 'a' ? !!el.closest('sup,sub') || !/^\s*[a-z]\s*$/i.test(el.textContent) : !!el.querySelector('a[href]');
}

/** 漢字上面的注音：不算進段落的文字，不然模型看到的是「漢字かんじ」。 */
export const isReading = (el) => /^(rt|rp)$/i.test(el.localName);

/** 段落的文字節點與換行，照順序：[節點, 算進段落的文字]。改寫好的段落給的是藏起來的原文。 */
function* pieces(p) {
  const walk = function* (n, note) {
    for (const c of n.childNodes) {
      if (c.nodeType === 3 || c.nodeType === 4) yield [c, note ? '' : rawOf(c)];
      else if (c.nodeType === 1 && !isOurs(c) && !/^(script|style)$/i.test(c.localName)) {
        if (c.localName.toLowerCase() === 'br') yield [c, '\n']; else yield* walk(c, note || isNote(c) || isReading(c));
      }
    }
  };
  yield* walk(p, false);
}

export function paraText(p) {
  let s = '';
  for (const [, t] of pieces(p)) s += t;
  return s;
}

/** 第 offset 個字在哪個文字節點。落在兩個節點交界時：起點給後一個的開頭，終點給前一個的結尾。 */
export function pointAt(p, offset, end = false) {
  let at = 0, last = null;
  for (const [n, t] of pieces(p)) {
    if (n.nodeType !== 1 && t) {
      if (end ? offset <= at + t.length : offset < at + t.length) return { node: n, offset: shownAt(n, Math.max(0, offset - at)) };
      last = n;
    }
    at += t.length;
  }
  return last ? { node: last, offset: last.data.length } : { node: p, offset: 0 };
}

/** (node, offset) 是段落裡的第幾個字。 */
export function offsetIn(p, node, offset) {
  const r = p.ownerDocument.createRange();
  r.setStart(node, offset);
  r.collapse(true);
  let at = 0;
  for (const [n, t] of pieces(p)) {
    if (n === node) return at + (t ? rawAt(n, offset) : 0);
    if (r.comparePoint(n, 0) >= 0) return at; // 這個節點在那一點後面
    at += t.length;
  }
  return at;
}

/** 這一章可以改寫的段落，照順序。 */
export function paragraphs(doc) {
  const out = [];
  for (const el of doc.querySelectorAll(PARA)) {
    if (el.closest(NEVER) || el.closest('gr-p') || el.querySelector(BLOCK)) continue;
    if (el.querySelectorAll('br').length >= POEM_BREAKS) continue;
    if (paraText(el).trim()) out.push(el);
  }
  return out;
}
