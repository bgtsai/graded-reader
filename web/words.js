// 單詞本：清單、搜尋、依書篩選、排序；點開看每次點的句子。〔句子〕那一頁在 sentences.js，上面那一排按鈕兩頁共用。
import { places } from './places.js';
import { btn, dialog, el, icon, ipa, level, seg, setOff, toaster } from '/ui/gr-ui.js';
import { locale, tr } from '/ui/text.js';
import { api } from './reader/store.js';
import { live } from './live.js';
import { langName } from './ready.js';
import { dictText, homeText, useScript } from './hanzi.js';
import { dressed } from './say.js';
import { followScheme } from './theme.js';
import { SentenceTab } from './sentences.js';
import { openExport } from './export.js';

const CHUNK = 200; // 一次畫這麼多列，捲到底再畫下一批
const SORTS = {
  recent: (a, b) => b.added_at - a.added_at,
  most: (a, b) => b.clicks - a.clicks || b.last_at - a.last_at,
  letter: (a, b) => a.word.localeCompare(b.word, 'en'),
};
const STATES = {
  '': [tr`全部的字`, () => true],
  due: [tr`該複習`, (w) => w.state === 'due'],
  learning: [tr`學習中`, (w) => w.state === 'learning' || w.state === 'due'],
  new: [tr`還沒開始`, (w) => w.state === 'new'],
  known: [tr`已經會了`, (w) => w.state === 'known'],
  easy: [tr`常見字`, (w) => w.easy && w.state !== 'known'], // 排名在 B1 以內，可能早就會，方便一次清掉
};
const app = document.getElementById('app');
/** 中文換成要看的那一種（〔簡體或繁體〕）：詞典的一律是繁體，模型寫的照母語。 */
const script = api('GET', '/api/settings').then(({ values }) => useScript(values.script)).catch((e) => console.error('[gr] 讀不到設定', e));
const read = async (url) => { const [got] = await Promise.all([api('GET', url), script]); return got.words.map((w) => ({ ...w, zh: w.from_model ? homeText(w.zh) : dictText(w.zh) })); };
const from = Number(new URLSearchParams(location.search).get('book')) || null;
let words = [], shown = [], sort = 'recent', drawn = 0, opened = null, picked = null, anchor = null; // picked＝選取中的字（沒在選取時是 null）

const moment = (t) => new Date(t * 1000).toLocaleString(locale, { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });

followScheme(document.body);

// ---- 上方 ----
const head = el('header', 'w-head'), top = el('div', 'gr-cells'), tools = el('div', 'gr-cells w-tools');
const total = el('span', 'gr-sm');
const go = places('words', { review: () => tab?.review }), choose = btn(tr`選取`, () => choosing(!(tab ?? { picked }).picked));
const undoer = btn(tr`復原`, () => (tab ? tab.undo() : undo())), bin = btn(tr`回收桶`, () => (tab ? tab.openBin() : openBin()));
const title = el('h1', 'gr-t-page w-title', tr`單詞本`);
const which = seg([['', tr`單字`], ['sentences', tr`句子`]], '', (v) => turn(v));
which.node.classList.add('gr-slim', 'gr-full', 'w-which');
total.classList.add('w-total');
which.node.setAttribute('aria-label', tr`單字或句子`);
const out = btn(tr`匯出`, () => openExport({ what: ['words', 'sentences'] }));
top.append(title, which.node, total, undoer, bin, out, choose, ...go.all);
go.count();
[...[...go.all].reverse(), choose, out, bin, undoer].forEach((b, i) => b.classList.add(`w-r${i + 1}`)); // 從右邊數第幾格，藏起來一顆別的也不會動
if (from) {
  const back = btn(tr`回到書裡`, () => { location.href = `/read/${from}`; });
  back.classList.add('w-r8');
  top.classList.add('w-eight');
  top.append(back);
}
const find = el('input', 'gr-input w-find');
find.type = 'search';
find.placeholder = tr`搜尋單字或中文`;
find.setAttribute('aria-label', tr`搜尋單字或中文`);
const books = el('select', 'gr-input w-by');
books.setAttribute('aria-label', tr`依書篩選`);
const kind = el('select', 'gr-input');
kind.setAttribute('aria-label', tr`依進度篩選`);
kind.append(...Object.entries(STATES).map(([v, [t]]) => new Option(t, v)));
kind.addEventListener('change', () => draw());
// 單詞本裡有兩種以上的語言才需要
const tongue = el('select', 'gr-input w-tongue');
tongue.setAttribute('aria-label', tr`依語言篩選`);
tongue.hidden = true;
tongue.addEventListener('change', () => draw());
const order = el('select', 'gr-input w-order');
order.setAttribute('aria-label', tr`排序`);
order.append(...[['recent', tr`最近查過`], ['most', tr`常查的在前`], ['letter', tr`字母順序`]].map(([v, text]) => new Option(text, v)));
order.value = sort;
order.addEventListener('change', () => { sort = order.value; draw(); });
tools.append(find, tongue, books, kind, order);
// 選取時，搜尋與篩選照樣能用：先篩出常見字，再全選、一次處理
const batch = el('div', 'gr-cells w-batch'), many = el('span', ''), acts = [
  btn(tr`全選`, () => { const all = shown.every((w) => picked.has(w.id)); for (const w of shown) all ? picked.delete(w.id) : picked.add(w.id); mark(); }),
  btn(tr`已經會了`, () => handle('known', tr`不再考`, 'learn')), btn(tr`還要複習`, () => handle('learn', tr`會再考`, 'known')), btn(tr`移除`, () => handle('remove', tr`已移除`, 'restore'))];
