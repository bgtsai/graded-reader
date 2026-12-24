// 選書頁：我的書架、全部書籍（Calibre）、搜尋、語言、排序、加入書籍。
import { btn, dialog, el, icon, scale, seg, setOff, toaster } from '/ui/gr-ui.js';
import { authors, locale, tr } from '/ui/text.js';
import { api } from './reader/store.js';
import { live } from './live.js';
import { openLan } from './lan.js';
import { openProgram } from './program.js';
import { prepAll } from './prep.js';
import { enough, forced, opensPlain } from './plain.js';
import { langName, langSelect, openReady, readyBox, readyOf } from './ready.js';
import { followScheme } from './theme.js';

const CHUNK = 60;           // 一次畫這麼多本，捲到底再畫下一批
const LOOK_AGAIN_MS = 3000; // 書庫很慢，過一下再問
const by = new Intl.Collator(locale, { numeric: true, sensitivity: 'base' });
const SORTS = {
  added: (a, b) => b.added - a.added || b.id - a.id,
  title: (a, b) => by.compare(a.title_sort, b.title_sort),
  author: (a, b) => by.compare(a.author_sort, b.author_sort) || by.compare(a.title_sort, b.title_sort),
};
const LOCKED = tr`這本書有加密（DRM），打不開。`;
const app = document.getElementById('app');
let shelf = [], all = null, shown = [], drawn = 0, problem = null, reading = null, sort = 'added', lang = 'eng', packs = [], engine = { state: 'stopped', message: '' }, prep = { state: 'off', books: {} }, program = null;

followScheme(document.body);
const packOf = (code) => packs.find((p) => p.code === code); // 有哪些書的語言：{ code, name, levels, level 平常看的那一級 }

// ---- 上方 ----
const head = el('header', 's-head'), top = el('div', 's-line'), tools = el('div', 's-line'), toast = toaster();
const file = el('input');
file.type = 'file';
file.accept = '.epub,application/epub+zip';
file.multiple = true;
file.hidden = true;
const openBtn = btn(tr`加入書籍`, () => file.click());
openBtn.classList.add('gr-end');
const others = btn(tr`其他裝置`, () => settings(openLan)); // 只有在電腦上才有
others.hidden = true;
const review = btn(tr`複習`, () => { location.href = '/review'; });
const countReview = () => api('GET', '/api/review/count').then(({ due, new: fresh }) => { review.textContent = due + fresh ? tr`複習 ${due + fresh}` : tr`複習`; }).catch(() => {}); // 只是按鈕上的數字；換頁時會被瀏覽器切斷
top.append(el('h1', 'gr-t-page', tr`書架`), openBtn, review, btn(tr`單詞本`, () => { location.href = '/words'; }), others, btn(tr`設定`, () => settings()), file);
const find = el('input', 'gr-input gr-w5');
find.type = 'search';
find.placeholder = tr`搜尋書名、作者、系列`;
find.setAttribute('aria-label', tr`搜尋書名、作者、系列`);
const langs = el('select', 'gr-input gr-w3');
langs.setAttribute('aria-label', tr`語言`);
const order = seg([['added', tr`最近`], ['title', tr`書名`], ['author', tr`作者`]], sort, (v) => { sort = v; keep({ shelf_sort: v }); drawAll(); });
order.node.setAttribute('aria-label', tr`排序`);
order.node.classList.add('gr-end');
tools.append(find, langs, order.node);
head.append(top, tools);

function part(title) {
  const sec = el('section', 's-part'), row = el('div', 'gr-row gr-start'), count = el('span', 'gr-sm'), note = el('div', 's-note'), grid = el('div', 's-grid');
  row.append(el('h2', 'gr-t-sec', title), count);
  sec.append(row, note, grid);
  return { sec, count, note, grid };
}
const mine = part(tr`我的書架`), rest = part(tr`全部書籍`), end = el('div'), drop = el('div', 's-drop gr-t-page', tr`放開就加入書架`);
drop.hidden = true;
app.append(head, mine.sec, rest.sec, end);
document.body.append(toast.node, drop);
find.addEventListener('input', () => { drawShelf(); drawAll(); });
langs.addEventListener('change', () => { lang = langs.value; keep({ shelf_lang: lang }); drawAll(); });
const near = new IntersectionObserver(([e]) => { if (e.isIntersecting) more(); }, { rootMargin: '900px' });
const keep = (d) => api('PUT', '/api/settings', d).catch((e) => console.error('[gr] 沒有存到', e));

