// 設定檔：匯出成一個檔案、匯入前先看每一格會怎樣、30 天內可以復原。書架的〔設定〕與閱讀設定的「設定檔」用同一份。
// 閱讀的樣子由 reader/share.js 看；一般設定的名稱在這裡；提示詞、每本書自己的、外部 API 由小程式看（graded_reader/setfile.py）。
import { btn, dialog, el, setOff, tree } from '/ui/gr-ui.js';
import { locale, tr } from '/ui/text.js';
import { langName } from './two.js';
import { dropFont, fontOf, keepFont } from './reader/fonts.js';
import { NUMBERS } from './reader/labels.js';
import { LEAVES as READING, Look, line, ours } from './reader/share.js';
import { api, settled } from './reader/store.js';

const FORMAT = 1, KIND = 'settings', OLD = 'reading-settings', FILE_MAX = 400e6;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const flip = (v) => (v ? tr`開` : tr`關`), one = (names) => (v) => names[v] ?? String(v), text = String;
const WHAT = one({ simple: tr`改寫`, original: tr`原文`, zh: tr`翻譯` });
const VIEW = one({ rewrite: tr`改寫`, zh: tr`翻譯`, original: tr`原文`, compare: tr`對照` });
const count = (key) => [NUMBERS[key][0], (v) => String(v / (NUMBERS[key][2] ?? 1))];
/** 每種語言各記一個的，一種語言一行。 */
const each = (tell) => (name, was, now) => Object.entries(now).filter(([c, v]) => !same(v, was[c])).map(([c, v]) => (was[c] === undefined ? `${langName(c)} ${tell(v)}` : `${langName(c)} ${tell(was[c])} → ${tell(v)}`));
/** 說不清楚的只說不一樣。 */
const differ = (name) => [tr`${name}跟這台不一樣`];
/** 一般設定分在哪一格、怎麼說：{ 格: { 設定: [名稱, 一個值怎麼寫, 整句怎麼寫] } }。新設定沒有分到，tests/test_setfile.py 會擋。 */
export const PLAIN = {
  langs: { native: [tr`母語`, (v) => langName(v)], languages: [tr`勾選的語言`, (v) => v.map((c) => langName(c)).join(tr`、`)] },
  levels: { levels: [tr`難度`, null, each(text)], versions: [tr`平常看哪兩份`, null, differ] },
  sides: { sides: [tr`左右兩頁`, null, each((two) => two.map(WHAT).join(' ⇄ '))], compare_left: [tr`左邊`, WHAT], compare_right: [tr`右邊`, WHAT], mode: [tr`平常用`, VIEW], single: [tr`單頁`, VIEW], alone: [tr`單頁`, null, each((v) => ({ original: tr`原文`, '*': tr`改寫` })[v] ?? v)], compare_source: [tr`對照時帶出原文`, flip] },
  script: { script: [tr`簡體或繁體`, one({ as: tr`原樣`, hant: tr`繁體`, hans: tr`簡體` })] },
  ahead: { ...Object.fromEntries(['pages_first', 'pages_stock', 'near_levels', 'near_pages', 'dwell_ms', 'batch_words', 'retries'].map((k) => [k, count(k)])), redo_on_back: [tr`往回翻也換成現在的難度`, flip], mark_seconds: count('mark_seconds') },
  prep: { prep: [tr`背景處理`, flip] },
  words: { auto_add: [tr`自動加入單詞本`, flip], hover_sentence: [tr`標出滑鼠移到的句子`, flip] },
  mix: { mix_ratio: count('mix_ratio'), mix_line: [tr`底線`, flip] },
  daily: { review_day: [tr`一天幾個字`, text], review_way: [tr`複習方式`, one({ read: tr`認字`, type: tr`拼字`, story: tr`短文`, sentences: tr`句子` })], review_type: [tr`複習的文字`, null, differ] },
  story: { story_genres: [tr`短文的類型`, null, differ], story_size: [tr`長度`, one({ short: tr`短`, medium: tr`中`, long: tr`長` })], story_ahead: [tr`先寫好`, flip] },
  order: { shelf_sort: [tr`排序`, one({ added: tr`最近讀過`, title: tr`書名順序`, author: tr`作者順序` })], shelf_lang: [tr`語言`, (v) => (!v ? tr`全部語言` : v === 'none' ? tr`沒標語言` : langName(v))], shelf_rows: [tr`我的書架幾列`, text], library_rows: [tr`全部書籍幾列`, text], shelf_fold: [tr`折起我的書架`, flip], library_fold: [tr`折起全部書籍`, flip] },
  cards: { shelf_hide: [tr`書卡顯示哪些`, null, differ] },
};
const TREE = [
  [tr`閱讀的樣子`, [['text', tr`文字`], ['layout', tr`版面`], ['color', tr`顏色`], ['turn', tr`翻頁`], ['show', tr`顯示與隱藏`], ['keys', tr`快速鍵`], ['fonts', tr`上傳的字型`], ['profiles', tr`其他設定檔`]]],
  [tr`語言與難度`, [['langs', tr`母語與勾選的語言`], ['levels', tr`每種語言看哪一級`], ['sides', tr`左右放什麼`], ['script', tr`簡體繁體`]]],
  [tr`改寫與翻譯`, [['ahead', tr`先備好幾頁`], ['prep', tr`背景處理`], ['prompts', tr`改過的提示詞`]]],
  [tr`查字與複習`, [['words', tr`自動加入單詞本`], ['mix', tr`練單字`], ['daily', tr`每天幾個字`], ['story', tr`短文`]]],
  [tr`書架`, [['order', tr`排序與列數`], ['cards', tr`書卡顯示哪些`]]],
  [tr`每本書自己的`, [['book_level', tr`難度`], ['book_prep', tr`要處理什麼`], ['book_lang', tr`語言`]]],
  [tr`外部 API`, [['api', tr`網址與模型`], ['caps', tr`每月上限`], ['secrets', tr`金鑰`]]],
];
const ALL = TREE.flatMap(([, leaves]) => leaves.map(([key]) => key));
const server = (leaf) => (leaf === 'secrets' ? 'keys' : leaf); // 「keys」在閱讀的樣子裡是快速鍵
const ASKED = ['prompts', 'book_level', 'book_prep', 'book_lang', 'api', 'caps', 'secrets'];

