// 選書頁：我的書架、全部書籍（Calibre）、搜尋、語言、排序、加入書籍。
import { btn, dialog, el, flag, fold, hint, icon, named, peek, readBand, scale, setOff, toaster, toggle } from '/ui/gr-ui.js';
import { authors, locale, tr } from '/ui/text.js';
import { api } from './reader/store.js';
import { live } from './live.js';
import { openLan } from './lan.js';
import { openProgram } from './program.js';
import { saidBefore } from './setfile.js';
import { prepAll } from './prep.js';
import { opensPlain } from './plain.js';
import { langSelect, openLine, openReady, readyBox, readyOf } from './ready.js';
import { sidesOf, untranslated } from './sides.js';
import { keepOf, kinOf, langName, put as putPage, rewritten, seen, translated, twoOf, twoPick } from './two.js';
import { followScheme } from './theme.js';

const MOST_ROWS = 10;       // 一頁最多選到幾列
const LOOK_AGAIN_MS = 3000; // 書庫很慢，過一下再問
const by = new Intl.Collator(locale, { numeric: true, sensitivity: 'base' });
const SORTS = {
  added: (a, b) => b.added - a.added || b.id - a.id,
  title: (a, b) => by.compare(a.title_sort, b.title_sort),
  author: (a, b) => by.compare(a.author_sort, b.author_sort) || by.compare(a.title_sort, b.title_sort),
};
const SHELF_SORTS = { title: (a, b) => by.compare(a.title, b.title), author: (a, b) => by.compare(a.author, b.author) || by.compare(a.title, b.title) };
const LOCKED = tr`這本書有加密（DRM），打不開。`;
const app = document.getElementById('app');
const away = new Set(); // 書卡上收起來的資訊（SHOWS 的代碼）
let shelf = [], all = null, shown = [], problem = null, reading = null, sort = 'added', lang = '', packs = [], langs = [], engine = { state: 'stopped', message: '' }, doing = {}, prep = { state: 'off', books: {} }, program = null;

followScheme(document.body);
const packOf = (code) => packs.find((p) => p.code === code); // 勾選的、看得了書的語言：{ code, name, levels, level 通用設定的那一級 }

// ---- 上方 ----
// 整頁一套格線（gr-cols）：一欄＝一本書，一本書剛好放兩顆按鈕（gr-half）。上面的東西跟下面的封面左右都對齊
const head = el('header', 's-head'), top = el('div', 'gr-cols gr-four s-top'), tools = el('div', 'gr-cols s-tools'), toast = toaster();
const half = (cls, ...cells) => { const e = el('div', `gr-half ${cls}`); e.append(...cells); return e; };
const file = el('input');
file.type = 'file';
file.accept = '.epub,application/epub+zip';
file.multiple = true;
file.hidden = true;
const openBtn = btn(tr`加入書籍`, () => file.click());
const others = btn(tr`其他裝置`, () => settings(openLan)); // 只有在電腦上才有
others.hidden = true;
const review = btn(tr`複習`, () => { location.href = '/review'; });
const countReview = () => api('GET', '/api/review/count').then(({ due, new: fresh }) => { review.textContent = due + fresh ? tr`複習 ${due + fresh}` : tr`複習`; }).catch(() => {}); // 只是按鈕上的數字；換頁時會被瀏覽器切斷
top.append(el('h1', 'gr-t-page', tr`書架`), half('s-c3', openBtn), half('s-c2', review, btn(tr`單詞本`, () => { location.href = '/words'; })), half('s-c1', others, btn(tr`設定`, () => settings())), file);
openBtn.classList.add('s-add');
others.classList.add('s-others');
const find = el('input', 'gr-input s-find');
find.type = 'search';
find.placeholder = tr`搜尋書名、作者、系列`;
find.setAttribute('aria-label', tr`搜尋書名、作者、系列`);
const which = el('select', 'gr-input s-lang');
which.setAttribute('aria-label', tr`語言`);
const order = el('select', 'gr-input s-order');
order.setAttribute('aria-label', tr`排序`);
order.append(...[['added', tr`最近讀過`], ['title', tr`書名順序`], ['author', tr`作者順序`]].map(([v, text]) => new Option(text, v)));
order.addEventListener('change', () => { sort = order.value; keep({ shelf_sort: sort }); afresh(); });
tools.append(find, which, order);
head.append(top, tools);

/** 一區：標題（按了折疊）、第幾頁、書。key＝存哪個設定（折不折、一頁幾列，每台裝置各記各的）；drawTile＝怎麼畫一本。
    一頁用列數算：一列幾本跟著視窗變，算本數的話最後一列常常缺一塊。first＝這一頁的第一本是第幾本，視窗變寬變窄時還看得到它。 */