// ---- 一本書 ----
/** 開書或上下架時整格先鎖住，連按不會送兩次。 */
async function busy(node, fn) {
  if (node.dataset.busy) return;
  node.dataset.busy = '1';
  try { await fn(); } catch (e) { toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`); } finally { delete node.dataset.busy; }
}
/** 封面下面的一列：左邊名稱、右邊內容（gr-facts）。只有一句話就占整列，什麼都沒有也留著位置，別的列才不會跳。 */
function fact(cls, ...cells) {
  const e = el('div', `gr-fact ${cls}`);
  e.append(...cells.map((x) => (typeof x === 'string' ? el('span', 'gr-line1', x) : x)));
  return e;
}
/** 原文大概是哪一級。 */
const gradeLine = (grade) => fact('s-grade gr-band', ...(grade ? [tr`原文`, scale(packOf('en').levels, grade.at, tr`原文`, tr`這是估計：看用字多難、句子多長，沒有真的讀過`)] : []));
const told = new Map(), gradeOf = (b) => told.get(`b${b.id}`) ?? b.grade;
function graded({ book, row, grade }) {
  told.set(book ? `b${book}` : row, grade); // 清單可能還在路上，拿到的是算好以前的
  document.querySelector(book ? `[data-book="${book}"] .s-grade` : `[data-row="${row}"] .s-grade`)?.replaceWith(gradeLine(grade));
  for (const show of [entries.get(book), blocks.get(book)?.show]) show?.();
}
/** onPick(用鍵盤按的嗎)：看 click 的 detail，不用 :focus-visible，iOS 15.4 以前的 Safari 不認得，matches() 會丟例外。
    pick：封面右上角。add 加到書架／in 已經在書架上，只是記號／out 移到回收桶。 */
const PICKS = { add: ['plus', (t) => tr`加入書架 ${t}`, tr`加入書架`], in: ['check', (t) => tr`${t} 已經在書架上`, tr`已經在書架上`], out: ['trash', (t) => tr`從書架移除 ${t}`, tr`從書架移除`] };
function tile({ book, title, author, series = '', cover, mine, pick: kind, ready, row, grade }, onOpen, onPick) {
  const node = el('div', 'gr-book');
  if (book) node.dataset.book = book;
  if (row) node.dataset.row = row;
  const face = el('button', 'gr-cover', title);
  face.type = 'button';
  face.setAttribute('aria-label', tr`閱讀 ${title}`);
  face.title = [title, authors(author), series].filter(Boolean).join('\n');
  face.addEventListener('click', () => busy(node, onOpen));
  if (cover) {
    const img = el('img');
    img.loading = 'lazy'; // 要在 src 之前設，不然會先開始載入
    img.alt = '';
    img.addEventListener('error', () => img.remove()); // 沒有封面就露出下面的書名
    img.src = cover;
    face.append(img);
  }
  const [picture, label, hint] = PICKS[kind], pick = icon(picture, label(title), (e) => busy(node, () => onPick(e.detail === 0)), `gr-pick gr-pick-${kind}`);
  if (kind === 'in') setOff(pick, true, hint); else pick.title = hint;
  node.append(face, pick, el('div', 'gr-name', title));
  if (!mine) node.append(el('div', 'gr-sm gr-line1', authors(author) || '　'));
  const facts = el('div', mine ? 'gr-facts gr-tile' : 'gr-facts');
  facts.append(gradeLine(told.get(book ? `b${book}` : row) ?? grade), ...(mine ?? [])); // 由上到下：這本書本身、讀到哪裡、怎麼讀（下面接著準備了什麼）
  if (mine) facts.dataset.rows = '3';
  node.append(facts);
  if (ready) node.append(ready);
  return node;
}

function openBook(b) {
  if (b.info.kind === 'drm') { toast.say(LOCKED); return; }
  location.href = `/read/${b.id}`;
}
/** 讀到哪裡：色帶跟數字放同一列。 */
function reached(b) {
  if (b.info.kind === 'drm') return fact('s-read');
  const at = b.position ? (b.position.fraction ?? 0) * 100 : 0, much = el('div', 'gr-much'), bar = el('div', 'gr-bar'), full = el('span');
  much.title = b.position ? tr`讀到 ${Math.round(at)}%` : tr`還沒讀`;
  full.style.width = `${at}%`;
  bar.append(full);
  much.append(bar, el('span', '', b.position ? `${Math.round(at)}%` : '—'));
  return fact('s-read', tr`讀到`, much);
}
/** 用哪個難度打開。選了只影響這一本；沒選過的跟著〔我的書架〕旁邊的預設，原文已經夠簡單的就是原文（plain.js）。 */
const entries = new Map(); // 書號 → 重新寫對：分級剛算好、改了要準備什麼
function entering(b) {
  if (b.info.kind === 'drm') return fact('s-enter', tr`有加密，打不開`);
  if (b.info.kind === 'picture') return fact('s-enter', tr`圖片書`);
  const pick = el('select', 'gr-input gr-small');
  if (b.pack) {
    const { levels, code } = b.pack, { level } = packOf(code) ?? b.pack, usual = new Option('', '');
    pick.append(usual, ...levels.map((l) => new Option(l, l)), new Option(tr`原文`, 'original'));
    const show = () => {
      const grade = gradeOf(b), choice = prep.detail?.[b.id], of = (lv, view) => opensPlain({ pack: b.pack, grade, level: lv, view, choice });
      const text = of(level) ? tr`預設 原文` : tr`預設 ${level}`;
      if (usual.text !== text) usual.text = text;
      // 選單寫的就是打開會看到的
      const now = b.view === 'original' || (b.level && of(b.level, b.view)) ? 'original' : b.level ?? (b.view && enough(b.pack, grade, level) && !forced(choice, level) ? level : '');
      if (pick.value !== now) pick.value = now;
    };
    entries.set(b.id, show);
    show();
    pick.setAttribute('aria-label', tr`用哪個難度打開 ${b.title}`);
    pick.title = tr`用哪個難度打開，只影響這一本`;
    pick.addEventListener('change', () => {
      const v = pick.value, was = { level: b.level, view: b.view }, now = v === 'original' ? { view: 'original' } : { level: v || null, view: v ? 'rewrite' : null };
      Object.assign(b, now); // 先記著，還沒存好就重畫也不會變回去
      show();
      api('PUT', `/api/books/${b.id}/state`, now).catch((e) => { Object.assign(b, was); drawShelf(); toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`); });
    });
    return fact('s-enter', tr`打開`, pick);
  }
  if (packs.length > 1) { // 看不出語言、標錯的：讓使用者選
    const which = langSelect([{ code: '', name: tr`選語言` }, ...packs], '');
    which.classList.replace('gr-w3', 'gr-small');
    which.setAttribute('aria-label', tr`${b.title} 是哪種語言`);
    which.addEventListener('change', () => speaks(b, which.value));
    return fact('s-enter', tr`語言`, which);
  }
  return fact('s-enter', tr`沒有語言包`);
}