const bytes64 = (data) => new Promise((done, wrong) => { const r = new FileReader(); r.onload = () => done(r.result.slice(r.result.indexOf(',') + 1)); r.onerror = () => wrong(r.error); r.readAsDataURL(new Blob([data])); });
const bytesOf = (s) => { const raw = atob(s), out = new Uint8Array(raw.length); for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i); return out.buffer; };
const day = (at) => new Date(at).toLocaleDateString(locale, { year: 'numeric', month: 'numeric', day: 'numeric' });

/** v1.1 匯出的只有閱讀設定，分成十格。 */
function older(d) {
  const { items } = d, sets = {}, use = {};
  for (const view of ['single', 'compare']) for (const lang of ['en', 'zh']) if (items[`${view}_${lang}`]) { (sets[lang] ??= {})[view] = { name: '', values: items[`${view}_${lang}`] }; use[`${view}_${lang}`] = view; }
  const out = { ...(Object.keys(sets).length ? { text: { sets, use } } : {}), ...(items.single || items.compare ? { layout: { ...items.single, ...items.compare } } : {}) };
  for (const k of ['color', 'turn', 'show', 'keys']) if (items[k]) out[k] = items[k];
  return { ...d, items: out };
}
export function parse(content) {
  let d;
  try { d = JSON.parse(content); } catch { d = null; }
  if (d?.app !== 'graded-reader' || ![KIND, OLD].includes(d.kind) || !d.items || typeof d.items !== 'object') throw new Error(tr`這不是從這裡匯出的設定。`);
  if (!(d.format <= FORMAT)) throw new Error(tr`這是比較新的版本匯出的，先更新這裡的程式。`);
  return d.kind === OLD ? older(d) : d;
}