many.setAttribute('role', 'status');
batch.hidden = true;
batch.append(many, ...acts);
const list = el('ul', 'gr-box gr-list w-list'), empty = el('div', 'w-empty'), end = el('div'), toast = toaster();
const day = (t) => { const d = new Date(t * 1000); return `${d.getFullYear() === new Date().getFullYear() ? '' : `${d.getFullYear()}/`}${d.getMonth() + 1}/${d.getDate()}`; };
const kept = new SentenceTab({ total, undoer, toast, day, changed: () => { if (tab) buttons(); } });
let tab = null; // 現在看的是〔句子〕時＝kept，看單字時是 null
head.append(top);
empty.hidden = true;
app.append(head, end);
document.body.append(toast.node);
find.addEventListener('input', () => draw());
books.addEventListener('change', () => draw());
new IntersectionObserver(([e]) => { if (e.isIntersecting) (tab ?? { more }).more(); }, { rootMargin: '600px' }).observe(end);

// ---- 清單 ----
function bookList() {
  const was = books.value, seen = new Map();
  for (const w of words) for (const b of w.books) seen.set(String(b.id), b.title || tr`沒有書名`);
  books.replaceChildren(new Option(tr`全部的書`, ''), ...[...seen].sort((a, b) => a[1].localeCompare(b[1])).map(([id, t]) => new Option(t, id)));
  books.value = seen.has(was) ? was : '';
}

function tongueList() {
  const was = tongue.value, seen = [...new Set(words.map((w) => w.lang))];
  tongue.replaceChildren(new Option(tr`全部語言`, ''), ...seen.map((c) => [langName(c), c]).sort((a, b) => a[0].localeCompare(b[0])).map(([n, c]) => new Option(n, c)));
  tongue.value = seen.includes(was) ? was : '';
  tongue.hidden = seen.length < 2;
  tools.classList.toggle('w-many', !tongue.hidden);
}

function draw() {
  const q = find.value.trim().toLowerCase(), book = books.value, [, fits] = STATES[kind.value];
  shown = words.filter((w) => (!q || w.word.toLowerCase().includes(q) || w.zh.toLowerCase().includes(q)) && (!book || w.books.some((b) => String(b.id) === book)) && (!tongue.value || w.lang === tongue.value) && fits(w)).sort(SORTS[sort]);
  if (!tab) total.textContent = shown.length === words.length ? tr`${words.length} 個` : tr`${words.length} 個裡的 ${shown.length} 個`;
  list.replaceChildren();
  drawn = 0;
  more();
  list.hidden = !shown.length;
  tools.hidden = !words.length;
  buttons();
  if (picked) mark();
  empty.hidden = !!shown.length;
  if (!shown.length) {
    empty.replaceChildren(...(words.length
      ? [el('p', 'gr-t-sec', tr`沒有符合的單字`), el('p', 'gr-sm', tr`換個字找，或把篩選改回「全部」。`)]
      : [el('p', 'gr-t-sec', tr`還沒有單字`), el('p', 'gr-sm', tr`讀書時點一下不懂的字，就可以加進來。`)]));
  }
}
function more() {
  const part = shown.slice(drawn, drawn + CHUNK);
  drawn += part.length;
  list.append(...part.map(row));
}