function part(title, key, drawTile) {
  const sec = el('section', 's-part'), row = el('div', 'gr-cols gr-four s-heads'), name = el('div', 'gr-row gr-start s-name'), count = el('span', 'gr-sm'), note = el('div', 's-note'), grid = el('div', 'gr-cols gr-books');
  const me = { sec, row, name, count, note, grid, list: [], first: 0, rows: 1, open: true, cols: 0 };
  const heading = fold(title, true, (open) => {
    if (find.value.trim()) me.peek = open; else { me.open = open; keep({ [`${key}_fold`]: !open }); } // 搜尋時的開合只管這一次
    me.show();
  });
  const h = el('h2', 'gr-t-sec');
  h.append(heading.node);
  name.append(h, count);
  row.append(name);

  // 上下各一組：書多的時候看完一頁不用捲回去。一頁幾列只放上面
  const rows = el('select', 'gr-input'), rowsName = el('label', 'gr-line1', tr`每頁`);
  rows.append(...Array.from({ length: MOST_ROWS }, (_, i) => new Option(tr`${i + 1} 列`, i + 1)));
  rows.id = `s-rows-${key}`;
  rowsName.htmlFor = rows.id;
  rows.setAttribute('aria-label', tr`${title}：每頁幾列`);
  rows.addEventListener('change', () => { me.rows = +rows.value; keep({ [`${key}_rows`]: me.rows }); me.show(); });
  const turners = [0, 1].map((below) => {
    const at = el('input', 'gr-input s-at'), all = el('span', 'gr-line1'), howMany = hint(all);
    const go = (n) => { me.turn(n); if (below) scrollTo(0, scrollY + sec.getBoundingClientRect().top - head.offsetHeight); }; // 上面黏著的那一塊要讓開
    const back = btn(tr`上一頁`, () => go(me.page - 1)), next = btn(tr`下一頁`, () => go(me.page + 1));
    at.type = 'text';
    at.inputMode = 'numeric';
    at.setAttribute('aria-label', tr`${title}：第幾頁`);
    at.addEventListener('focus', () => at.select());
    at.addEventListener('change', () => { const n = parseInt(at.value, 10); if (n) go(n - 1); else at.value = me.page + 1; });
    return { at, all, howMany, back, next, cells: [half('s-c2', at, all), half('s-c1', back, next)] };
  });
  const pager = [half('s-c3', rowsName, rows), ...turners[0].cells], foot = el('div', 'gr-cols gr-four s-foot');
  foot.append(...turners[1].cells);
  sec.append(row, note, grid, foot);

  Object.defineProperty(me, 'per', { get: () => me.rows * (me.cols || 1) });
  Object.defineProperty(me, 'page', { get: () => Math.floor(me.first / me.per) });
  me.turn = (n) => { me.first = Math.max(0, n) * me.per; me.show(); }; // 超過最後一頁由 show() 收回來
  /** 換一批書。stay＝同一批的內容更新，留在這一頁。 */
  me.set = (list, stay) => { me.list = list; if (!stay) me.first = 0; me.show(); };
  me.show = () => {
    me.before?.();
    const open = find.value.trim() ? me.peek ?? true : me.open; // 搜尋時一律打開，不然找到了也看不到
    heading.set(open);
    sec.toggleAttribute('data-shut', !open);
    if (!open) { grid.replaceChildren(); return; }
    me.cols = getComputedStyle(grid).gridTemplateColumns.split(' ').length;
    const { per, list } = me, pages = Math.max(1, Math.ceil(list.length / per)), page = Math.min(pages - 1, me.page);
    me.first = page * per;
    grid.replaceChildren(...list.slice(me.first, me.first + per).map(drawTile));
    rows.value = me.rows;
    for (const x of pager) x.hidden = list.length <= me.cols; // 一列就放完了，沒有什麼好翻的
    if (me.bar) me.bar.hidden = pager[0].hidden;
    foot.hidden = pages < 2;
    for (const t of turners) {
      t.at.value = page + 1;
      t.at.readOnly = pages < 2;
      t.all.textContent = tr`/ ${pages.toLocaleString()} 頁`;
      t.howMany(tr`共 ${pages.toLocaleString()} 頁`);
      setOff(t.back, !page, tr`已經是第一頁`);
      setOff(t.next, page === pages - 1, tr`已經是最後一頁`);
    }
  };
  /** 視窗寬度變了：一列放的本數不同才重畫。 */
  me.fit = () => { if (!sec.hasAttribute('data-shut') && !sec.hidden && getComputedStyle(grid).gridTemplateColumns.split(' ').length !== me.cols) me.show(); };
  return Object.assign(me, { pager });
}
const mine = part(tr`我的書架`, 'shelf', (b) => tile({ ...b, book: b.id, pick: 'out', cover: `/api/books/${b.id}/cover`, mine: plainly(b), read: b.position && b.info.kind !== 'drm' ? Math.round((b.position.fraction ?? 0) * 100) : null, ready: ready(b) }, () => openBook(b), (keys) => remove(b, keys)));
const rest = part(tr`全部書籍`, 'library', (b) => tile({ ...b, speaks: b.lang, row: b.id, pick: b.book_id ? 'in' : 'add', cover: b.has_cover ? `/api/calibre/books/${b.id}/cover` : '' },
  async () => openBook(shelf.find((x) => x.id === b.book_id) ?? await put(b)),
  () => put(b).then(() => toast.say(tr`已加入 ${b.title}`))));
