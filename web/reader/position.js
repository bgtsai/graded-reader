// 改寫的段落怎麼放進書裡，以及「畫面上的位置」與「原文的位置」怎麼互換。
//
// 改寫後的段落：<p><gr-p><gr-s>第 1 句</gr-s> <gr-s>第 2 句</gr-s></gr-p><gr-o>原本的內容</gr-o></p>
// 段落本身不動，所以縮排、清單符號、首字放大都還在。gr-o 藏起來；算 CFI 時跳過 gr-p、看穿 gr-o，
// 位置就跟沒動過的書一樣，書籤、進度、目錄永遠指著原文。
import { bookText, foreignText } from '../hanzi.js';
import { type } from './type.js';
import { between, gapOf } from './tongue.js';
import { fill, runsOf } from './marks.js';
import { isNote, offsetIn, paraText, pointAt } from './paras.js';

// 首字放大的字（gr-big）是浮動的，句子的底色鋪不到它，要自己鋪一塊
export const CSS = `gr-o{display:none!important}
gr-s.gr-over{background:var(--gr-over)!important;border-radius:4px}
gr-s.gr-over *{background:transparent!important}
::highlight(gr-over){background-color:var(--gr-over)}
gr-s.gr-mark{background:var(--gr-mark)!important;border-radius:4px;transition:background .6s}
gr-s.gr-mark *{background:transparent!important}
gr-s.gr-mark.gr-fade{background:transparent!important}
gr-mix{margin:0 .12em}
:root:not([data-gr-bare]) gr-mix{box-shadow:0 1px 0 var(--gr-mix)}
gr-s.gr-gap{text-decoration:underline dashed 2px var(--gr-gap)!important;text-underline-offset:.25em;cursor:help}
::highlight(gr-word){background-color:var(--gr-word)}
gr-s.gr-lit{background:var(--gr-mark)!important}
gr-s.gr-lit *{background:transparent!important}
gr-s.gr-over gr-big[data-lines]{background:var(--gr-over)!important}
gr-s:is(.gr-lit,.gr-mark:not(.gr-fade)) gr-big[data-lines]{background:var(--gr-mark)!important}
::highlight(gr-sentence){background-color:var(--gr-mark)}
@media (prefers-reduced-motion:reduce){gr-s.gr-mark{transition:none}}`;
const isEl = (n) => n?.nodeType === 1;
const elOf = (n) => (isEl(n) ? n : n?.parentElement);

/** 給 CFI 用：回傳 null 表示不是我們的元素。 */
export function cfiFilter(n) {
  if (!isEl(n)) return null;
  if (n.localName === 'gr-p') return NodeFilter.FILTER_REJECT;
  if (n.localName === 'gr-o') return NodeFilter.FILTER_SKIP;
  return null;
}
/** 給找字用：跳過藏起來的原文、漢字上面的注音。 */
export const shownText = (n) => (n.parentElement?.closest('gr-o,rt,rp') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT);

const info = new WeakMap(); // 段落 → { sentences: [[起, 迄]…], spans: [gr-s…] }

export const isShown = (p) => info.has(p);
export const spansOf = (p) => info.get(p)?.spans;

/** 段落換成改寫版。out 每句一格，null＝漏句，顯示原文。已經是改寫版就換內容。lang：內容的語言（中文），斷行與字型照它。 */
export function show(p, sentences, out, lang) {
  if (info.has(p)) restore(p);
  const doc = p.ownerDocument, text = paraText(p);
  const box = doc.createElement('gr-p'), spans = [], runs = runsOf(p);
  if (lang) { box.lang = lang; p.classList.add('gr-zh'); p.dataset.grSet = type.groupOf(lang); }
  sentences.forEach(([a, b], i) => {
    const s = doc.createElement('gr-s');
    fill(s, out[i] ?? text.slice(a, b).replace(/\s+/g, ' '), lang && out[i] != null ? null : runs, text, [a, b], lang && out[i] != null ? foreignText(lang) : bookText); // 中文不用斜體
    if (out[i] == null) s.className = 'gr-gap';
    const gap = i && (lang && out[i] != null && out[i - 1] != null ? gapOf(lang) : between()); // 中文、日文句子之間沒有空格
    if (gap) box.append(gap);
    box.append(s);
    spans.push(s);
  });
  keepExtras(p, sentences, spans);
  const keep = doc.createElement('gr-o');
  keep.append(...p.childNodes);
  p.append(box, keep);
  info.set(p, { sentences, spans });
}

export function restore(p) {
  if (!info.delete(p)) return;
  p.classList.remove('gr-zh');
  delete p.dataset.grSet;
  if (!p.classList.length) p.removeAttribute('class');
  const keep = p.querySelector(':scope > gr-o');
  p.querySelector(':scope > gr-p').remove();
  keep.replaceWith(...keep.childNodes);
}

