// 第一次使用：書庫、模型、難度。每一步都可以直接下一步，之後在〔設定〕都改得到。
import { btn, el, toaster } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { nativeSelect } from './packs.js';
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
  acts.append(n < 2 ? btn(tr`下一步`, () => show(n + 1)) : btn(tr`開始使用`, finish));
  if (n) acts.append(btn(tr`上一步`, () => show(n - 1)));
  box.hidden = true;
  return box;
}
const step = el('div', 'gr-sm');
function show(n) {
  pages.forEach((p, i) => { p.hidden = i !== n; });
  step.textContent = tr`第 ${n + 1} 步，共 3 步`;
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

let level = 'B1';
async function finish() {
  try {
    await api('PUT', '/api/settings', { levels: { en: level }, setup_done: true });
    location.href = '/';
  } catch (e) { toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`); }
}

try {
  from = await Sources.load();
  level = from.values.levels.en ?? 'B1';
  const library = el('div'), model = el('div'), source = el('div', 'u-from'), quote = el('div', 'u-text', ORIGINAL);
  from.library(library, { first: true });
  from.folder(library);
  from.model(model);
  if (last) from.event(last);
  quote.lang = 'en';
  source.append(el('div', 'gr-sm', tr`原文，《傲慢與偏見》開頭`), quote);
  pages = [
    page(0, tr`書放在哪裡`, tr`選擇你存放 EPUB 的資料夾，裡面的英文書會直接列出來。有用 Calibre 就選 Calibre 的書庫資料夾；沒有的話，選一般放 EPUB 的資料夾就好。只選一種也可以。只讀取，不會改動你的檔案。`,
      el('p', 'gr-sm', tr`兩種都不選也沒關係：之後把 EPUB 檔直接拖進書架那一頁，或按〔加入書籍〕，就會加進書架。`), library),
    page(1, tr`模型`, tr`改寫、翻譯都在這台電腦上做，需要一個模型檔和 llama.cpp。下載可以在背景進行，不用在這裡等。不想下載的話直接按〔下一步〕，之後可以在〔設定〕的「模型」改用外部 API（照用量付錢）；都沒有也能讀原文、查詞典。`, model),
    page(2, tr`難度`, tr`挑一個讀起來順、偶爾有幾個生字的。閱讀時隨時可以換。`, source, levels(level, (v) => { level = v; })),
  ];
  const head = el('div', 'gr-row');
  head.append(el('h1', 'gr-t-page', 'graded-reader'), nativeSelect(await api('GET', '/api/packs'), (e) => toast.say(e.message))); // 看不懂這個語言的人，第一眼就要找得到
  app.append(head, step, ...pages);
  show(0);
} catch (e) {
  console.error('[gr]', e);
  app.append(el('p', 'gr-is-bad', e.code ? e.message : tr`小程式沒有在執行，開啟後重新整理。`));
}