function row(w) {
  const li = el('li'), item = el('div', 'gr-item'), b = el('button', 'gr-item-press w-row');
  b.type = 'button';
  const book = w.books[0]?.title ?? w.list ?? '';
  b.append(el('span', 'w-word', w.word), el('span', '', w.zh || tr`等模型解釋`), el('span', 'gr-sm w-book', w.books.length > 1 ? tr`${book} 等 ${w.books.length} 本` : book),
    el('span', 'gr-sm w-num w-day', day(w.added_at)), el('span', 'gr-sm w-num w-times', w.clicks ? tr`查過 ${w.clicks} 次` : ''), level(w.left, w.state === 'known'));
  item.append(b);
  li.append(item);
  li.classList.toggle('w-known', w.state === 'known');
  li.toggleAttribute('data-quiet', w.state === 'known');
  if (picked) { b.setAttribute('role', 'checkbox'); b.setAttribute('aria-checked', String(picked.has(w.id))); b.addEventListener('click', (e) => tick(w, e.shiftKey)); return li; }
  b.setAttribute('aria-expanded', 'false');
  b.addEventListener('click', () => toggle(w, li, b));
  // 一個動作就移除，不用先選取；按錯了有〔復原〕與回收桶
  item.append(icon('trash', tr`移除 ${w.word}`, () => drop(w)));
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
  other?.parentNode.querySelector('.w-row').setAttribute('aria-expanded', 'false');
  other?.remove();
  opened = w.id;
  b.setAttribute('aria-expanded', 'true');
  const box = el('div', 'w-more'), line = el('div', 'gr-row'), about = el('span', 'w-grow');
  about.append(...(w.ipa ? [ipa(w.ipa), '　'] : []), el('span', 'gr-sm', [w.from_model && w.zh ? tr`中文是模型解釋的` : '', when(w)].filter(Boolean).join('　')));
  line.append(about,
    w.state === 'known' ? btn(tr`還要複習`, () => handle('learn', tr`會再考`, 'known', [w])) : btn(tr`已經會了`, () => handle('known', tr`不再考`, 'learn', [w])), btn(tr`移除`, () => handle('remove', tr`已移除`, 'restore', [w])));
  box.append(line);
  li.append(box);
  fill(w, box);
}

async function fill(w, box) {
  let clicks;
  try { ({ clicks } = await api('GET', `/api/words/${w.id}`)); } catch (e) { box.append(el('div', 'gr-is-bad', e.message)); return; }
  for (const x of box.querySelectorAll('.w-seen')) x.remove();
  if (!clicks.length) box.append(el('div', 'w-seen', tr`這個字是從單字表來的，讀書時還沒查過。`));
  for (const c of clicks) {
    const one = el('div', 'w-seen'), en = el('div', 'w-en');
    marked(en, c.shown, c.surface);
    one.append(en);
    one.append(c.zh ? el('div', 'w-zh', homeText(c.zh)) : el('div', 'w-zh gr-sm', tr`中文等模型有空時補上`));
    if (c.sense) one.append(el('div', 'gr-sm', tr`這裡的意思：${homeText(c.sense)}`));
    const line = el('div', 'gr-row'), go = btn(tr`到書裡看`, () => { location.href = `/read/${c.book_id}#cfi=${encodeURIComponent(c.cfi)}`; });
    setOff(go, !c.on_shelf || !c.cfi, c.on_shelf ? tr`沒有記到位置` : tr`這本書不在書架上，加回書架就能看`);
    line.append(el('span', 'gr-sm', [c.title, c.chapter, c.level || tr`原文`, moment(c.at), c.times > 1 ? tr`點過 ${c.times} 次` : ''].filter(Boolean).join('　')), go);
    one.append(line);
    box.append(one);
  }
}
/** 句子裡把那個字標出來。 */
const marked = (node, text, word) => dressed(node, text, word, (w) => el('mark', '', w));
/** 複習到哪裡了。 */
function when(w) {
  if (w.state === 'due') return tr`該複習了`;
  return w.state === 'learning' ? tr`下次複習 ${day(w.due)}` : w.state === 'new' ? tr`還沒開始複習` : '';
}

