// 匯出學習資料：單字、收藏的句子、書籤做成一個檔案。單詞本與書裡的目錄打開的是同一個視窗，只是一開始勾的不一樣。
// 小程式給原始資料（study.py），挑哪些、檔案長什麼樣子都在這裡：簡體繁體、母語、網址都跟著這個頁面。
import { btn, dialog, el, setOff } from '/ui/gr-ui.js';
import { locale, tr } from '/ui/text.js';
import { api } from './reader/store.js';
import { dictText, homeText } from './hanzi.js';

const DAY_S = 86400;
const SPANS = [[0, tr`全部`], [7, tr`最近 7 天`], [30, tr`最近 30 天`], [90, tr`最近 90 天`]];
const NAMES = { words: tr`單字`, sentences: tr`句子`, marks: tr`書籤` };
const MANY = { words: (n) => tr`單字 ${n}`, sentences: (n) => tr`句子 ${n}`, marks: (n) => tr`書籤 ${n}` };
const FORMATS = {
  html: [tr`網頁（閱讀、列印）`, 'html', 'text/html', tr`用瀏覽器打開，左邊原文、右邊意思，可以遮住右邊考自己。要紙本或 PDF 就從瀏覽器列印。`],
  csv: [tr`表格（CSV）`, 'csv', 'text/csv', tr`用 Excel、Google 試算表打開，一列一筆。`],
  md: ['Markdown', 'md', 'text/markdown', tr`貼到 Obsidian、Notion 這類筆記軟體。`],
  anki: [tr`Anki 卡片`, 'txt', 'text/plain', tr`在 Anki 按〔匯入檔案〕，一本書一副牌，正面是原文、背面是意思。書籤要有摘錄也有筆記才做得成卡片。`],
};
const pad = (n) => String(n).padStart(2, '0');
const dated = (t) => { const d = new Date(t * 1000); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
const linkOf = (x) => `${location.origin}/read/${x.book_id}#cfi=${encodeURIComponent(x.cfi)}`;

/** 小程式給的整理好：該換成簡體或繁體的換好，每一筆寫上在哪一本（key）。 */
export async function loadStudy() {
  const got = await api('GET', '/api/study');
  const keyOf = (x) => (x.book_id == null ? `t${x.title}` : `b${x.book_id}`), titles = new Map();
  const place = (x) => {
    const key = keyOf(x), book = got.books[x.book_id];
    if (!titles.has(key)) titles.set(key, book?.title || x.title || tr`沒有書名`);
    return { ...x, key, link: book?.on_shelf && x.cfi ? linkOf(x) : '' };
  };
  const words = got.words.map((w) => ({ ...w, at: w.added_at, zh: w.from_model ? homeText(w.zh) : dictText(w.zh), met: w.met.map((c) => place({ ...c, zh: homeText(c.zh), sense: homeText(c.sense) })) }));
  for (const w of words) if (!w.met.length) titles.set(w.key = `l${w.list ?? ''}`, w.list || tr`單字表`);
  return { titles, words, sentences: got.sentences.map((s) => place({ ...s, at: s.added_at, zh: homeText(s.zh), why: homeText(s.why) })), marks: got.marks.map(place) };
}

/** 照選的挑出來，一本書一組：[{ title, words, sentences, marks }]。一個字在好幾本都查過：看全部時放在第一次遇到的那本，只看一本時用那一本的句子。 */
export function pickStudy(data, { what, book = '', days = 0 }, now = Date.now() / 1000) {
  const groups = new Map(), late = (x) => !days || x.at >= now - days * DAY_S;
  const put = (key, kind, x) => { if (book && key !== book) return; if (!groups.has(key)) groups.set(key, { key, title: data.titles.get(key), words: [], sentences: [], marks: [] }); groups.get(key)[kind].push(x); };
  if (what.includes('words')) for (const w of data.words) {
    if (!late(w)) continue;
    const key = w.met.length ? (book && w.met.some((c) => c.key === book) ? book : w.met.at(-1).key) : w.key;
    put(key, 'words', { ...w, seen: w.met.find((c) => c.key === key) });
  }
  for (const kind of ['sentences', 'marks']) if (what.includes(kind)) for (const x of data[kind]) if (late(x)) put(x.key, kind, x);
  for (const g of groups.values()) for (const kind of ['words', 'sentences']) g[kind].sort((a, b) => a.at - b.at); // 照遇到的先後；書籤已經照書的順序
  const last = (g) => g.key.startsWith('l'); // 單字表排在書的後面
  return [...groups.values()].sort((a, b) => last(a) - last(b) || a.title.localeCompare(b.title, locale));
}
const countOf = (groups, kind) => groups.reduce((n, g) => n + g[kind].length, 0);
const summed = (groups) => Object.keys(NAMES).map((k) => [k, countOf(groups, k)]).filter(([, n]) => n).map(([k, n]) => MANY[k](n)).join('　');
const carded = (m) => m.excerpt && m.note;
const nameOf = (m) => m.name || m.note || m.excerpt || dated(m.at);
const whereOf = (m) => [m.chapter, `${Math.round(m.fraction * 100)}%`, dated(m.at)].filter(Boolean).join(' · ');

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
/** 句子裡把那個字標出來。make(字) 給標好的，put 處理其他的字。 */
function marked(text, word, make, put) {
  const at = word ? [...text.matchAll(new RegExp(`(^|[^\\p{L}\\p{M}])(${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})(?![\\p{L}\\p{M}])`, 'gu'))][0] : null;
  const from = at ? at.index + at[1].length : text.indexOf(word || '\0');
  return from < 0 ? put(text) : put(text.slice(0, from)) + make(put(text.slice(from, from + word.length))) + put(text.slice(from + word.length));
}
const said = (w) => w.seen?.shown || w.seen?.sentence || '';

// ---- 網頁 ----
const LOOK = `:root{color-scheme:light dark;--page:#f4f4f5;--box:#fff;--ink:#18181b;--dim:#62626b;--line:#e4e4e7;--on:#2563eb}
@media (prefers-color-scheme:dark){:root{--page:#18181b;--box:#232326;--ink:#ececee;--dim:#a1a1aa;--line:#3a3a40;--on:#8ab4ff}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:16px/1.6 -apple-system,"Segoe UI","Noto Sans TC","Microsoft JhengHei",sans-serif}
main{max-width:900px;margin:0 auto;padding:24px 16px 64px}h1{font-size:22px;line-height:1.3;margin:0}h2{font-size:19px;line-height:1.35;margin:32px 0 8px}h3{font-size:15px;margin:20px 0 6px;color:var(--dim)}
header{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:space-between}.d{color:var(--dim);font-size:14px;line-height:1.5}
.hide{font:inherit;font-size:15px;color:var(--ink);background:var(--box);border:1px solid var(--line);border-radius:8px;padding:6px 16px;cursor:pointer}
.t{background:var(--box);border:1px solid var(--line);border-radius:12px}
.r{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);break-inside:avoid;overflow-wrap:anywhere}.r+.r{border-top:1px solid var(--line)}.r>*{padding:10px 16px}.r>.c{border-left:1px solid var(--line)}
.w{font-size:18px;font-weight:600}.n{white-space:pre-wrap}.c>*+*,.l>*+*{margin-top:4px}ul{margin:0;padding-left:20px}a{color:var(--on)}
.off .c:not(.see)>*{visibility:hidden}.off .c{cursor:pointer}
@media print{:root{--page:#fff;--box:#fff;--ink:#000;--dim:#555;--line:#bbb;--on:#000}body{font-size:12pt}main{max-width:none;padding:0}.hide{display:none}h2,h3{break-after:avoid}a{text-decoration:none}}`;
export function asHtml(groups, title) {
  const row = (left, right) => `<div class="r"><div class="l">${left.filter(Boolean).join('')}</div><div class="c">${right.filter(Boolean).join('')}</div></div>`;
  const dim = (s) => (s ? `<div class="d">${s}</div>` : ''), p = (s, lang) => (s ? `<div${lang ? ` lang="${esc(lang)}"` : ''}>${esc(s)}</div>` : '');
  const from = (x, text) => (x?.link ? `<a href="${esc(x.link)}">${esc(text)}</a>` : esc(text));
  const part = (kind, rows) => (rows.length ? `<h3>${esc(MANY[kind](rows.length))}</h3><div class="t">${rows.join('')}</div>` : '');
  const body = groups.map((g) => `<section>${groups.length > 1 || g.title !== title ? `<h2>${esc(g.title)}</h2>` : ''}`
    + part('words', g.words.map((w) => row([`<div><span class="w" lang="${esc(w.lang)}">${esc(w.word)}</span>${w.ipa ? ` <span class="d">${esc(w.ipa)}</span>` : ''}</div>`, said(w) && `<div class="d" lang="${esc(w.lang)}">${marked(said(w), w.seen.surface, (x) => `<b>${x}</b>`, esc)}</div>`],
      [p(w.zh), dim(esc(w.seen?.sense)), dim(esc(w.seen?.zh))])))
    + part('sentences', g.sentences.map((s) => row([p(s.text, s.lang), dim(from(s, s.chapter || (s.link ? tr`到書裡看` : '')))], [p(s.shown, s.lang), p(s.zh), s.why && `<ul class="d">${s.why.split('\n').map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`])))
    + part('marks', g.marks.map((m) => row([p(m.excerpt || nameOf(m)), dim(from(m, whereOf(m)))], [m.excerpt && p(m.name), m.note && `<div class="n">${esc(m.note)}</div>`])))
    + '</section>').join('');
  return `<!DOCTYPE html><html lang="${esc(locale)}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(title)}</title><style>${LOOK}</style></head><body><main>`
    + `<header><div><h1>${esc(title)}</h1><div class="d">${esc(tr`${dated(Date.now() / 1000)} 匯出`)}　${esc(summed(groups))}</div></div><button type="button" class="hide" aria-pressed="false">${esc(tr`遮住右邊`)}</button></header>${body}</main>`
    + `<script>(function(){var b=document.querySelector(".hide"),t=${JSON.stringify([tr`遮住右邊`, tr`全部顯示`]).replace(/</g, '\\u003c')};b.onclick=function(){var on=document.body.classList.toggle("off");b.textContent=t[on?1:0];b.setAttribute("aria-pressed",on);document.querySelectorAll(".see").forEach(function(x){x.classList.remove("see")})};document.addEventListener("click",function(e){var c=e.target.closest(".c");if(c&&document.body.classList.contains("off"))c.classList.toggle("see")})})()</script></body></html>`;
}

// ---- 表格：一列一筆，三種用同一組欄位 ----
export function asCsv(groups) {
  // 開頭是 = + - @ 的，試算表會當成算式：前面加一個空白就是文字
  const cell = (v) => { const s = String(v ?? ''); return `"${(/^[=+\-@\t\r]/.test(s) ? ` ${s}` : s).replace(/"/g, '""')}"`; };
  const rows = [[tr`種類`, tr`書`, tr`原文`, tr`音標`, tr`意思`, tr`書裡的句子`, tr`句子的翻譯`, tr`改寫`, tr`筆記`, tr`章節`, tr`位置`, tr`日期`, tr`連結`]];
  for (const g of groups) {
    for (const w of g.words) rows.push([NAMES.words, g.title, w.word, w.ipa, [w.zh, w.seen?.sense].filter(Boolean).join('\n'), said(w), w.seen?.zh, '', '', w.seen?.chapter, '', dated(w.at), w.seen?.link]);
    for (const s of g.sentences) rows.push([NAMES.sentences, g.title, s.text, '', s.zh, '', '', s.shown, s.why, s.chapter, '', dated(s.at), s.link]);
    for (const m of g.marks) rows.push([NAMES.marks, g.title, m.excerpt || nameOf(m), '', '', '', '', '', m.note, m.chapter, `${Math.round(m.fraction * 100)}%`, dated(m.at), m.link]);
  }
  return `\ufeff${rows.map((r) => r.map(cell).join(',')).join('\r\n')}\r\n`; // 開頭那個字：Excel 才知道是 UTF-8
}

// ---- Markdown ----
export function asMd(groups, title) {
  const plain = (s) => String(s ?? '').replace(/([\\`*_[\]<>#|])/g, '\\$1'), one = (s) => plain(s).replace(/\s*\n\s*/g, ' ');
  const quote = (s) => plain(s).split('\n').map((x) => `> ${x}`).join('\n'), out = [`# ${one(title)}`, `${tr`${dated(Date.now() / 1000)} 匯出`}　${summed(groups)}`];
  const from = (x, text) => (x.link ? `[${one(text)}](${x.link})` : one(text));
  for (const g of groups) {
    out.push(`## ${one(g.title)}`);
    if (g.words.length) out.push(`### ${MANY.words(g.words.length)}`, g.words.map((w) => [`- **${one(w.word)}** ${one([w.ipa, w.zh].filter(Boolean).join('　'))}`, said(w) && `  - ${marked(said(w).replace(/\s*\n\s*/g, ' '), w.seen.surface, (x) => `**${x}**`, plain)}`, w.seen?.zh && `  - ${one(w.seen.zh)}`].filter(Boolean).join('\n')).join('\n'));
    if (g.sentences.length) out.push(`### ${MANY.sentences(g.sentences.length)}`, ...g.sentences.map((s) => [quote(s.text), one(s.shown), one(s.zh), s.why && s.why.split('\n').map((x) => `- ${one(x)}`).join('\n'), s.chapter && from(s, s.chapter)].filter(Boolean).join('\n\n')));
    if (g.marks.length) out.push(`### ${MANY.marks(g.marks.length)}`, ...g.marks.map((m) => [m.excerpt ? quote(m.excerpt) : `**${one(nameOf(m))}**`, m.note && plain(m.note), from(m, whereOf(m))].filter(Boolean).join('\n\n')));
  }
  return `${out.join('\n\n')}\n`;
}

// ---- Anki：Tab 分隔的文字檔，前面幾行說明每一欄是什麼。第一欄是這張卡片的身分，再匯入一次會更新、不會變兩張 ----
export function asAnki(groups) {
  const flat = (s) => esc(s).replace(/\t/g, ' ').replace(/\r?\n/g, '<br>'), join = (...x) => x.filter(Boolean).join('<br>'), rows = [];
  for (const g of groups) {
    const deck = g.title.replace(/::+/g, ':').replace(/[\t\r\n"]+/g, ' '), add = (id, front, back) => rows.push([`graded-reader-${id}`.replace(/\s+/g, '-'), front, back, deck].join('\t'));
    for (const w of g.words) add(`word-${w.lang}-${esc(w.word)}`, join(`<b>${flat(w.word)}</b>`, said(w) && marked(said(w), w.seen.surface, (x) => `<b>${x}</b>`, flat)), join(flat(w.ipa), flat(w.zh), flat(w.seen?.sense), flat(w.seen?.zh)));
    for (const s of g.sentences) add(`sentence-${s.at}`, flat(s.text), join(flat(s.shown), flat(s.zh), flat(s.why)));
    for (const m of g.marks) if (carded(m)) add(`mark-${m.at}`, flat(m.excerpt), flat(m.note));
  }
  return `#separator:tab\n#html:true\n#guid column:1\n#deck column:4\n${rows.join('\n')}\n`;
}
const MAKE = { html: asHtml, csv: asCsv, md: asMd, anki: asAnki };

function save(name, text, type) {
  const a = el('a');
  a.href = URL.createObjectURL(new Blob([text], { type: `${type};charset=utf-8` }));
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}

/** 打開視窗。what：一開始勾哪幾種；book：{ id, title } 只看這一本，沒給就是全部的書。 */
export function openExport({ what = ['words', 'sentences'], book = null } = {}) {
  const d = dialog(tr`匯出學習資料`), chosen = new Set(what), picks = el('div', 'gr-picks gr-three'), wrong = el('div', 'gr-sm gr-is-bad'), about = el('div', 'gr-sm');
  let data = null, groups = [];
  wrong.setAttribute('role', 'status');
  const kinds = Object.entries(NAMES).map(([k, name]) => {
    const b = btn(name, () => { chosen.has(k) ? chosen.delete(k) : chosen.add(k); draw(); });
    picks.append(b);
    return [k, name, b];
  });
  picks.setAttribute('role', 'group');
  picks.setAttribute('aria-label', tr`匯出什麼`);
  const row = (name, options) => {
    const box = el('div', 'gr-row'), s = el('select', 'gr-input gr-two3');
    s.setAttribute('aria-label', name);
    s.append(...options.map(([v, t]) => new Option(t, v)));
    s.addEventListener('change', () => draw());
    box.append(el('span', '', name), s);
    return [box, s];
  };
  const [which, books] = row(tr`哪些書`, [['', tr`全部的書`]]), [when, span] = row(tr`哪段時間`, SPANS), [how, format] = row(tr`格式`, Object.entries(FORMATS).map(([k, [t]]) => [k, t]));
  const acts = el('div', 'gr-acts gr-thirds'), go = btn(tr`匯出`, () => {
    const [, end, type] = FORMATS[format.value], title = books.value ? data.titles.get(books.value) : tr`學習資料`;
    save(`${(books.value ? `${title} - ${tr`學習資料`}` : `${title} ${dated(Date.now() / 1000)}`).replace(/[\\/:*?"<>|\u0000-\u001f]+/g, ' ').slice(0, 120).trim()}.${end}`, MAKE[format.value](groups, title), type);
    d.close();
  });
  go.dataset.main = '';
  acts.append(go, btn(tr`取消`, () => d.close()));
  function draw() {
    const at = { book: books.value, days: Number(span.value) }, all = data && pickStudy(data, { ...at, what: Object.keys(NAMES) });
    for (const [k, name, b] of kinds) {
      b.textContent = all ? MANY[k](countOf(all, k)) : name;
      b.setAttribute('aria-pressed', String(chosen.has(k)));
    }
    about.textContent = FORMATS[format.value][3];
    groups = data ? pickStudy(data, { ...at, what: [...chosen] }) : [];
    const some = format.value === 'anki' ? groups.some((g) => g.words.length || g.sentences.length || g.marks.some(carded)) : groups.length;
    setOff(go, !some, !data ? tr`還在讀` : !chosen.size ? tr`先選要匯出什麼` : tr`選的這些沒有東西可以匯出`);
  }
  d.node.append(el('div', 'gr-t-sec', tr`匯出什麼`), picks, which, when, how, about, wrong, acts);
  draw();
  d.open();
  loadStudy().then((got) => {
    data = got;
    if (book && !got.titles.has(`b${book.id}`)) got.titles.set(`b${book.id}`, book.title);
    books.append(...[...got.titles].sort((a, b) => a[0].startsWith('l') - b[0].startsWith('l') || a[1].localeCompare(b[1], locale)).map(([k, t]) => new Option(t, k)));
    if (book) books.value = `b${book.id}`;
    draw();
  }).catch((e) => { console.error('[gr]', e); wrong.textContent = e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`; });
}
