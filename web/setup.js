// 第一次使用：語言、書庫、模型、難度。每一步都可以直接下一步，之後在〔設定〕都改得到。
import { btn, el, flag, seg, toaster } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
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

let from = null, last = null, pages = [];
live((e) => { if (e.type === 'hello') last = e; from?.event(e); }, (text) => toast.say(text));

function page(n, title, note, ...body) {
  const box = el('section', 'gr-box u-box'), acts = el('div', 'gr-acts gr-far');
  box.append(el('h2', 'gr-t-sec', title), el('p', 'gr-sm', note), ...body, acts);
  acts.append(n < 3 ? btn(tr`下一步`, () => show(n + 1)) : btn(tr`開始使用`, finish));
  if (n) acts.append(btn(tr`上一步`, () => show(n - 1)));
  box.hidden = true;
  return box;
}
let draw = null;
const step = el('div', 'gr-sm');
function show(n) {
  pages.forEach((p, i) => { p.hidden = i !== n; });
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
  pages = [
    page(0, tr`想讀哪些語言的書`, tr`打開的語言，之後會出現在書架的篩選這些地方。之後在〔設定〕的「語言」可以改，也可以加入清單裡沒有的語言。右上角是介面和翻譯用的語言。`, tongues.node),
    page(1, tr`書放在哪裡`, nas ? tr`自己的 EPUB 掛進容器的 /books，Calibre 書庫掛進 /calibre，下面就會自己找到，可以只掛一個。只讀取，不會改動你的檔案。` : tr`選擇你存放 EPUB 的資料夾，裡面的書會直接列出來。有用 Calibre 就選 Calibre 的書庫資料夾；沒有的話，選一般放 EPUB 的資料夾就好。只選一種也可以。只讀取，不會改動你的檔案。`,
      el('p', 'gr-sm', tr`兩種都不選也沒關係：之後把 EPUB 檔直接拖進書架那一頁，或按〔加入書籍〕，就會加進書架。`), library),
    page(2, tr`模型`, nas ? tr`改寫、翻譯要用模型。現在還沒有也沒關係，直接按〔下一步〕，之後在〔設定〕的「模型」也可以改用外部 API（照用量付錢）；都沒有也能讀原文、查詞典。` : tr`改寫、翻譯都在這台電腦上做，需要一個模型檔和 llama.cpp。下載可以在背景進行，不用在這裡等。不想下載的話直接按〔下一步〕，之後可以在〔設定〕的「模型」改用外部 API（照用量付錢）；都沒有也能讀原文、查詞典。`, model),
    page(3, tr`難度`, tr`挑一個讀起來順、偶爾有幾個生字的。閱讀時隨時可以換。`, hard),
  ];
  const head = el('div', 'gr-row');
  head.append(el('h1', 'gr-t-page', 'graded-reader'), nativeSelect(packs, (e) => toast.say(e.message), true)); // 看不懂這個語言的人，第一眼就要找得到
  app.append(head, step, ...pages);
  show(0);
} catch (e) {
  console.error('[gr]', e);
  app.append(el('p', 'gr-is-bad', e.code ? e.message : tr`小程式沒有在執行，開啟後重新整理。`));
}
