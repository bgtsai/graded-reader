// 第一次使用：語言、書庫、模型、難度。每一步都可以直接下一步，之後在〔設定〕都改得到。
// PC 上最前面多問一題：只用這台，或連到主機（連到主機就不用走那四步，書在主機那邊）。
import { btn, el, flag, seg, toaster, toggle } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { joinForm, joinPart } from './join.js';
import { langRows, nativeSelect } from './packs.js';
import { langName } from './ready.js';
import { live } from './live.js';
import { api } from './reader/store.js';
import { Sources } from './sources.js';
import { followScheme } from './theme.js';

const ORIGINAL = 'It is a truth universally acknowledged, that a single man in possession of a good fortune must be in want of a wife. However little known the feelings or views of such a man may be on his first entering a neighbourhood, this truth is so well fixed in the minds of the surrounding families, that he is considered as the rightful property of some one or other of their daughters.';
// 寫死的示範，照各級提示詞的規則寫的；挑難度時不用等模型
const LEVELS = [
  ['A2', tr`英檢初級`, 'Everyone knows this: a rich man with no wife must want one. A man like this may move to a new place. People there know very little about his feelings or ideas. But the families near him are sure about him. They think he should belong to one of their daughters.'],
  ['B1', tr`英檢中級`, 'Everyone agrees that a single man with a lot of money must want a wife. When such a man first moves to a new area, people may know very little about his feelings or opinions. Even so, the families around him believe this so strongly that they see him as the property of one of their daughters.'],
  ['B2', tr`英檢中高級`, 'Everyone accepts that a single man with a large fortune must be looking for a wife. However little people know about his feelings or opinions when he first arrives in a neighbourhood, the local families are so convinced of this that they think of him as rightfully belonging to one or another of their daughters.'],
  ['C1', tr`英檢高級`, 'It is a truth everyone acknowledges that a single man who possesses a good fortune must be in need of a wife. However little is known of the feelings or views of such a man when he first enters a neighbourhood, this idea is so firmly fixed in the minds of the surrounding families that they regard him as the rightful property of one or other of their daughters.'],
];
const app = document.getElementById('app'), toast = toaster();
followScheme(document.body);
document.body.append(toast.node);

let from = null, last = null, pages = [], use = null, heard = null; // use＝PC 才有的那一題
live((e) => { if (e.type === 'hello') last = e; from?.event(e); heard?.(e); }, (text) => toast.say(text));

function page(n, title, note, ...body) {
  const box = el('section', 'gr-box u-box'), acts = el('div', 'gr-acts gr-far');
  box.append(el('h2', 'gr-t-sec', title), el('p', 'gr-sm', note), ...body, acts);
  acts.append(n < 3 ? btn(tr`下一步`, () => show(n + 1)) : btn(tr`開始使用`, finish));
  if (n || use) acts.append(btn(tr`上一步`, () => { if (n) show(n - 1); else use.show(); }));
  box.hidden = true;
  return box;
}
let draw = null;
const step = el('div', 'gr-sm');
function show(n) {
  use?.hide();
  pages.forEach((p, i) => { p.hidden = i !== n; });
  step.hidden = false;
  step.textContent = tr`第 ${n + 1} 步，共 4 步`;
  if (n === 3) draw?.();
  scrollTo(0, 0);
  pages[n].querySelector('.gr-acts button').focus({ preventScroll: true });
}

function levels(value, set) {
  const box = el('div'), rows = LEVELS.map(([level, exam, text]) => {
    const b = el('button', 'gr-choice gr-raised'), name = el('span', 'gr-choice-name');
    b.type = 'button';
    name.append(el('span', 'gr-t-sec', level), el('span', 'gr-sm', exam));
    b.append(name, el('span', 'u-text', text));
    b.lang = 'en';
    b.addEventListener('click', () => { set(level); paint(level); });
    box.append(b);
    return [level, b];
  });
  const paint = (v) => { for (const [level, b] of rows) b.setAttribute('aria-pressed', String(level === v)); };
  box.setAttribute('role', 'group');
  box.setAttribute('aria-label', tr`難度`);
  paint(value);
  return box;
}

