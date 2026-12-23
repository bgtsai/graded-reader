// 書裡點到的是哪個字、哪一句。畫面上可能是原文也可能是改寫，兩種都要能拿。
import { shownText } from './position.js';

// 連字號連著的算一個字；撇號在字中間（don't、o'clock），或是 'tis 這種開頭省略的（前面是字母時，那個撇號已經被前一個字吃掉，不用另外排除）
const WORD = /['’](?:tis|twas|twill|em|cause)(?![\p{L}\p{M}])|[\p{L}\p{M}\d]+(?:['’‐‑\u00ad-][\p{L}\p{M}\d]+)*/giu;
const BLOCK = 'gr-s,p,li,dd,dt,blockquote,div,section,article,h1,h2,h3,h4,h5,h6,td,th,figcaption,caption,pre,body';
const HIT_PX = 3;
const LOOSE_SENTENCE_MAX = 400;

/** 一塊裡看得到的文字，跟每個節點從第幾個字開始。 */
function textOf(block) {
  const w = block.ownerDocument.createTreeWalker(block, NodeFilter.SHOW_TEXT, shownText), nodes = [];
  let text = '';
  for (let n = w.nextNode(); n; n = w.nextNode()) { nodes.push([n, text.length]); text += n.data; }
  return { text, nodes };
}
function rangeOf(nodes, a, b) {
  const spot = (at, end) => nodes.findLast(([, from]) => (end ? from < at : from <= at)) ?? nodes[0];
  const [n, from] = spot(a), [m, to] = spot(b, true), r = n.ownerDocument.createRange();
  r.setStart(n, a - from);
  r.setEnd(m, b - to);
  return r;
}

export function caretAt({ target, clientX: x, clientY: y }) {
  const doc = target.ownerDocument, c = doc.caretPositionFromPoint?.(x, y), r = c ? null : doc.caretRangeFromPoint?.(x, y);
  const node = c?.offsetNode ?? r?.startContainer;
  return node?.nodeType === 3 ? { node, offset: c?.offset ?? r.startOffset } : null;
}

const TITLE = /(^|[^\p{L}])(mr|mrs|ms|miss|dr|st|sir|lady|lord|madame|monsieur|captain|colonel|uncle|aunt)\.?\s+$/iu;
/** 句子中間卻大寫：多半是人名地名（Bennet 在詞典裡是一種草）。句首與引號後面看不出來，不算。 */
function looksNamed(word, before) {
  if (!/^\p{Lu}\p{Ll}/u.test(word) || !before.trim()) return false;
  return TITLE.test(before) || !/([.!?…:]["'”’)\]]*|["'“‘(\[«—–-])\s*$/.test(before);
}

/** 點到的字；點在空白、標點、數字、中文上回傳 null。 */
export function wordAt(e) {
  const at = caretAt(e), block = at?.node.parentElement.closest(BLOCK);
  if (!block) return null;
  const { text, nodes } = textOf(block), here = nodes.find(([n]) => n === at.node);
  if (!here) return null;
  const pos = here[1] + at.offset;
  for (const m of text.matchAll(WORD)) {
    if (m.index > pos) break;
    if (m.index + m[0].length < pos || !/[a-zà-ÿ]/i.test(m[0])) continue;
    const range = rangeOf(nodes, m.index, m.index + m[0].length);
    // 點在行尾的空白，瀏覽器會給最近的字，要確定真的點在字上
    if ([...range.getClientRects()].some((r) => e.clientX >= r.left - HIT_PX && e.clientX <= r.right + HIT_PX && e.clientY >= r.top - HIT_PX && e.clientY <= r.bottom + HIT_PX)) {
      return { word: m[0].replace(/\u00ad/g, ''), range, named: looksNamed(m[0], text.slice(0, m.index)) };
    }
  }
  return null;
}

/** 一句裡所有同樣的字（不管大小寫）。 */
export function findWord(el, word) {
  const { text, nodes } = textOf(el), want = word.toLowerCase();
  return [...text.matchAll(WORD)].filter((m) => m[0].replace(/\u00ad/g, '').toLowerCase() === want).map((m) => rangeOf(nodes, m.index, m.index + m[0].length));
}

/** 標題、表格這些沒有切句的地方：取點到的那一句。 */
export function looseSentence(node, offset) {
  const block = node.parentElement.closest(BLOCK), { text, nodes } = textOf(block), pos = (nodes.find(([n]) => n === node)?.[1] ?? 0) + offset;
  const ends = [...text.matchAll(/[.!?…]["'”’)]*\s+/g)].map((m) => m.index + m[0].length);
  let a = ends.findLast((x) => x <= pos) ?? 0, b = ends.find((x) => x > pos) ?? text.length;
  while (a < b && /\s/.test(text[a])) a++;
  while (b > a && /\s/.test(text[b - 1])) b--;
  b = Math.min(b, a + LOOSE_SENTENCE_MAX);
  return b > a ? { text: text.slice(a, b).replace(/\s+/g, ' '), range: rangeOf(nodes, a, b) } : null;
}
