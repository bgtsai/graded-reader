// 單詞本：清單、搜尋、依書篩選、排序；點開看每次點的句子。
import { btn, el, seg, setOff } from '/ui/gr-ui.js';
import { api } from './reader/store.js';
import { followScheme } from './theme.js';

const UNDO_MS = 6000;
const CHUNK = 200; // 一次畫這麼多列，捲到底再畫下一批
const SORTS = {
  recent: (a, b) => b.added_at - a.added_at,
  most: (a, b) => b.clicks - a.clicks || b.last_at - a.last_at,
  letter: (a, b) => a.word.localeCompare(b.word, 'en'),
};
const app = document.getElementById('app');
const from = Number(new URLSearchParams(location.search).get('book')) || null;
let words = [], shown = [], sort = 'recent', drawn = 0, opened = null;

const day = (t) => { const d = new Date(t * 1000); return `${d.getFullYear() === new Date().getFullYear() ? '' : `${d.getFullYear()}/`}${d.getMonth() + 1}/${d.getDate()}`; };
const moment = (t) => new Date(t * 1000).toLocaleString('zh-TW', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });

followScheme(document.body);

// ---- 上方 ----
const head = el('header', 'w-head'), top = el('div', 'w-line'), tools = el('div', 'w-line');
const total = el('span', 'gr-sm');
top.append(btn('書架', () => { location.href = '/'; }), el('h1', 'gr-t-page w-title', '單詞本'), total);
if (from) {
  const back = btn('回到書裡', () => { location.href = `/read/${from}`; });
  back.classList.add('w-end');
  top.append(back);
}
const find = el('input', 'gr-input w-find');
find.type = 'search';
find.placeholder = '搜尋單字或中文';
find.setAttribute('aria-label', '搜尋單字或中文');
const books = el('select', 'gr-input w-books');
books.setAttribute('aria-label', '依書篩選');
const order = seg([['recent', '最近加入'], ['most', '點最多次'], ['letter', '字母']], sort, (v) => { sort = v; draw(); });
order.node.setAttribute('aria-label', '排序');
order.node.classList.add('w-end');
tools.append(find, books, order.node);
head.append(top, tools);
const list = el('ul', 'w-list'), empty = el('div', 'w-empty'), end = el('div'), toast = el('div', 'w-toast');
toast.setAttribute('role', 'status');
toast.hidden = empty.hidden = true;
app.append(head, list, empty, end);
document.body.append(toast);
find.addEventListener('input', () => draw());
books.addEventListener('change', () => draw());
new IntersectionObserver(([e]) => { if (e.isIntersecting) more(); }, { rootMargin: '600px' }).observe(end);

// ---- 清單 ----
function bookList() {
  const was = books.value, seen = new Map();
  for (const w of words) for (const b of w.books) seen.set(String(b.id), b.title || '沒有書名');
  books.replaceChildren(new Option('全部的書', ''), ...[...seen].sort((a, b) => a[1].localeCompare(b[1])).map(([id, t]) => new Option(t, id)));
  books.value = seen.has(was) ? was : '';
}

function draw() {
  const q = find.value.trim().toLowerCase(), book = books.value;
  shown = words.filter((w) => (!q || w.word.toLowerCase().includes(q) || w.zh.toLowerCase().includes(q)) && (!book || w.books.some((b) => String(b.id) === book))).sort(SORTS[sort]);
  total.textContent = shown.length === words.length ? `${words.length} 個` : `${words.length} 個裡的 ${shown.length} 個`;
  list.replaceChildren();
  drawn = 0;
  more();
  list.hidden = !shown.length;
  tools.hidden = !words.length;
  empty.hidden = !!shown.length;
  if (!shown.length) {
    empty.replaceChildren(...(words.length
      ? [el('p', 'gr-t-sec', '沒有符合的單字'), el('p', 'gr-sm', '換個字找，或把書改回「全部的書」。')]
      : [el('p', 'gr-t-sec', '還沒有單字'), el('p', 'gr-sm', '讀書時點一下不懂的字，就會自動加進來。')]));
  }
}
function more() {
  const part = shown.slice(drawn, drawn + CHUNK);
  drawn += part.length;
  list.append(...part.map(row));
}

function row(w) {
  const li = el('li'), b = el('button', 'w-row');
  b.type = 'button';
  const book = w.books[0]?.title ?? '';
  b.append(el('span', 'w-word', w.word), el('span', '', w.zh || '等模型解釋'), el('span', 'gr-sm w-book', w.books.length > 1 ? `${book} 等 ${w.books.length} 本` : book),
    el('span', 'gr-sm w-num w-day', day(w.added_at)), el('span', 'gr-sm w-num', `${w.clicks} 次`));
  b.setAttribute('aria-expanded', 'false');
  b.addEventListener('click', () => toggle(w, li, b));
  li.append(b);
  if (opened === w.id) toggle(w, li, b);
  return li;
}