const drop = el('div', 's-drop gr-t-page', tr`放開就加入書架`);
drop.hidden = true;
// 這台平常看的是主機的書架（join.py），現在看的是它自己的：兩邊長得一樣，要講清楚
const own = el('div', 'gr-inset'), ownRow = el('div', 'gr-row');
ownRow.append(el('div', '', tr`這是這台電腦自己的書架，平常打開的是主機的。`), btn(tr`看主機的書架`, () => { location.href = '/host'; }, { wide: true }));
own.append(ownRow);
own.hidden = true;
app.append(head, own, mine.sec, rest.sec);
document.body.append(toast.node, drop);
/** 換了搜尋、語言、排序：兩區都從第一頁開始。 */
const afresh = () => { drawShelf(); drawAll(); };
find.addEventListener('input', () => { if (!find.value.trim()) mine.peek = rest.peek = undefined; afresh(); });
which.addEventListener('change', () => { lang = which.value; keep({ shelf_lang: lang }); afresh(); });
new ResizeObserver(() => { mine.fit(); rest.fit(); }).observe(app);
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
const gradeLine = (grade) => fact('s-grade gr-band', ...(grade ? [tr`原文`, scale(grade.levels, grade.at, tr`原文`, GUESS)] : []));
const GUESS = tr`這是估計：看用字多難、句子多長，沒有真的讀過`;
/** 書架上的那一塊：一條刻度表，只說明原文多難，不能選。還沒算好也留著位置。names＝這種語言的級數，沒有那種語言包的用英文的。 */
function gradeTile(grade, names = langs.find((l) => l.code === 'en').book.levels) {
  const node = el('div', 'gr-tile s-grade'), line = el('div', 'gr-lang');
  line.append(el('span', '', tr`原文`), el('span', '', grade ? tr`約 ${grade.level}` : ''));
  node.append(line, grade ? scale(names, grade.at, tr`原文`, GUESS) : scale(names, null, tr`原文`));
  return node;
}
/** 收起來的閱讀進度，放在浮出的卡片裡。 */
function readTile(read) {
  const node = el('div', 'gr-tile gr-join'), line = el('div', 'gr-lang');
  line.append(el('span', '', tr`讀到`), el('span', '', `${read}%`));
  node.append(line);
  return node;
}
const told = new Map(), gradeOf = (b) => told.get(`b${b.id}`) ?? b.grade;
function graded({ book, row, grade }) {
  told.set(book ? `b${book}` : row, grade); // 清單可能還在路上，拿到的是算好以前的
  if (book) document.querySelector(`[data-book="${book}"] .s-grade`)?.replaceWith(gradeTile(grade, grade?.levels));
  else document.querySelector(`[data-row="${row}"] .s-grade`)?.replaceWith(gradeLine(grade));
  blocks.get(book)?.show();
}
/** onPick(用鍵盤按的嗎)：看 click 的 detail，不用 :focus-visible，iOS 15.4 以前的 Safari 不認得，matches() 會丟例外。
    pick：封面右上角。add 加到書架／in 已經在書架上，只是記號／out 移到回收桶。 */