async function load(book) {
  await settled(); // 剛改的先存完，讀到的才是現在的
  const [has, { values, spec }] = await Promise.all([api('GET', '/api/setfile'), api('GET', '/api/settings')]);
  return { has, values, spec, can: new Set(has.can), reading: new Look(values.reader, book, values, spec) };
}
/** 這個人看得到哪幾格：外部 API 只有管理者，全家共用的只有管理者改得了。 */
const shown = ({ has, can }) => TREE.map(([name, leaves]) => [name, leaves.filter(([key]) => (PLAIN[key] ? Object.keys(PLAIN[key]).some((k) => can.has(k)) : !['api', 'caps', 'secrets'].includes(key) || has.outside))]).filter(([, leaves]) => leaves.length);

/** 書架的〔設定〕、閱讀設定的「設定檔」：匯出、匯入、復原三列。book＝在書裡時這本書的編號。 */
export function setfileRows(box, book = null) {
  const row = (name, b) => { const r = el('div', 'gr-row'); r.append(el('span', '', name), b); return r; };
  const said = el('div', 'gr-sm'), undo = el('div', 'gr-row'), undoText = el('span', 'gr-sm');
  const file = el('input');
  file.type = 'file';
  Object.assign(file, { accept: '.json,application/json', hidden: true, id: 'set-bring' });
  said.setAttribute('role', 'status');
  said.hidden = undo.hidden = true;
  const tell = (words, bad = false) => { said.textContent = words; said.hidden = !words; said.classList.toggle('gr-is-bad', bad); };
  const go = (work) => async () => { tell(''); try { await work(); } catch (e) { tell(e.message, true); } };
  file.addEventListener('change', async () => {
    const f = file.files[0];
    file.value = '';
    if (f) await go(async () => { if (f.size > FILE_MAX) throw new Error(tr`這不是從這裡匯出的設定。`); await bring(parse(await f.text()), f.name, await load(book)); })();
  });
  const again = btn(tr`復原`, go(async () => {
    await settled();
    fresh();
    try { for (const id of (await api('POST', '/api/setfile/undo', {})).fonts ?? []) await dropFont(id); } catch (e) { stay(); throw e; }
    reload(tr`已換回匯入之前的。`);
  }));
  undo.append(undoText, again);
  box.append(el('div', 'gr-sm', tr`存成一個檔案，可以備份，或拿到另一台裝置匯入。書、單字、閱讀進度不在裡面。`),
    row(tr`匯出設定`, btn(tr`匯出`, go(async () => take(await load(book), (n) => tell(tr`已匯出 ${n} 項。`), (e) => tell(e.message, true))))), row(tr`匯入設定`, btn(tr`匯入`, () => file.click())), file, said, undo);
  api('GET', '/api/setfile').then(({ undo: x }) => { if (x) { undoText.textContent = tr`${day(x.at * 1000)} 匯入過「${x.name}」，30 天內可以換回匯入之前的`; undo.hidden = false; } }).catch((e) => { if (e.code) console.error('[gr]', e); });
}

const { dataset } = document.documentElement;
const fresh = () => { dataset.bringing = '1'; }, stay = () => { delete dataset.bringing; }; // 這一頁自己會重新載入，先不要理別人的通知（live.js）
function reload(words) {
  try { sessionStorage.setItem('gr-said', words); } catch { /* 不能存就不說 */ }
  if (location.pathname === '/') history.replaceState(null, '', '/#set=data');
  location.reload();
}
/** 重新載入之後要說的話。 */
export function saidBefore() {
  try { const words = sessionStorage.getItem('gr-said'); sessionStorage.removeItem('gr-said'); return words; } catch { return null; }
}