function toggle(w, li, b) {
  const old = li.querySelector('.w-more');
  if (old) {
    old.remove();
    b.setAttribute('aria-expanded', 'false');
    opened = null;
    return;
  }
  // 一次只展開一個，清單才不會越拉越長
  const other = list.querySelector('.w-more');
  other?.previousElementSibling.setAttribute('aria-expanded', 'false');
  other?.remove();
  opened = w.id;
  b.setAttribute('aria-expanded', 'true');
  const box = el('div', 'w-more'), line = el('div', 'gr-row');
  line.append(el('span', 'gr-sm', [w.ipa && `[${w.ipa}]`, w.from_model && w.zh ? '中文是模型解釋的' : ''].filter(Boolean).join('　')), btn('移除', () => remove(w)));
  box.append(line);
  li.append(box);
  fill(w, box);
}

async function fill(w, box) {
  let clicks;
  try { ({ clicks } = await api('GET', `/api/words/${w.id}`)); } catch (e) { box.append(el('div', 'gr-is-bad', e.message)); return; }
  for (const x of box.querySelectorAll('.w-seen')) x.remove();
  for (const c of clicks) {
    const one = el('div', 'w-seen'), en = el('div', 'w-en');
    marked(en, c.shown, c.surface);
    one.append(en);
    one.append(c.zh ? el('div', 'w-zh', c.zh) : el('div', 'w-zh gr-sm', '中文等模型有空時補上'));
    if (c.sense) one.append(el('div', 'gr-sm', `這裡的意思：${c.sense}`));
    const line = el('div', 'gr-row'), go = btn('到書裡看', () => { location.href = `/read/${c.book_id}#cfi=${encodeURIComponent(c.cfi)}`; });
    setOff(go, !c.on_shelf || !c.cfi, c.on_shelf ? '沒有記到位置' : '這本書不在書架上，加回書架就能看');
    line.append(el('span', 'gr-sm', [c.title, c.chapter, c.level || '原文', moment(c.at), c.times > 1 ? `點過 ${c.times} 次` : ''].filter(Boolean).join('　')), go);
    one.append(line);
    box.append(one);
  }
}
/** 句子裡把那個字標出來。 */
function marked(node, text, word) {
  const at = text.search(new RegExp(`(?<![\\p{L}\\p{M}])${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{L}\\p{M}])`, 'iu'));
  if (at < 0) { node.textContent = text; return; }
  node.append(text.slice(0, at), el('mark', '', text.slice(at, at + word.length)), text.slice(at + word.length));
}

// ---- 移除與復原 ----
let undoTimer = 0;
function say(text, button) {
  clearTimeout(undoTimer);
  toast.replaceChildren(el('span', '', text), ...(button ? [button] : []));
  toast.hidden = false;
  undoTimer = setTimeout(() => { toast.hidden = true; }, UNDO_MS);
}
async function remove(w) {
  try {
    await api('DELETE', `/api/words/${w.id}`);
    words = words.filter((x) => x.id !== w.id);
    opened = null;
    bookList();
    keepScroll(draw);
    say(`已移除 ${w.word}`, btn('復原', async () => {
      try {
        await api('POST', `/api/words/${w.id}/restore`);
        toast.hidden = true;
        await load();
      } catch (e) { say(e.message); }
    }));
  } catch (e) { say(`沒有移除：${e.message}`); }
}
/** 重畫時已經捲到的地方要先畫夠，不然會跳回上面。 */
function keepScroll(fn) {
  const y = scrollY, n = drawn;
  fn();
  while (drawn < Math.min(n, shown.length)) more();
  scrollTo(0, y);
}

async function load() {
  try {
    ({ words } = await api('GET', '/api/words'));
    bookList();
    keepScroll(draw);
  } catch (e) {
    console.error('[gr]', e);
    list.hidden = true;
    empty.hidden = false;
    empty.replaceChildren(el('p', 'gr-t-sec', '讀不到單詞本'), el('p', 'gr-sm', e.code ? e.message : '小程式沒有在執行，開啟後重新整理。'));
  }
}
load();
addEventListener('pageshow', (e) => { if (e.persisted) load(); }); // 從書裡按上一頁回來

// 開著這一頁，模型閒著時就會補句子的中文；補好一句就更新
let again = 0;
const es = new EventSource('/api/events');
es.onmessage = ({ data }) => {
  if (JSON.parse(data).type !== 'answer') return;
  clearTimeout(again);
  again = setTimeout(async () => {
    try { ({ words } = await api('GET', '/api/words')); } catch { return; }
    const w = words.find((x) => x.id === opened), box = list.querySelector('.w-more');
    if (w && box) fill(w, box);
    for (const x of words) {
      const cell = x.zh && x.from_model && [...list.children].find((li) => li.firstChild.firstChild.textContent === x.word)?.firstChild.children[1];
      if (cell) cell.textContent = x.zh;
    }
  }, 300);
};