const PICKS = { add: ['plus', (t) => tr`加入書架 ${t}`, tr`加入書架`], in: ['check', (t) => tr`${t} 已經在書架上`, tr`已經在書架上`], out: ['trash', (t) => tr`從書架移除 ${t}`, tr`從書架移除`] };
function tile({ book, title, author, series = '', cover, mine, read = null, pick: kind, ready, row, grade, speaks }, onOpen, onPick) {
  const node = el('div', 'gr-book');
  if (book) node.dataset.book = book;
  if (row) node.dataset.row = row;
  const face = el('button', 'gr-cover', title);
  face.type = 'button';
  face.setAttribute('aria-label', tr`閱讀 ${title}`);
  face.title = [title, authors(author), series, read === null ? '' : tr`讀到 ${read}%`].filter(Boolean).join('\n');
  face.addEventListener('click', () => busy(node, onOpen));
  if (cover) {
    const img = el('img');
    img.loading = 'lazy'; // 要在 src 之前設，不然會先開始載入
    img.alt = '';
    img.addEventListener('error', () => img.remove()); // 沒有封面就露出下面的書名
    img.src = cover;
    face.append(img);
  }
  if (read !== null) face.setAttribute('aria-description', tr`讀到 ${read}%`);
  const [picture, label, hint] = PICKS[kind], pick = icon(picture, label(title), (e) => busy(node, () => onPick(e.detail === 0)), `gr-pick gr-pick-${kind}`);
  if (kind === 'in') setOff(pick, true, hint); else pick.title = hint;
  const name = el('div', 'gr-name', title);
  node.append(face, pick, name);
  const its = langs.find((l) => l.code === speaks)?.book, graded = !speaks || !!its?.graded; // 語言包沒有分級資料的不留位置
  if (book) {
    const below = [], tucked = [], put = (what, x) => (away.has(what) ? tucked : below).push(x); // 收起來的放進浮出的卡片
    if (graded && ready) put('grade', gradeTile(told.get(`b${book}`) ?? grade, its?.levels));
    if (read !== null && away.has('read')) tucked.push(readTile(read));
    node.append(...below);
    if (mine) { const why = el('div', 'gr-facts gr-tile'); why.append(mine); node.append(why); }
    if (ready) { node.append(ready.node); tucked.push(ready.more); }
    if (read !== null && !away.has('read')) face.append(readBand(read));
    const mark = el('button', 'gr-read', '⋯'), lamp = el('i', 'gr-lamp'), has = () => tucked.some((x) => !x.hidden);
    mark.type = 'button';
    mark.tabIndex = -1; // 用鍵盤的移到封面就打開了
    lamp.setAttribute('role', 'img');
    lamp.hidden = true;
    face.after(mark);
    name.prepend(lamp); // 書名的第一個字，換行時第二行照樣靠左
    const card = peek(node, face, mark, { has, top: () => head.getBoundingClientRect().bottom });
    card.box.append(...tucked);
    const look = () => {
      mark.toggleAttribute('data-more', has());
      if (has()) { mark.removeAttribute('aria-hidden'); mark.setAttribute('aria-label', tr`${title}：看其他資訊`); } else mark.setAttribute('aria-hidden', 'true');
      card.look();
    };
    if (ready) ready.changed = (light) => { lamp.hidden = !light; lamp.toggleAttribute('data-busy', light === 'busy'); lamp.title = light === 'busy' ? tr`正在處理` : tr`還有要處理的`; lamp.setAttribute('aria-label', lamp.title); look(); };
    look();
    blocks.get(book)?.show();
    return node;
  }
  node.append(el('div', 'gr-sm gr-line1', authors(author) || '　'));
  const facts = el('div', 'gr-facts');
  if (graded) facts.append(gradeLine(told.get(row) ?? grade));
  node.append(facts);
  return node;
}