// ---- 匯出 ----
function take(from, done, wrong) {
  const { has, values, can, reading } = from, d = dialog(tr`匯出設定`), acts = el('div', 'gr-acts');
  const off = (key) => (PLAIN[key] ? '' : READING.includes(key) ? (reading.now(key) ? '' : ['fonts', 'profiles'].includes(key) ? tr`這台沒有` : tr`這台沒改過`) : has.has.includes(server(key)) ? '' : ['api', 'caps', 'secrets'].includes(key) ? tr`這台沒有` : tr`這台沒改過`);
  const groups = shown(from).map(([name, leaves]) => ({ name, items: leaves.map(([key, text_]) => ({ key, name: text_, off: off(key) })) }));
  let chosen = groups.flatMap((g) => g.items).filter((x) => !x.off).map((x) => x.key);
  const save = async (password) => {
    const items = {}, asked = chosen.filter((k) => ASKED.includes(k));
    for (const key of chosen) {
      if (PLAIN[key]) items[key] = Object.fromEntries(Object.keys(PLAIN[key]).filter((k) => can.has(k)).map((k) => [k, values[k]]));
      else if (key === 'fonts') { items.fonts = []; for (const f of reading.now(key)) { const got = await fontOf(f.id); if (got) items.fonts.push({ name: f.name, fileName: f.fileName, format: f.format, data: await bytes64(got.data) }); } } else if (READING.includes(key)) items[key] = reading.now(key);
    }
    if (asked.length) { const got = (await api('POST', '/api/setfile/take', { leaves: asked.map(server), password })).items; for (const key of asked) if (got[server(key)]) items[key] = got[server(key)]; }
    const a = el('a'), now = new Date(), two = (n) => String(n).padStart(2, '0');
    a.href = URL.createObjectURL(new Blob([JSON.stringify({ app: 'graded-reader', kind: KIND, format: FORMAT, at: now.toISOString(), profile: reading.theme?.name ?? '', items }, null, 1)], { type: 'application/json' }));
    a.download = tr`graded-reader-設定-${`${now.getFullYear()}${two(now.getMonth() + 1)}${two(now.getDate())}`}.json`;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    d.close();
    done(Object.keys(items).length);
  };
  const go = btn(tr`匯出`, () => { if (chosen.includes('secrets')) askKey(has, save, () => { chosen = chosen.filter((k) => k !== 'secrets'); return save(); }); else save().catch((e) => { d.close(); wrong(e); }); });
  const list = tree(tr`全部設定`, groups, (v) => { chosen = ALL.filter((k) => v.includes(k)); setOff(go, !v.length, tr`先勾要匯出的`); }, tr`要匯出哪幾樣`);
  d.node.classList.add('gr-wider');
  acts.append(go, btn(tr`取消`, () => d.close()));
  d.node.append(el('div', 'gr-sm', tr`每一格都可以單獨勾選；勾大類，底下的一起。`), list.node, acts);
  d.open();
}
const secret = (id, name, kind) => { const f = el('div', 'gr-field'), l = el('label', '', name), i = el('input', 'gr-input gr-w3'); i.type = 'password'; i.id = l.htmlFor = id; i.autocomplete = kind; f.append(l, i); return [f, i]; };
/** 金鑰要不要一起備份，由使用者決定。 */
function askKey({ keys, min }, save, without) {
  const d = dialog(tr`要備份金鑰嗎？`), care = el('div', 'gr-care'), acts = el('div', 'gr-acts'), [field, input] = secret('set-pass', tr`密碼`, 'new-password'), said = el('div', 'gr-sm gr-is-bad');
  care.append(el('b', '', tr`這個設定檔要給別人參考或套用的話，請不要備份金鑰`), tr`，拿到的人可能會用到你的金鑰，花到你的錢。只有自己用的話，問題不大。`);
  said.setAttribute('role', 'alert');
  said.hidden = true;
  const run = (work) => async () => { try { await work(); d.close(); } catch (e) { said.textContent = e.message; said.hidden = false; } };
  const yes = btn(tr`備份金鑰`, run(() => save(input.value))), ready = () => setOff(yes, input.value.length < min, tr`密碼至少要 ${min} 個字`);
  input.addEventListener('input', ready);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) yes.click(); });
  ready();
  acts.append(btn(tr`不備份`, run(without)), yes, btn(tr`取消`, () => d.close()));
  d.node.append(el('div', 'gr-sm', tr`你存了 ${keys} 組外部 API 的金鑰。`), care, el('div', 'gr-sm', tr`要備份就設一個密碼，匯入時輸入同一個。忘記密碼的話，其他設定照樣能匯入，只有金鑰要重填。`), field, said, acts);
  d.open();
}