// ---- 選取好幾個 ----
/** 單字、句子換一頁：上面那一排按鈕不動，下面換掉。各自的搜尋、篩選、選取都留著。 */
async function turn(v) {
  const next = v ? kept : null;
  if (next !== tab) document.querySelector('.gr-toast')?.isConnected && toast.hide();
  tab = next;
  which.set(v);
  history.replaceState(null, '', `${location.pathname}${location.search}${v ? '#sentences' : ''}`);
  for (const n of [tools, batch, list, empty, kept.tools, kept.batch, kept.list, kept.empty]) n.remove();
  head.append(...(tab ? [kept.tools, kept.batch] : [tools, batch]));
  end.before(...(tab ? [kept.list, kept.empty] : [list, empty]));
  (tab ?? { remember }).remember();
  if (tab) { await script; await kept.load(); } else await load();
}
/** 沒有東西就沒有〔複習〕〔選取〕。 */
function buttons() {
  choose.hidden = !(tab ? kept.items : words).length;
  choose.textContent = (tab ? kept.picked : picked) ? tr`取消` : tr`選取`;
}
function choosing(on) {
  const set = on ? new Set() : null;
  tab ? kept.pick(set) : pick(set);
  buttons();
}
function pick(set) {
  picked = set;
  anchor = null;
  opened = null;
  batch.hidden = !set;
  keepScroll(draw);
}
function tick(w, range) {
  const at = shown.indexOf(w), from = range && anchor ? shown.findIndex((x) => x.id === anchor) : at, on = !picked.has(w.id);
  for (const x of shown.slice(Math.min(at, from < 0 ? at : from), Math.max(at, from) + 1)) on ? picked.add(x.id) : picked.delete(x.id);
  anchor = w.id;
  mark();
}
function mark() {
  many.textContent = tr`已選 ${picked.size} 個`;
  acts[0].textContent = shown.length && shown.every((w) => picked.has(w.id)) ? tr`全不選` : tr`全選`;
  for (const b of acts.slice(1)) setOff(b, !picked.size, tr`先點選單字`);
  [...list.children].forEach((li, i) => li.querySelector('.w-row').setAttribute('aria-checked', String(picked.has(shown[i].id))));
}

