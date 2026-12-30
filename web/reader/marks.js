// 改寫後的句子把原文的斜體、粗體這些套回去。做法跟另存成 EPUB 的 newbook.py `_marks()` 一樣：
// 同一句裡還有同一個字、而且數得出是第幾個才套；字被換掉就不套，不猜。改一邊就看另一邊，tests/test_marks.py 會比。
// 認的是瀏覽器算出來的樣子，不是標籤名稱：很多書的斜體是 <span class="c3">。只管字的樣子，大小、浮動（首字放大）不碰。
import { OPEN, parts, plain } from './mix.js';
import { rawOf } from '../hanzi.js';
import { isNote, isOurs } from './paras.js';
import { SPACELESS } from './tongue.js';

const EDGE = /^["'“”‘’«».,;:!?…—–\-()[\]\s]+|["'“”‘’«».,;:!?…—–\-()[\]\s]+$/g;
const MOST = 0.8; // 同一種樣子包住這麼多，就當成整段都是
const strip = (s) => s.replace(EDGE, ''), size = (s) => s.replace(/\s+/g, '').length;
const LETTER = /[\p{L}\p{N}_]/u, joins = (c) => !!c && LETTER.test(c) && !SPACELESS.test(c); // 日文、中文沒有空格，旁邊還有字也算完整

/** 跟外面那一層不一樣的地方。 */
function lookOf(el, view) {
  const mine = view.getComputedStyle(el), out = view.getComputedStyle(el.parentElement), look = [];
  for (const k of ['font-style', 'font-weight', 'font-variant-caps']) { const v = mine.getPropertyValue(k); if (v && v !== out.getPropertyValue(k)) look.push(`${k}:${v}`); }
  const line = mine.getPropertyValue('text-decoration-line');
  if (line && line !== 'none' && el.localName !== 'a') look.push(`text-decoration:${line}`);
  return look.join(';');
}

/** 這一段哪裡到哪裡長得不一樣：[起, 迄, 樣式]，位置跟 paraText() 同一套。要在換掉內容之前拿。 */
export function runsOf(p) {
  const view = p.ownerDocument.defaultView, runs = [];
  let at = 0, all = '';
  const walk = (n) => {
    for (const c of n.childNodes) {
      if (c.nodeType === 3 || c.nodeType === 4) { const t = rawOf(c); at += t.length; all += t; continue; }
      if (c.nodeType !== 1 || isOurs(c) || /^(script|style|rt|rp)$/i.test(c.localName) || isNote(c)) continue;
      if (c.localName.toLowerCase() === 'br') { at += 1; all += '\n'; continue; }
      const from = at, look = c.localName !== 'gr-o' && !c.closest('svg,math') && c.textContent.trim() && lookOf(c, view), run = look && [from, from, look];
      if (run) runs.push(run);
      walk(c);
      if (run) run[1] = at;
    }
  };
  walk(p);
  const whole = size(all) * MOST;
  for (const look of new Set(runs.map((r) => r[2]))) {
    const same = runs.filter((r) => r[2] === look);
    if (same.reduce((n, [a, b]) => n + size(all.slice(a, b)), 0) < whole) continue;
    for (const r of same) runs.splice(runs.indexOf(r), 1);
    runs.unshift([0, all.length, look]);
  }
  return runs;
}

/** part 在 text 裡的每一個位置，不分大小寫，要是完整的字。 */
function found(text, part) {
  if (!part) return [];
  const out = [], word = new RegExp(part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+'), 'giu');
  for (let m = word.exec(text); m; m = word.exec(text)) {
    const a = m.index, b = a + m[0].length;
    if (joins(text[a - 1]) || joins(text[b])) word.lastIndex = a + 1; else out.push([a, b]);
  }
  return out;
}

/** 原文第 a～b 個字的這一句，樣式要套在新句子的哪裡。 */
function marks(runs, text, a, b, made) {
  const out = [], src = text.slice(a, b);
  for (const [from, to, look] of runs) {
    const x = Math.max(a, from), y = Math.min(b, to), part = text.slice(x, y);
    if (x >= y || !strip(part)) continue;
    if (strip(part) === strip(src)) { out.push([0, made.length, look]); continue; }
    const old = found(src, strip(part)), now = found(made, strip(part)), nth = old.findIndex(([s, e]) => s < y - a && e > x - a);
    if (nth >= 0 && old.length === now.length) out.push([...now[nth], look]);
  }
  return out;
}

const said = new WeakMap(); // 句子 → 放進去的文字（不含後來加的註腳號碼）
export const madeText = (s) => said.get(s) ?? s.textContent;

/** 把做好的一句放進 s。runs 沒給＝不套樣式。look＝換成要看的那一種字（hanzi.js）。 */
export function fill(s, one, runs, text, [a, b], look) {
  if (one.includes(OPEN)) { // 練單字：換進去的字自己一個標籤，點了看得到原本的詞
    said.set(s, plain(one));
    for (const [text, from] of parts(one)) {
      if (!from) { s.append(look(text)); continue; }
      const w = s.ownerDocument.createElement('gr-mix');
      w.dataset.from = from;
      w.append(text);
      s.append(w);
    }
    return;
  }
  said.set(s, one);
  const made = look(one), doc = s.ownerDocument, order = runs?.length && made.length === one.length ? marks(runs, text, a, b, one).sort((p, q) => p[0] - q[0] || q[1] - p[1]) : [];
  const stack = [[made.length, s]];
  let at = 0;
  const put = (to) => { if (to > at) stack[stack.length - 1][1].append(made.slice(at, to)); at = Math.max(at, to); };
  const close = (to) => { while (stack.length > 1 && stack[stack.length - 1][0] <= to) { put(stack[stack.length - 1][0]); stack.pop(); } };
  for (const [from, to, look] of order) {
    close(from);
    if (to > stack[stack.length - 1][0]) continue; // 交叉的不能一層包一層，略過後面那個
    put(from);
    const e = doc.createElement('gr-f');
    e.style.cssText = look;
    stack[stack.length - 1][1].append(e);
    stack.push([to, e]);
  }
  close(made.length);
  put(made.length);
}