/** 改一本書的語言：級數、做好的內容都跟著換成那種語言的，原本的留著，改回來就會再出現。 */
const speaks = (b, code) => api('PUT', `/api/books/${b.id}/state`, { lang: code }).then(loadShelf).catch((e) => toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`));
/** 封面下面那一塊：準備了哪幾種、各做了多少。 */
const blocks = new Map();
function ready(b) {
  if (b.info.kind !== 'text' || !b.pack) return null;
  const box = readyBox(b.title, b.pack, () => prep.detail?.[b.id] && choose(b), (run) => (run && engine.source && !prep.detail[b.id].kinds.length ? choose(b) : api('PUT', `/api/books/${b.id}/prep`, { run }).then(took).catch((e) => toast.say(e.message))),
    () => api('PUT', `/api/books/${b.id}/prep`, { first: true }).then(took).catch((e) => toast.say(e.message))); // 外部 API 要錢，還沒選過的先選
  blocks.set(b.id, { show: () => box.show(readyOf(prep, b.id, b.pack)) });
  blocks.get(b.id).show();
  return box.node;
}
const took = (p) => { if (p.n >= (prep.n ?? 0)) { prep = p; readies(); } }; // 按了之後的回應可能比後來推的還晚到，舊的不要蓋掉新的
const choose = (b) => settings((o) => openReady(b, { ...o, prep: () => prep, here, onPrep: took, langs: packs, onLang: (code) => speaks(b, code) }));
const whole = prepAll(took, (text) => toast.say(text));
mine.note.before(whole.node);
const bin = btn(tr`回收桶`, () => openBin());
/** 平常用哪個難度打開：書架上有幾種語言的書就有幾個，只有一種時不寫語言。 */
const usuals = el('span', 'gr-row gr-end s-usuals');
function drawUsual() {
  const used = packs.filter((p) => shelf.some((b) => b.pack?.code === p.code)), list = used.length ? used : [packOf('en')].filter(Boolean);
  usuals.replaceChildren(...list.map((p) => {
    const usual = el('select', 'gr-input s-usual'), name = list.length > 1 ? p.name : tr`預設`;
    usual.append(...p.levels.map((l) => new Option(`${name} ${l}`, l)));
    usual.value = p.level;
    usual.setAttribute('aria-label', list.length > 1 ? tr`${p.name}書預設用哪個難度打開` : tr`預設用哪個難度打開`);
    usual.title = tr`沒有單獨選過的書，用這個難度打開`;
    usual.addEventListener('change', () => { p.level = usual.value; keep({ levels: Object.fromEntries(packs.map((x) => [x.code, x.level])) }); drawShelf(); });
    return usual;
  }));
}
mine.count.after(usuals, bin);
const readies = () => { whole.show(prep, blocks.size > 0); for (const box of blocks.values()) box.show(); for (const show of entries.values()) show(); };

function drawShelf() {
  blocks.clear();
  entries.clear();
  drawUsual();
  const list = shelf.filter((b) => matches(b.title, b.author));
  mine.grid.replaceChildren(...list.map((b) => tile({ ...b, book: b.id, pick: 'out', cover: `/api/books/${b.id}/cover`, mine: [reached(b), entering(b)], ready: ready(b) }, () => openBook(b), (keys) => remove(b, keys))));
  whole.show(prep, blocks.size > 0);
  mine.count.textContent = shelf.length ? count(list.length, shelf.length) : '';
  mine.note.replaceChildren();
  if (!shelf.length) mine.note.append(el('p', 'gr-sm', tr`還沒有書。點下面任何一本就能開始讀，也可以按〔加入書籍〕，或把 EPUB 拖進這個視窗。`));
  mine.sec.hidden = !list.length && !!shelf.length;
  nothing();
}
const count = (n, total) => (n === total ? tr`${total.toLocaleString()} 本` : tr`${total.toLocaleString()} 本裡的 ${n.toLocaleString()} 本`);
const plain = (s) => (s ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase(); // Brontë 打 bronte 也找得到
function matches(...where) {
  const text = plain(where.join(' '));
  return plain(find.value).split(/\s+/).every((w) => text.includes(w));
}

// ---- 全部書籍 ----
function langList() {
  const seen = new Set(all.flatMap((b) => b.langs));
  seen.delete('eng');
  langs.replaceChildren(new Option(tr`英文（含沒標語言的）`, 'eng'), new Option(tr`全部語言`, ''), ...[...seen].map((c) => [langName(c), c]).sort((a, b) => by.compare(a[0], b[0])).map(([n, c]) => new Option(n, c)));
  if (![...langs.options].some((o) => o.value === lang)) lang = 'eng';
  langs.value = lang;
}
function drawAll({ stay = false } = {}) {
  const y = scrollY, n = drawn;
  rest.grid.replaceChildren();
  drawn = 0;
  langs.hidden = order.node.hidden = !all?.length;
  if (all) {
    const inLang = all.filter((b) => !lang || b.langs.includes(lang) || (lang === 'eng' && !b.langs.length));
    shown = inLang.filter((b) => matches(b.title, b.author, b.series)).sort(SORTS[sort]);
    rest.count.textContent = count(shown.length, inLang.length);
  } else { shown = []; rest.count.textContent = ''; }
  rest.note.replaceChildren(...(problem ? trouble() : reading !== null && all ? [el('p', 'gr-sm', tr`正在看資料夾裡的書${reading ? tr`，還有 ${reading.toLocaleString()} 個檔` : ''}`)] : !all ? [el('p', 'gr-sm', tr`正在讀書庫`)] : !all.length ? [el('p', 'gr-sm', tr`這個書庫裡沒有 EPUB 的書。`)] : []));
  more();
  if (stay) { while (drawn < Math.min(n, shown.length)) more(); scrollTo(0, y); }
  nothing();
}
function trouble() {
  const text = el('p', problem.code === 'library_none' ? '' : 'gr-is-bad', problem.code === 'library_none' ? (others.hidden ? tr`在電腦上` : '') + tr`選好 Calibre 書庫，或一個放 EPUB 的資料夾，裡面的書就會列在這裡。` : problem.message);
  return [text, ...(others.hidden ? [] : [btn(tr`設定書庫`, () => settings(openProgram, 'library'))]), ...(problem.code === 'library_none' ? [] : [btn(tr`再試一次`, () => loadAll())])];
}
function nothing() {
  const none = !!find.value.trim() && !!all?.length && !shown.length;
  if (none && !rest.note.childElementCount) rest.note.append(el('p', 'gr-sm', lang ? tr`沒有符合的書。換個字找，或把語言改成「全部語言」。` : tr`沒有符合的書，換個字找。`));
  // 書架有找到、書庫沒有：不用另外佔一塊
  rest.sec.hidden = none && !mine.sec.hidden && !!shelf.length;
}
function more() {
  const now = shown.slice(drawn, drawn + CHUNK);
  drawn += now.length;
  rest.grid.append(...now.map((b) => tile({ ...b, row: b.id, pick: b.book_id ? 'in' : 'add', cover: b.has_cover ? `/api/calibre/books/${b.id}/cover` : '' },
    async () => openBook(shelf.find((x) => x.id === b.book_id) ?? await put(b)),
    () => put(b).then(() => toast.say(tr`已加入 ${b.title}`)))));
  // 只有「靠近／離開」改變時才會通知：畫完一批還是很近（螢幕很大、一開始就捲到底）要重新問一次
  near.unobserve(end);
  if (drawn < shown.length) near.observe(end);
}

// ---- 上架、下架 ----
async function put(b) {
  const got = await api('POST', '/api/shelf', { calibre_id: b.id }), row = all?.find((x) => x.id === b.id);
  if (row) row.book_id = got.id;
  await loadShelf();
  return got;
}
/** 一個動作就移除，不先問：書檔在回收桶留 30 天。用鍵盤按的話，焦點移到下一本的同一顆。 */
async function remove(b, keys) {
  const at = [...mine.grid.children].findIndex((x) => x.dataset.book === String(b.id));
  await api('DELETE', `/api/shelf/${b.id}`);
  await loadShelf();
  if (keys) (mine.grid.children[Math.min(at, mine.grid.children.length - 1)]?.querySelector('.gr-pick') ?? bin).focus();
  toast.say(tr`已移到回收桶：${b.title}`, { ms: 10000, button: btn(tr`復原`, async () => { toast.hide(); try { await back(b.id); } catch (e) { toast.say(e.message); } }) });
}
async function back(id) {
  await api('POST', `/api/shelf/${id}/restore`);
  await loadShelf();
}

// ---- 回收桶 ----
async function openBin() {
  if (document.querySelector('dialog[open]')) return;
  let gone;
  const read = async () => { ({ books: gone } = await api('GET', '/api/shelf/removed')); };
  try { await read(); } catch (e) { toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`); return; }
  toast.hide();
  const box = dialog(tr`回收桶`), line = el('div', 'gr-row s-bin'), kept = el('p', 'gr-sm s-kept', tr`讀到哪裡、書籤、做好的改寫都不會刪。書檔刪了之後，再加入同一本書也會接回來。`), wrong = el('div', 'gr-sm gr-is-bad'), rows = el('ul', 'gr-box gr-list');
  const clear = btn(tr`清空`, () => sure(true));
  wrong.setAttribute('role', 'status');
  function sure(ask) {
    if (!gone.length) line.replaceChildren(el('span', 'gr-sm', tr`回收桶是空的。從書架移除的書會在這裡放 30 天。`));
    else if (!ask) line.replaceChildren(el('span', 'gr-sm', tr`${gone.length} 本，放 30 天後刪掉書檔`), ...(here ? [clear] : []));
    else {
      const acts = el('div', 'gr-row'), no = btn(tr`取消`, () => { sure(false); clear.focus(); });
      acts.append(btn(tr`刪除`, () => act('DELETE', '/api/shelf/removed')), no);
      line.replaceChildren(el('span', '', tr`刪掉這 ${gone.length} 本的書檔？`), acts);
      no.focus();
    }
  }
  async function act(how, url) {
    wrong.textContent = '';
    try { await api(how, url); } catch (e) { wrong.textContent = e.message; }
    try { await read(); draw(); await loadShelf(); } catch (e) { wrong.textContent = e.message; }
  }
  function draw() {
    sure(false);
    rows.hidden = kept.hidden = !gone.length;
    rows.replaceChildren(...gone.map((b) => {
      const li = el('li'), item = el('div', 'gr-item'), what = el('div', 's-gone'), text = el('div'), img = el('img'), days = Math.max(1, Math.ceil((b.until - Date.now() / 1000) / 86400));
      img.alt = '';
      img.addEventListener('error', () => { img.style.visibility = 'hidden'; }); // 沒有封面：位置留著，書名才對得齊
      img.src = `/api/books/${b.id}/cover`;
      text.append(el('div', 'gr-line1', b.title), el('div', 'gr-sm gr-line1', [authors(b.author), tr`剩 ${days} 天`].filter(Boolean).join('　')));
      what.append(img, text);
      const again = btn(tr`還原`, () => act('POST', `/api/shelf/${b.id}/restore`));
      again.setAttribute('aria-label', tr`還原 ${b.title}`);
      item.append(what, again);
      li.append(item);
      return li;
    }));
  }
  draw();
  box.node.append(line, wrong, rows, kept);
  box.open();
}