/** 這台電腦要怎麼用：三塊（選哪一種、連上主機、連上之後），一次只看得到一塊。 */
function useOf() {
  const box = (title, note, ...body) => { const b = el('section', 'gr-box u-box'); b.append(el('h2', 'gr-t-sec', title), el('p', 'gr-sm', note), ...body); b.hidden = true; return b; };
  const acts = (...b) => { const a = el('div', 'gr-acts gr-far'); a.append(...b); return a; };
  let host = false;
  const ways = el('div'), rows = [[false, tr`只用這台`, tr`書、進度、單詞本都放在這台。平板、手機也能看，看的時候這台要開著。`], [true, tr`連到主機`, tr`書放在一直開著的 NAS 或另一台電腦，大家用同一份。這台打開就是主機的書架，也可以用顯示卡幫忙跑模型。`]].map(([v, title, text]) => {
    const b = el('button', 'gr-choice gr-raised'), name = el('span', 'gr-choice-name');
    b.type = 'button';
    name.append(el('span', 'gr-t-sec', title));
    b.append(name, el('span', '', text));
    b.addEventListener('click', () => { host = v; paint(); });
    ways.append(b);
    return [v, b];
  });
  const paint = () => { for (const [v, b] of rows) b.setAttribute('aria-pressed', String(v === host)); };
  ways.setAttribute('role', 'group');
  ways.setAttribute('aria-label', tr`這台電腦要怎麼用`);
  paint();
  const which = box(tr`這台電腦要怎麼用`, tr`之後在〔設定〕的「資料」可以改。`, ways, acts(btn(tr`下一步`, () => { if (host) at(1); else show(0); })));
  const form = joinForm(() => at(2)), join = btn(tr`連上主機`, () => form.send(join));
  const ask = box(tr`連到主機`, tr`在主機的書架按〔其他裝置〕，會看到網址和配對碼。`, form.node, acts(join, btn(tr`上一步`, () => at(0))));
  const over = box(tr`連上主機了`, tr`下面的現在不弄也沒關係，之後在這台的〔設定〕都改得到。`), boxes = [which, ask, over];
  /** 連上之後才做：裡面會問主機、列出這台的模型。 */
  const fill = () => {
    const part = el('div', 'gr-sec'), help = el('div', 'gr-sec'), wrong = el('div', 'gr-sm gr-is-bad'), model = el('div'), line = el('div', 'gr-row');
    const used = joinPart(part, (d) => { if (!d.on) at(0); });
    const on = toggle(true, async (v) => { wrong.textContent = ''; model.hidden = !v; try { await api('POST', `/api/hand/${v ? 'start' : 'stop'}`, {}); } catch (e) { wrong.textContent = e.message; } }, tr`用這台的模型幫忙`);
    line.append(el('div', '', tr`用這台的模型幫忙`), on.node);
    help.append(el('h3', 'gr-t-sec', tr`幫忙跑模型`), line, el('div', 'gr-sm', tr`主機多半沒有顯示卡，改寫和翻譯要靠家裡的電腦。這台開著的時候才會幫忙。`), wrong, model);
    from.model(model);
    if (last) from.event(last);
    over.append(part, help, acts(btn(tr`打開主機的書架`, () => { location.href = '/host'; }, { wide: true })));
    heard = used.event;
  };
  function at(n) {
    if (n === 2 && !heard) fill();
    step.hidden = true;
    for (const p of pages) p.hidden = true;
    boxes.forEach((b, i) => { b.hidden = i !== n; });
    scrollTo(0, 0);
    (n === 1 ? ask.querySelector('input') : boxes[n].querySelector('.gr-acts button')).focus({ preventScroll: true });
  }
  return { nodes: boxes, show: () => at(0), hide: () => boxes.forEach((b) => { b.hidden = true; }) };
}