function openBook(b) {
  if (b.info.kind === 'drm') { toast.say(LOCKED); return; }
  const go = () => { location.href = `/read/${b.id}`; }, new_ = here && b.pack && !packOf(b.pack.code) ? langs.find((l) => l.code === b.pack.code) : null;
  if (!new_) { go(); return; }
  // 沒勾選的語言：問要不要加。不加也能讀，只是篩選、通用設定那些地方不會列出它
  const box = dialog(tr`要加入「${langName(new_.code, new_.own)}」嗎？`), acts = el('div', 'gr-acts');
  acts.append(btn(tr`加入`, async () => { try { await api('PUT', '/api/settings', { languages: [...langs.filter((l) => l.chosen).map((l) => l.code), new_.code] }); } catch (e) { toast.say(e.message); } go(); }), btn(tr`先不要`, go));
  box.node.append(el('div', 'gr-sm', tr`《${b.title}》的語言是「${langName(new_.code, new_.own)}」，還沒有勾選。加入之後，書架的篩選、通用設定、提示詞都會多這一種；之後在〔設定〕的「語言」可以改。`), acts);
  box.open();
}
/** 用哪個難度打開，只影響這一本。這本沒有單獨改過就照通用設定；原文已經夠簡單的是原文（plain.js），使用者選過的照他的。 */
function entryOf(b) {
  const level = b.level ?? b.pack.level;
  if (b.view !== 'original' && !rewritten(twoOf(b.pack, level, b.versions)[0])) return ''; // 這本看的是兩種翻譯，或練單字
  return b.view === 'original' || opensPlain({ pack: b.pack, grade: gradeOf(b), level, view: b.view, choice: prep.detail?.[b.id] }) ? 'original' : level;
}
function enter(b, v) {
  const was = { level: b.level, view: b.view, versions: b.versions }, two = twoOf(b.pack, b.level ?? b.pack.level, b.versions), now = v === 'original' ? { view: 'original' } : rewritten(v) ? { level: v, view: 'rewrite' } : {};
  if (v !== 'original') { // 同一種語言的換一級；沒有在看的語言，改寫放第 1 份、翻譯放第 2 份
    const at = two.findIndex((x) => x && kinOf(x) === kinOf(v));
    two[at >= 0 ? at : translated(v) ? 1 : 0] = v;
    const keep = keepOf(b.pack, two);
    now.versions = keep.some(Boolean) ? keep : null;
  }
  Object.assign(b, now); // 先記著，還沒存好就重畫也不會變回去
  blocks.get(b.id)?.show();
  api('PUT', `/api/books/${b.id}/state`, now).catch((e) => { Object.assign(b, was); blocks.get(b.id)?.show(); toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`); });
}
/** 這本不再單獨記難度，回到通用設定。 */
function follow(b) {
  const was = { level: b.level, view: b.view, versions: b.versions }, now = { level: null, view: null, versions: null };
  Object.assign(b, now);
  blocks.get(b.id)?.show();
  api('PUT', `/api/books/${b.id}/state`, now).catch((e) => { Object.assign(b, was); blocks.get(b.id)?.show(); toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`); });
}
/** 沒有刻度表的書：寫為什麼，看不出語言的讓使用者選。 */
function plainly(b) {
  if (b.info.kind === 'drm') return fact('s-enter', tr`有加密，打不開`);
  if (b.info.kind === 'picture') return fact('s-enter', tr`圖片書`);
  if (b.pack) return null;
  if (!packs.length) return fact('s-enter', tr`沒有語言包`);
  const pick = langSelect([{ code: '', name: b.tag ? langName(b.tag) : tr`選語言` }, ...packs], ''); // 看得出語言、但還沒有那種語言的包：寫出是哪一種，認錯了照樣能改
  pick.classList.replace('gr-w3', 'gr-small');
  pick.setAttribute('aria-label', tr`${b.title} 是哪種語言`);
  pick.addEventListener('change', () => speaks(b, pick.value));
  return fact('s-enter', tr`語言`, pick);
}