// ---- 加入書籍、拖進來 ----
async function addFiles(files) {
  const list = [...files].filter((f) => /\.epub$/i.test(f.name));
  if (!list.length) { toast.say(tr`只能開 EPUB 檔。`); return; }
  const bad = [];
  let got = null;
  for (const [i, f] of list.entries()) {
    toast.say(list.length > 1 ? tr`正在加入 ${i + 1}／${list.length}` : tr`正在加入 ${f.name}`, { ms: 0 });
    try {
      const r = await fetch('/api/shelf/file', { method: 'POST', body: f, headers: { 'X-Filename': encodeURIComponent(f.name) } }), d = await r.json();
      if (!r.ok) throw Object.assign(new Error(d.message), { code: d.error });
      got = d;
    } catch (e) { bad.push(tr`${f.name}：${e.code ? e.message : tr`沒有傳成功`}`); }
  }
  await loadShelf().catch(() => {});
  if (list.length === 1 && got) { toast.hide(); openBook(got); return; } // 開一個檔就是要讀它
  toast.say([got ? tr`已加入 ${list.length - bad.length} 本` : '', ...bad.slice(0, 3), bad.length > 3 ? tr`還有 ${bad.length - 3} 個沒加入` : ''].filter(Boolean).join('　'), { ms: bad.length ? 12000 : 6000 });
}
file.addEventListener('change', () => { addFiles(file.files); file.value = ''; });
let depth = 0; // 拖過裡面的元素時 enter／leave 會交錯出現，要數
const carrying = (e) => e.dataTransfer?.types.includes('Files') && !document.querySelector('dialog[open]');
addEventListener('dragenter', (e) => { if (carrying(e)) { e.preventDefault(); depth += 1; drop.hidden = false; } });
addEventListener('dragleave', (e) => { if (carrying(e) && (depth -= 1) <= 0) { depth = 0; drop.hidden = true; } });
// 不管放在哪裡都要擋：瀏覽器預設會直接打開那個檔案，把這一頁換掉
addEventListener('drop', (e) => { if (!e.dataTransfer?.types.includes('Files')) return; e.preventDefault(); const ok = carrying(e); depth = 0; drop.hidden = true; if (ok) addFiles(e.dataTransfer.files); });
addEventListener('dragover', (e) => { if (e.dataTransfer?.types.includes('Files')) e.preventDefault(); });