let picked = () => [];
let chosen = {}; // 每種語言的書選了哪一級
async function finish() {
  try {
    await api('PUT', '/api/settings', { levels: chosen, languages: picked(), setup_done: true });
    location.href = '/';
  } catch (e) { toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`); }
}

try {
  from = await Sources.load();
  let packs = await api('GET', '/api/packs');
  chosen = { ...from.values.levels };
  picked = () => packs.languages.filter((l) => l.chosen).map((l) => l.code);
  const library = el('div'), model = el('div'), hard = el('div');
  const again = async () => { packs = await api('GET', '/api/packs'); tongues.draw(packs); };
  const tongues = langRows(packs, { books: true, onChange: () => again().catch((e) => toast.say(e.message)), onWrong: (e) => toast.say(e.message) });
  from.library(library, { first: true });
  from.folder(library, { first: true });
  const { nas } = from.status;
  from.model(model);
  if (last) from.event(last);
  /** 要讀的每一種語言各挑一級。英文有現成的示範可以看，別的語言只列級數。 */
  draw = () => {
    const books = packs.books, many = books.length > 1;
    hard.replaceChildren(...books.flatMap((b) => {
      const name = el('div', 'gr-row gr-start'), set = (v) => { chosen[b.code] = v; };
      chosen[b.code] ??= b.level;
      name.append(flag(packs.languages.find((l) => l.code === b.code).flag, b.code), el('h3', 'gr-t-sec', langName(b.code, b.own)));
      const title = many ? [name] : [];
      if (b.code !== 'en') { const pick = seg(b.levels.map((l) => [l, l]), chosen[b.code], set); pick.node.setAttribute('aria-label', tr`${langName(b.code, b.own)}書的難度`); return [...title, pick.node]; }
      const source = el('div', 'u-from'), quote = el('div', 'u-text', ORIGINAL);
      quote.lang = 'en';
      source.append(el('div', 'gr-sm', tr`原文，《傲慢與偏見》開頭`), quote);
      return [...title, source, levels(chosen.en, set)];
    }), ...(books.length ? [] : [el('p', 'gr-sm', tr`沒有選要讀哪一種語言的書，回到第 1 步可以選。`)]));
  };
  use = nas ? null : useOf();
  pages = [
    page(0, tr`想讀哪些語言的書`, tr`打開的語言，之後會出現在書架的篩選這些地方。之後在〔設定〕的「語言」可以改，也可以加入清單裡沒有的語言。右上角是介面和翻譯用的語言。`, tongues.node),
    page(1, tr`書放在哪裡`, nas ? tr`自己的 EPUB 掛進容器的 /books，Calibre 書庫掛進 /calibre，下面就會自己找到，可以只掛一個。只讀取，不會改動你的檔案。` : tr`選擇你存放 EPUB 的資料夾，裡面的書會直接列出來。有用 Calibre 就選 Calibre 的書庫資料夾；沒有的話，選一般放 EPUB 的資料夾就好。只選一種也可以。只讀取，不會改動你的檔案。`,
      el('p', 'gr-sm', tr`兩種都不選也沒關係：之後把 EPUB 檔直接拖進書架那一頁，或按〔加入書籍〕，就會加進書架。`), library),
    page(2, tr`模型`, nas ? tr`改寫、翻譯要用模型。現在還沒有也沒關係，直接按〔下一步〕，之後在〔設定〕的「模型」也可以改用外部 API（照用量付錢）；都沒有也能讀原文、查詞典。` : tr`改寫、翻譯都在這台電腦上做，需要一個模型檔和 llama.cpp。下載可以在背景進行，不用在這裡等。不想下載的話直接按〔下一步〕，之後可以在〔設定〕的「模型」改用外部 API（照用量付錢）；都沒有也能讀原文、查詞典。`, model),
    page(3, tr`難度`, tr`挑一個讀起來順、偶爾有幾個生字的。閱讀時隨時可以換。`, hard),
  ];
  const head = el('div', 'gr-row');
  head.append(el('h1', 'gr-t-page', 'graded-reader'), nativeSelect(packs, (e) => toast.say(e.message), true)); // 看不懂這個語言的人，第一眼就要找得到
  app.append(head, step, ...(use?.nodes ?? []), ...pages);
  if (use) use.show(); else show(0);
} catch (e) {
  console.error('[gr]', e);
  app.append(el('p', 'gr-is-bad', e.code ? e.message : tr`小程式沒有在執行，開啟後重新整理。`));
}