// ---- 移除、已經會了：一個或一次好幾個，都能復原 ----
const done = []; // 做過的事，最近的在最後；〔復原〕一次退一步
function remember() {
  const last = done.at(-1);
  setOff(undoer, !last, tr`還沒有可以復原的動作`);
  if (last) undoer.title = tr`復原：${last.text}（Ctrl+Z）`;
}
async function undo() {
  const last = done.pop();
  if (!last) return;
  try {
    const { count } = await api('POST', '/api/words/state', { ids: last.ids, do: last.undoing });
    await load();
    toast.say(count ? tr`已復原：${last.text}` : tr`回收桶裡已經沒有這個字了`);
  } catch (e) { done.push(last); toast.say(tr`沒有復原：${e.message}`); }
  remember();
}
addEventListener('keydown', (e) => {
  if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== 'z') return;
  if (e.target.matches?.('input') || document.querySelector('dialog[open]')) return; // 正在打字時，Ctrl+Z 是復原打的字
  e.preventDefault();
  tab ? tab.undo() : undo();
});
/** 移除一列。用鍵盤按的話，焦點移到下一列的同一顆，可以接著按。 */
async function drop(w) {
  const at = shown.indexOf(w), keys = document.activeElement?.matches('.gr-item>.gr-icon');
  await handle('remove', tr`已移除`, 'restore', [w]);
  if (keys) (list.children[Math.min(at, list.children.length - 1)]?.querySelector('.gr-item>.gr-icon') ?? undoer).focus();
}
async function handle(what, text, undoing, which = null) {
  const ids = which ? which.map((w) => w.id) : [...picked];
  try {
    await api('POST', '/api/words/state', { ids, do: what });
    opened = null;
    if (picked) picked.clear();
    await load();
    const name = ids.length === 1 ? (which?.[0] ?? words.find((w) => w.id === ids[0]))?.word : '';
    const said = `${text} ${name || tr`${ids.length} 個字`}`;
    done.push({ ids, undoing, text: said });
    remember();
    toast.say(said, { button: btn(tr`復原`, undo) });
  } catch (e) { toast.say(tr`沒有存到：${e.message}`); }
}
// ---- 回收桶 ----
async function openBin() {
  let gone;
  try { gone = await read('/api/words/removed'); } catch (e) { toast.say(e.message); return; }
  const box = dialog(tr`回收桶`), line = el('div', 'gr-row w-bin'), wrong = el('div', 'gr-sm gr-is-bad'), rows = el('ul', 'gr-box gr-list');
  const clear = btn(tr`清空`, () => sure(true));
  wrong.setAttribute('role', 'status');
  /** 清空前問一次：這是唯一救不回來的動作。 */
  function sure(ask) {
    if (!gone.length) line.replaceChildren(el('span', 'gr-sm', tr`回收桶是空的。移除的單字會在這裡放 30 天。`));
    else if (!ask) line.replaceChildren(el('span', 'gr-sm', tr`${gone.length} 個，放 30 天後自動刪除`), clear);
    else {
      const acts = el('div', 'gr-row'), no = btn(tr`取消`, () => { sure(false); clear.focus(); });
      acts.append(btn(tr`永久刪除`, () => act('purge', gone.map((w) => w.id))), no);
      line.replaceChildren(el('span', '', tr`${gone.length} 個字刪掉就救不回來了。`), acts);
      no.focus();
    }
  }
  async function act(what, ids) {
    try {
      const { count } = await api('POST', '/api/words/state', { ids, do: what });
      wrong.textContent = what === 'restore' && !count ? tr`這個字已經永久刪除了。` : '';
      gone = await read('/api/words/removed');
      // 已經還原或永久刪掉的，〔復原〕不用再退那一步
      for (let i = done.length; i--;) if (done[i].undoing === 'restore' && !done[i].ids.some((id) => gone.some((w) => w.id === id))) done.splice(i, 1);
      remember();
      toast.hide();
      draw();
      load();
    } catch (e) { wrong.textContent = e.message; }
  }
  function draw() {
    sure(false);
    rows.hidden = !gone.length;
    rows.replaceChildren(...gone.map((w) => {
      const li = el('li'), item = el('div', 'gr-item'), what = el('div', 'w-gone'), days = Math.max(1, Math.ceil((w.until - Date.now() / 1000) / 86400));
      what.append(el('span', 'w-word', w.word), el('span', 'w-mean', w.zh), el('span', 'gr-sm', tr`剩 ${days} 天`));
      const again = btn(tr`復原`, () => act('restore', [w.id]));
      again.setAttribute('aria-label', tr`復原 ${w.word}`);
      item.append(what, again);
      li.append(item);
      return li;
    }));
  }
  draw();
  box.node.append(wrong, line, rows);
  box.open();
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
    words = await read('/api/words');
    bookList();
    tongueList();
    keepScroll(draw);
  } catch (e) {
    console.error('[gr]', e);
    list.hidden = true;
    empty.hidden = false;
    empty.replaceChildren(el('p', 'gr-t-sec', tr`讀不到單詞本`), el('p', 'gr-sm', e.code ? e.message : tr`小程式沒有在執行，開啟後重新整理。`));
  }
}
turn(location.hash === '#sentences' ? 'sentences' : '');
addEventListener('pageshow', (e) => { if (e.persisted) (tab ?? { load }).load(); }); // 從書裡按上一頁回來

// 開著這一頁，模型閒著時就會補句子的中文；補好一句就更新
let again = 0;
live((e) => {
  if (e.type !== 'answer') return;
  clearTimeout(again);
  again = setTimeout(async () => {
    if (tab) { if (kept.items.some((s) => !s.zh && !s.same)) kept.load(); return; }
    try { words = await read('/api/words'); } catch { return; }
    const w = words.find((x) => x.id === opened), box = list.querySelector('.w-more');
    if (w && box) fill(w, box);
    for (const x of words) {
      const cell = x.zh && x.from_model && [...list.querySelectorAll('.w-row')].find((b) => b.firstChild.textContent === x.word)?.children[1];
      if (cell) cell.textContent = x.zh;
    }
  }, 300);
}, (text) => toast.say(text));