// ---- 讀資料 ----
let shelfRun = 0, allRun = 0, later = 0;
async function loadShelf() {
  const run = shelfRun += 1, { books } = await api('GET', '/api/shelf');
  if (run !== shelfRun) return;
  shelf = books;
  // 只看書號：換過書庫的話，兩個書庫的 calibre_id 會撞號
  const here = new Set(shelf.map((b) => b.id));
  for (const b of all ?? []) if (!here.has(b.book_id)) b.book_id = null;
  drawShelf();
  drawAll({ stay: true });
}
async function loadAll() {
  clearTimeout(later);
  const run = allRun += 1;
  let books = null, bad = null, wrong = [], folder = {};
  try { ({ books, wrong, folder } = await api('GET', '/api/calibre/books')); } catch (e) { bad = e; }
  if (run !== allRun) return;
  all = books;
  if (folder.busy || [bad, ...wrong].some((w) => w?.code === 'library_loading' || w?.code === 'library_busy')) later = setTimeout(loadAll, LOOK_AGAIN_MS);
  reading = folder.busy ? folder.left : null;
  bad ??= wrong[0]; // 兩個書庫其中一個讀不到：另一個照列，上面寫原因
  problem = !bad || bad.code === 'library_loading' ? null : bad.code ? bad : { message: tr`跟小程式連不上，確認它還開著。` };
  if (all) langList();
  drawAll({ stay: true });
}
let opening = false, here = true;
async function settings(open = openProgram, at) {
  if (opening || document.querySelector('dialog[open]')) return;
  opening = true;
  const onClose = () => { program = null; };
  try { program = open === openLan ? await openLan(onClose) : await open({ at, onLibrary: loadAll, engine: () => engine, prep: () => prep, onClose }); } catch (e) { toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`); }
  opening = false;
}

(async () => {
  try {
    const { values, here: local } = await api('GET', '/api/settings');
    here = local;
    others.hidden = !here;
    ({ shelf_sort: sort, shelf_lang: lang } = values);
    packs = (await api('GET', '/api/packs')).books.map((p) => ({ ...p, name: langName(p.code) }));
    order.set(sort);
    await loadShelf();
    countReview();
  } catch (e) {
    console.error('[gr]', e);
    head.hidden = rest.sec.hidden = true;
    mine.note.replaceChildren(el('p', 'gr-is-bad', e.code ? e.message : tr`小程式沒有在執行，開啟後重新整理。`));
    return;
  }
  loadAll();
  const to = /^#set(?:=(\w+))?$/.exec(location.hash); // 從閱讀頁的設定過來：#set=model 直接打開那一類
  if (to) { history.replaceState(null, '', '/'); settings(openProgram, to[1]); }
})();
const again = () => { countReview(); loadShelf().catch((e) => console.error('[gr]', e)); };
addEventListener('pageshow', (e) => { if (e.persisted) { again(); loadAll(); } }); // 從書裡按上一頁回來
document.addEventListener('visibilitychange', () => { if (!document.hidden) again(); }); // 書開在別的分頁，進度可能變了

live((e) => {
  if (e.type === 'hello' || e.type === 'engine') engine = e.type === 'hello' ? e.engine : e;
  if (e.type === 'hello' || e.type === 'prep') {
    if (e.type === 'hello') prep = { n: 0 }; // 重新連上：小程式可能重開過，編號從頭算
    took(e.prep ?? e);
  }
  if (e.type === 'grade') graded(e);
  program?.event?.(e);
}, (text) => toast.say(text));