/** 圖片與註腳連結抄一份放在那一句的最後面。 */
export function keepExtras(p, sentences, spans) {
  for (const el of p.querySelectorAll('img,svg,a[href]')) {
    if (el.parentElement.closest('a[href],svg')) continue;
    if (el.localName === 'a' && !isNote(el) && !el.querySelector('img,svg')) continue; // 一般文字的連結，改寫後沒有對應的字
    // 註腳跟在字的後面，屬於它前面那個字的句子
    const at = sentenceAt(sentences, offsetIn(p, el.parentNode, [...el.parentNode.childNodes].indexOf(el)) - (isNote(el) ? 1 : 0));
    if (!spans[at]) continue;
    const outer = el.closest('sup,sub');
    const copy = (outer && p.contains(outer) ? outer : el).cloneNode(true);
    for (const x of [copy, ...copy.querySelectorAll('[id]')]) x.removeAttribute('id');
    spans[at].append(copy);
  }
}

export function sentenceAt(sentences, offset) {
  const i = sentences.findIndex(([, b]) => offset < b);
  return i < 0 ? sentences.length - 1 : i;
}
function paraOf(n) {
  for (let e = elOf(n); e; e = e.parentElement) if (info.has(e)) return e;
  return null;
}

/** 畫面上的一點 → 第幾句；不在改寫的段落裡回傳 null。 */
function spanAt(node, offset, end) {
  const p = paraOf(node);
  if (!p || elOf(node).closest('gr-o')) return null;
  const { spans } = info.get(p);
  if (node === p) return !offset && !end ? null : { p, i: offset && !end ? spans.length - 1 : end && !offset ? 0 : spans.length - 1 };
  const s = elOf(node).closest('gr-s');
  if (s) return { p, i: spans.indexOf(s) };
  // 句子之間的空格，或 gr-p 本身
  const r = p.ownerDocument.createRange();
  r.setStart(node, offset);
  r.collapse(true);
  if (end) { const i = spans.findLastIndex((x) => r.comparePoint(x, 0) < 0); return { p, i: Math.max(0, i) }; }
  const i = spans.findIndex((x) => r.comparePoint(x, 0) >= 0);
  return { p, i: i < 0 ? spans.length - 1 : i };
}

export class Positions {
  exact = new Map(); // CFI → 畫面上確切的字。只在這一章還開著、那一句還在時有效

  clear() { this.exact.clear(); }

  /** 畫面上的範圍 → 原文的範圍。 */
  toOriginal(range) {
    const a = spanAt(range.startContainer, range.startOffset, false);
    const b = range.collapsed ? null : spanAt(range.endContainer, range.endOffset, true);
    if (!a && !b) return range;
    const r = range.cloneRange();
    const put = (hit, end) => {
      const [from, to] = info.get(hit.p).sentences[hit.i];
      const q = pointAt(hit.p, end ? to : from, end);
      if (end) r.setEnd(q.node, q.offset); else r.setStart(q.node, q.offset);
    };
    if (b) put(b, true);
    if (a) put(a, false);
    if (range.collapsed) r.collapse(true);
    return r;
  }

  /** 記住這個 CFI 是畫面上哪一個字：CFI 只指到句子開頭，重新排版時要停在原本那個字。 */
  remember(cfi, range) {
    const s = elOf(range.startContainer)?.closest('gr-s');
    if (!s) { this.exact.delete(cfi); return; }
    const r = s.ownerDocument.createRange();
    r.setStart(s, 0);
    r.setEnd(range.startContainer, range.startOffset);
    this.exact.delete(cfi);
    this.exact.set(cfi, { s, offset: r.toString().length });
    if (this.exact.size > 50) this.exact.delete(this.exact.keys().next().value);
  }

  /** 原文的位置（範圍或元素）→ 畫面上看得到的位置。 */
  toShown(anchor, cfi) {
    if (!anchor || typeof anchor !== 'object') return anchor;
    if (!('startContainer' in anchor)) {
      const p = isEl(anchor) && anchor.closest('gr-o') && paraOf(anchor);
      if (!p) return anchor;
      const { sentences, spans } = info.get(p);
      return spans[sentenceAt(sentences, offsetIn(p, anchor, 0))] ?? p;
    }
    const find = (node, offset, end) => {
      const p = paraOf(node);
      if (!p || elOf(node).closest('gr-p')) return null;
      const { sentences, spans } = info.get(p);
      if (node === p && !offset && !end) return spans[0];
      const at = offsetIn(p, node, offset);
      return spans[sentenceAt(sentences, end ? Math.max(0, at - 1) : at)];
    };
    const a = find(anchor.startContainer, anchor.startOffset, false);
    const b = anchor.collapsed ? null : find(anchor.endContainer, anchor.endOffset, true);
    if (!a && !b) return anchor;
    const r = anchor.cloneRange();
    if (b) r.setEnd(b, b.childNodes.length);
    if (a) {
      const was = cfi && this.exact.get(cfi);
      const q = was && was.s === a ? charIn(a, was.offset) : charIn(a, 0);
      r.setStart(q.node, q.offset);
    }
    if (anchor.collapsed) r.collapse(true);
    return r;
  }
}

function charIn(el, offset) {
  const w = el.ownerDocument.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  let at = 0, last = null;
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    if (offset < at + n.data.length) return { node: n, offset: offset - at };
    at += n.data.length;
    last = n;
  }
  return last ? { node: last, offset: last.data.length } : { node: el, offset: 0 };
}