/** 改一本書的語言：級數、做好的內容都跟著換成那種語言的，原本的留著，改回來就會再出現。 */
const speaks = (b, code) => api('PUT', `/api/books/${b.id}/state`, { lang: code }).then(loadShelf).catch((e) => toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`));
/** 在排隊的書號，照順序；第一個是現在做的。沒有在排是空的。 */
const queueOf = (p) => (p.book_id === undefined ? [] : [p.book_id, ...Object.keys(p.queue ?? {}).sort((a, b) => p.queue[a] - p.queue[b]).map(Number)]);
/** 封面下面那一塊：準備了哪幾種、各做了多少。 */
const blocks = new Map();
function ready(b) {
  if (b.info.kind !== 'text' || !b.pack) return null;
  const send = (what) => api('PUT', `/api/books/${b.id}/prep`, what).then(took).catch((e) => toast.say(e.message));
  const box = readyBox(b.title, b.pack, { open: () => prep.detail?.[b.id] && choose(b), order: () => settings((o) => openLine(b.title, { ...o, now: () => { const q = queueOf(prep), at = q.indexOf(b.id); return at < 0 || q.length < 2 ? null : [at, q.map((i) => shelf.find((x) => x.id === i)?.title ?? '')]; }, onMove: (move) => send({ move }) })), level: (v) => enter(b, v),
    run: (run) => (run && engine.source && !prep.detail[b.id].kinds.length ? choose(b) : send({ run })) }, away); // 外部 API 要錢，還沒選過的先選
  blocks.set(b.id, { show: () => { const light = box.show(readyOf(prep, b.id, b.pack), entryOf(b), gradeOf(b), twoOf(b.pack, b.level ?? b.pack.level, b.versions)); box.changed?.(light); } });
  return box; // 第一次由 tile() 畫：那時才知道哪些收進卡片
}
const took = (p) => { if (p.n >= (prep.n ?? 0)) { prep = p; readies(); } }; // 按了之後的回應可能比後來推的還晚到，舊的不要蓋掉新的
const choose = (b) => settings((o) => openReady(b, { ...o, prep: () => prep, here, onPrep: took, langs: packOf(b.pack.code) ? packs : [...packs, { ...b.pack, name: langName(b.pack.code, b.pack.own) }], onLang: (code) => speaks(b, code), onFollow: () => follow(b) }));
const whole = prepAll(took, (text) => toast.say(text));
const bin = btn(tr`回收桶`, () => openBin());
/** 通用設定：每種語言的書平常看哪一級、對照時左右放什麼。沒有單獨改過的書都照這裡。 */
const usual = btn(tr`通用設定`, () => openUsual());
async function openUsual() {
  if (document.querySelector('dialog[open]')) return;
  const box = dialog(tr`通用設定`), list = el('ul', 'gr-list gr-open'), said = el('div', 'gr-sm gr-is-bad');
  said.setAttribute('role', 'status');
  said.hidden = true;
  let values;
  try { ({ values } = await api('GET', '/api/settings')); } catch (e) { toast.say(e.message); return; }
  const save = (d) => api('PUT', '/api/settings', d).then(() => { said.hidden = true; }).catch((e) => { said.textContent = e.message; said.hidden = false; });
  list.append(...packs.map((p) => {
    const li = el('li', 'gr-block'), row = el('div', 's-usual'), info = langs.find((l) => l.code === p.code);
    let sides = sidesOf(values, p.code);
    if (!twoOf(p, p.level)[1]) { const old = { compare_left: sides[0], compare_right: sides[1] }; untranslated(old); sides = [old.compare_left, old.compare_right]; }
    let now = { two: twoOf(p, p.level), sides };
    const picks = [tr`左頁`, tr`右頁`].map((name, i) => twoPick(p, name, `s-usual-${p.code}-${i}`, (code) => change(putPage(now, i, code))));
    // 兩頁都不是改寫時，單頁看改寫的難度還是要有地方選
    const alone = el('div', 'gr-field'), say = el('label', '', tr`單頁看改寫時的難度`), level = el('select', 'gr-input gr-w3');
    say.htmlFor = level.id = `s-usual-${p.code}-level`;
    level.append(...p.levels.map((l) => new Option(l, l)));
    level.addEventListener('change', () => { p.level = level.value; save({ levels: { [p.code]: p.level } }); });
    alone.append(say, level);
    const draw = () => {
      const codes = seen(now);
      picks.forEach((x, i) => x.set(codes[i], p.level));
      level.value = p.level;
      alone.hidden = codes.some((c) => rewritten(c) && c !== 'original');
    };
    const change = (next) => {
      now = next;
      const { two } = now, d = { sides: { [p.code]: now.sides } };
      p.usual = [!rewritten(two[0]) ? two[0] : '', two[1] === (p.same ? '' : p.tag) ? '' : two[1]];
      d.versions = { [p.code]: p.usual };
      if (rewritten(two[0])) { [p.level] = two; d.levels = { [p.code]: p.level }; }
      save(d);
      draw();
    };
    row.append(...picks.map((x) => x.node), alone);
    draw();
    li.append(named(flag(info?.flag ?? '', p.code), p.name), row);
    return li;
  }));
  box.node.append(el('div', 'gr-sm', tr`沒有單獨改過的書都照這裡，改了就跟著變；做好的都留著。在書架上圈別的難度，或在書裡換難度，只改那一本。`), list, el('div', 'gr-sm', tr`左頁、右頁是對照的時候放什麼。在書裡換左右，也是改這裡。要多一種語言，到〔設定〕的「語言」勾選。`), said);
  box.open();
}
const showing = btn(tr`顯示`, () => openShows());
showing.setAttribute('aria-label', tr`書卡上要顯示什麼`);
mine.row.append(half('s-c3', usual, showing), half('s-c2', whole.acts[0], whole.acts[1]), half('s-c1', whole.acts[2], bin));
mine.row.append(whole.said);
whole.said.classList.add('s-said');
// 我的書架標題那一列已經放滿了，頁數自己一列；全部書籍的放在標題右邊
const mineTurn = el('div', 'gr-cols gr-four s-turn');
mineTurn.append(...mine.pager);
mine.row.after(mine.bar = mineTurn);
mine.before = () => { blocks.clear(); showing.hidden = !shelf.length; };
rest.row.append(...rest.pager);
mine.row.classList.add('s-mine');
rest.row.classList.add('s-lib');
/** 書卡上的每一樣資訊：[代碼, 名稱, 說明]。關掉的放進浮出的卡片。 */
const SHOWS = [
  ['read', tr`閱讀進度`, tr`封面底邊的色帶`],
  ['grade', tr`原文難度`, ''],
  ['state', tr`處理狀態`, tr`設定、排第幾、開始與暫停。關掉後，書名前面的燈照樣看得到`],
  ['own', tr`改寫的難度`, tr`做到哪裡、打開時看哪一級`],
  ['zh', tr`翻譯的難度`, ''],
];
function openShows() {
  if (document.querySelector('dialog[open]')) return;
  const box = dialog(tr`書卡上顯示什麼`), list = el('ul', 'gr-list gr-open');
  list.append(...SHOWS.map(([what, name, note]) => {
    const li = el('li'), item = el('div', 'gr-item'), text = el('div');
    text.append(el('div', '', name), ...(note ? [el('div', 'gr-sm', note)] : []));
    item.append(text, toggle(!away.has(what), (on) => {
      if (on) away.delete(what); else away.add(what);
      keep({ shelf_hide: [...away] });
      drawShelf({ stay: true });
    }, name).node);
    li.append(item);
    return li;
  }));
  box.node.append(el('div', 'gr-sm', tr`關掉的不會不見，會放進浮出的卡片：滑鼠在封面上停一下就出現；手機、平板點封面右下角的圓圈（有關掉的才會出現）。每台裝置各記各的。`), list);
  box.open();
}
const telling = () => whole.tell(engine, doing, prep);
let able = false; // 書架上有沒有可以準備的書（不只看這一頁）
const readies = () => { whole.show(prep, able); telling(); for (const box of blocks.values()) box.show(); };

function drawShelf({ stay = false } = {}) {
  const list = shelf.filter((b) => inLang(b.speaks) && matches(b.title, b.author));
  if (sort !== 'added') list.sort(SHELF_SORTS[sort]); // 最近＝小程式給的順序：剛讀過的在前
  able = list.some((b) => b.info.kind === 'text' && b.pack);
  mine.sec.hidden = !list.length && !!shelf.length;
  mine.set(list, stay);
  whole.show(prep, able);
  const total = shelf.filter((b) => inLang(b.speaks)).length;
  mine.count.textContent = total ? count(list.length, total) : '';
  mine.note.replaceChildren();
  if (!shelf.length) mine.note.append(el('p', 'gr-sm', tr`還沒有書。點下面任何一本就能開始讀，也可以按〔加入書籍〕，或把 EPUB 拖進這個視窗。`));
  nothing();
}
const count = (n, total) => (n === total ? tr`${total.toLocaleString()} 本` : tr`${total.toLocaleString()} 本裡的 ${n.toLocaleString()} 本`);
const plain = (s) => (s ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase(); // Brontë 打 bronte 也找得到
function matches(...where) {
  const text = plain(where.join(' '));
  return plain(find.value).split(/\s+/).every((w) => text.includes(w));
}

// ---- 全部書籍 ----
const NONE = 'none'; // 沒標語言的
/** 這本在不在現在篩選的語言裡。code＝小程式對到的語言包：空字串＝沒標語言，null＝沒有那種語言的包。 */
const inLang = (code) => !lang || (lang === NONE ? code === '' : code === lang);
/** 篩選的清單：勾選的每一種附幾本，沒有書的也列（剛勾選的要看得到）。 */
function langList() {
  const list = all ?? shelf.map((b) => ({ lang: b.speaks })), many = (code) => list.filter((b) => b.lang === code).length, blank = many('');
  which.replaceChildren(new Option(tr`全部語言`, ''), ...langs.filter((l) => l.chosen && (l.book || many(l.code))).map((l) => new Option(tr`${langName(l.code, l.own)}　${many(l.code).toLocaleString()}`, l.code)), ...(blank || lang === NONE ? [new Option(tr`沒標語言的　${blank.toLocaleString()}`, NONE)] : []));
  if (![...which.options].some((o) => o.value === lang)) lang = '';
  which.value = lang;
}
function drawAll({ stay = false } = {}) {
  const y = scrollY;
  if (all) {
    const some = all.filter((b) => inLang(b.lang));
    shown = some.filter((b) => matches(b.title, b.author, b.series)).sort(SORTS[sort]);
    rest.count.textContent = count(shown.length, some.length);
  } else { shown = []; rest.count.textContent = ''; }
  rest.note.replaceChildren(...(problem ? trouble() : reading !== null && all ? [el('p', 'gr-sm', tr`正在看資料夾裡的書${reading ? tr`，還有 ${reading.toLocaleString()} 個檔` : ''}`)] : !all ? [el('p', 'gr-sm', tr`正在讀書庫`)] : !all.length ? [el('p', 'gr-sm', tr`這個書庫裡沒有 EPUB 的書。`)] : []));
  rest.sec.hidden = false; // 量得到一列幾本才畫得出來；要不要藏由 nothing() 決定
  rest.set(shown, stay);
  if (stay) scrollTo(0, y);
  nothing();
}
function trouble() {
  const text = el('p', problem.code === 'library_none' ? '' : 'gr-is-bad', problem.code === 'library_none' ? (others.hidden ? (nas ? tr`請管理者` : tr`在電腦上`) : '') + tr`選好 Calibre 書庫，或一個放 EPUB 的資料夾，裡面的書就會列在這裡。` : problem.message);
  return [text, ...(others.hidden ? [] : [btn(tr`設定書庫`, () => settings(openProgram, 'library'))]), ...(problem.code === 'library_none' ? [] : [btn(tr`再試一次`, () => loadAll())])];
}
function nothing() {
  const none = !!find.value.trim() && !!all?.length && !shown.length;
  if (none && !rest.note.childElementCount) rest.note.append(el('p', 'gr-sm', lang ? tr`沒有符合的書。換個字找，或把語言改成「全部語言」。` : tr`沒有符合的書，換個字找。`));
  // 書架有找到、書庫沒有：不用另外佔一塊
  rest.sec.hidden = none && !mine.sec.hidden && !!shelf.length;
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
  langList();
  drawShelf({ stay: true });
  drawAll({ stay: true });
}
/** 勾選、匯入、移除語言之後，開著的書架跟著變。 */
async function loadPacks() {
  const got = await api('GET', '/api/packs');
  langs = got.languages;
  packs = got.books.map((p) => ({ ...p, name: langName(p.code, p.own) }));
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
  langList();
  drawAll({ stay: true });
}
let opening = false, here = true, nas = false;
async function settings(open = openProgram, at) {
  if (opening || document.querySelector('dialog[open]')) return;
  opening = true;
  const onClose = () => { program = null; };
  try { program = open === openLan ? await openLan(onClose) : await open({ at, onLibrary: loadAll, engine: () => engine, prep: () => prep, onClose }); } catch (e) { toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`); }
  opening = false;
}