// ---- 匯入 ----
async function bring(d, name, from) {
  const { values, spec, can, reading } = from, wrong = new Set(), got = {}, seen = {}, plain = {}, asked = {};
  for (const [, leaves] of shown(from)) {
    for (const [key] of leaves) {
      const x = d.items[key];
      if (x === undefined || x === null) continue;
      if (READING.includes(key)) { const good = reading.read(key, x, wrong); if (good && (!Array.isArray(good) || good.length)) { got[key] = good; seen[key] = reading.compare(key, good); } } else if (PLAIN[key]) Object.assign(plain, Object.fromEntries(Object.entries(x).filter(([k]) => k in PLAIN[key] && can.has(k))));
      else asked[server(key)] = x;
    }
  }
  const back = await api('POST', '/api/setfile/look', { items: asked, settings: plain });
  for (const key of ASKED) if (back.items[server(key)]) { got[key] = asked[server(key)]; seen[key] = back.items[server(key)]; }
  for (const [key, all] of Object.entries(PLAIN)) {
    const here = Object.entries(all).filter(([k]) => k in back.settings), change = here.filter(([k]) => !within(values[k], back.settings[k]));
    for (const k of back.wrong) if (all[k]) wrong.add(all[k][0]);
    if (!here.length) continue;
    got[key] = Object.fromEntries(here.map(([k]) => [k, back.settings[k]]));
    seen[key] = { state: !change.length ? 's' : change.every(([k]) => untouched(values[k], spec[k].default, back.settings[k])) ? 'a' : 'c',
      say: change.flatMap(([k, [title, say, lines]]) => (lines ? lines(title, values[k], back.settings[k]) : [`${title} ${say(values[k])} → ${say(back.settings[k])}`])) };
  }
  if (!Object.keys(got).length) throw new Error(tr`檔案裡沒有可以匯入的設定。`);

  const box = dialog(tr`匯入設定`), acts = el('div', 'gr-acts'), note = el('div', 'gr-note'), said = el('div', 'gr-sm gr-is-bad'), [pass, input] = secret('set-open', tr`匯出時設的密碼`, 'off');
  const words = { c: [tr`換掉`, tr`跟這台不同，會換掉`], a: [tr`補入`, tr`這台沒有或沒改過，會補入`], s: [tr`不變`, tr`一樣，不變`], x: [tr`忽略`, tr`你選了忽略`] }, groups = shown(from).map(([title, leaves]) => ({ name: title, items: leaves.filter(([k]) => seen[k]).map(([k, text_]) => ({ key: k, name: text_, ...seen[k], off: seen[k].state === 's' ? tr`跟這台一樣` : '' })) })).filter((g) => g.items.length);
  const live = groups.flatMap((g) => g.items).filter((x) => !x.off);
  let chosen = live.map((x) => x.key);
  const start = tr`指著或點一格，這裡寫出現在是什麼、會變成什麼。`;
  const tell = (x) => note.replaceChildren(el('div', '', x.name), ...(x.say.length ? x.say : [tr`跟這台一樣。`]).map((s) => el('div', 'gr-sm', s)));
  const ready = () => {
    const lack = chosen.includes('secrets') && !input.value;
    pass.hidden = !chosen.includes('secrets');
    setOff(go, !chosen.length || lack, !live.length ? tr`全部都跟這台一樣` : lack ? tr`先輸入密碼，或把金鑰那一格改成忽略` : tr`先選要匯入的`);
  };
  const go = btn(tr`匯入`, async () => {
    said.hidden = true;
    setOff(go, true, tr`正在匯入`);
    const fonts = [];
    try {
      for (const f of chosen.includes('fonts') ? got.fonts.filter((x) => !reading.fonts.some((y) => y.name === x.name)) : []) {
        const id = `cwfm-font-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
        await keepFont({ id, data: bytesOf(f.data), format: f.format });
        fonts.push({ id, fileName: f.fileName, format: f.format, name: f.name });
      }
      const pick = (list) => chosen.filter((k) => list(k)), settings = Object.assign({}, ...pick((k) => PLAIN[k]).map((k) => got[k]));
      for (const k of ['layout', 'keys']) if (chosen.includes(k)) for (const [s, v] of Object.entries(got[k])) if (ours(s)) settings[s] = v;
      const look = pick((k) => READING.includes(k)), changed = look.length ? reading.put(Object.fromEntries(look.map((k) => [k, got[k]])), line(d.profile, 200) ? d.profile : '', fonts) : {};
      fresh();
      await api('POST', '/api/setfile/put', { name, settings, items: Object.fromEntries(pick((k) => ASKED.includes(k)).map((k) => [server(k), got[k]])), password: input.value, ...changed });
      reload(tr`已匯入 ${chosen.length} 項。要換回來，在「設定檔」按〔復原〕。`);
    } catch (e) {
      stay();
      for (const f of fonts) await dropFont(f.id);
      said.textContent = e.message;
      said.hidden = false;
      ready();
    }
  });
  const list = tree(tr`全部設定`, groups, (v) => { chosen = ALL.filter((k) => v.includes(k)); ready(); }, tr`要匯入哪幾樣`, { words, onAt: tell });
  note.append(el('div', 'gr-sm', start));
  note.setAttribute('aria-live', 'polite');
  note.tabIndex = 0;
  said.setAttribute('role', 'alert');
  said.hidden = true;
  input.addEventListener('input', ready);
  box.node.classList.add('gr-wider');
  acts.append(go, btn(tr`取消`, () => box.close()));
  const title = el('div', 'gr-sm', [name, d.at && !Number.isNaN(Date.parse(d.at)) ? tr`${day(d.at)} 匯出` : ''].filter(Boolean).join(tr`，`));
  title.dataset.user = '';
  box.node.append(title, el('div', 'gr-sm', tr`點一格就改成忽略，再點一次改回來。左邊的勾勾一次管底下全部。`), list.key, list.node, note);
  if (wrong.size) box.node.append(el('div', 'gr-sm gr-is-warn', tr`看不懂、不會匯入的：${[...wrong].join(tr`、`)}`));
  box.node.append(pass, el('div', 'gr-sm', tr`匯入之後 30 天內可以復原。`), said, acts);
  ready();
  box.open();
}
const plainObject = (x) => x && typeof x === 'object' && !Array.isArray(x);
/** 檔案裡的跟這台一樣嗎。每種語言各記一個的只看檔案有的那幾種。 */
const within = (mine, theirs) => (plainObject(theirs) ? Object.entries(theirs).every(([k, v]) => same(v, mine?.[k])) : same(mine, theirs));
const untouched = (mine, usual, theirs) => (plainObject(theirs) ? Object.keys(theirs).every((k) => same(mine?.[k], theirs[k]) || mine?.[k] === undefined) : same(mine, usual));