(async () => {
  try {
    const { values, here: local, nas: host } = await api('GET', '/api/settings');
    here = local;
    nas = host;
    others.hidden = !here;
    if (here && !nas) own.hidden = !(await api('GET', '/api/host')).on;
    ({ shelf_sort: sort, shelf_lang: lang } = values);
    for (const x of values.shelf_hide) away.add(x);
    for (const [x, key] of [[mine, 'shelf'], [rest, 'library']]) { x.open = !values[`${key}_fold`]; x.rows = values[`${key}_rows`]; }
    await loadPacks();
    order.value = sort;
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
const quiet = (e) => { if (e.code) console.error('[gr]', e); }; // 正在離開這一頁時請求會被切斷，那種不用記
const again = () => { countReview(); loadShelf().catch(quiet); };
addEventListener('pageshow', (e) => { if (e.persisted) { again(); loadAll(); } }); // 從書裡按上一頁回來
document.addEventListener('visibilitychange', () => { if (!document.hidden) again(); }); // 書開在別的分頁，進度可能變了

live((e) => {
  if (e.type === 'hello' || e.type === 'engine') engine = e.type === 'hello' ? e.engine : e;
  if (e.type === 'hello' || e.type === 'doing') doing = e.doing;
  if (['hello', 'engine', 'doing'].includes(e.type)) telling();
  if (e.type === 'hello' || e.type === 'prep') {
    if (e.type === 'hello') prep = { n: 0 }; // 重新連上：小程式可能重開過，編號從頭算
    took(e.prep ?? e);
  }
  if (e.type === 'packs') loadPacks().then(() => { again(); if (e.what !== 'levels') loadAll(); }).catch(quiet);
  if (e.type === 'grade') graded(e);
  if (e.type === 'host') own.hidden = !e.on;
  program?.event?.(e);
}, (text) => toast.say(text));
const before = saidBefore(); // 匯入設定之後重新載入的
if (before) toast.say(before);
