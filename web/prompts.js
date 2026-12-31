// 提示詞：每一種分開看、可以改、存之前拿一段試、新舊並排。
import { btn, dialog, el, setOff } from '/ui/gr-ui.js';
import { native, tr } from '/ui/text.js';
import { cost, money, tokens, tryCost } from './cost.js';
import { api } from './reader/store.js';
import { span } from './prep.js';
import { langName, langSelect } from './ready.js';
import { tell } from './sources.js';

const ASKS = { SENSE: tr`查單字`, SENTENCE: tr`查整句`, STORY: tr`複習短文`, WHY: tr`難在哪裡` };
const ABOUT = { SENSE: tr`點一個字時，問它在這句話裡的意思。`, SENTENCE: tr`點兩下查整句時用的。對照頁已經翻好的句子會直接拿來用。`, STORY: tr`複習時把要複習的字寫成一篇短文用的。改了之後，下一篇開始用新的；寫好的不會重寫。`, WHY: tr`收藏的句子按〔難在哪裡〕用的。問過的不會變，要按〔再問一次〕才用新的。` };
/** 改到一半關掉對話框，再打開還在；整頁重新整理才沒有。 */
const drafts = {};

/** here＝就在這台電腦上：外部 API 的價格只有這裡拿得到。 */
export async function openPrompts(lang = 'en', here = true) {
  let got = await api('GET', `/api/prompts?lang=${lang}`);
  const { pack } = got, nameOf = (k) => ASKS[k] ?? (k === pack.tag ? tr`${native}翻譯` : tr`改寫 ${k}`), draft = (k) => `${lang}/${k}`;
  const { sources, now } = here ? await api('GET', '/api/sources') : { sources: [] }, source = sources.find((s) => s.id === now);
  const d = dialog(tr`提示詞`, () => {}), box = d.node, made = new Map(); // made：現在這份試過的，同一段不用再試一次
  let kind = pack.level, busy = false;
  box.classList.add('s-set', 'gr-wide', 'q-edit');
  const field = (label, node, id) => {
    const f = el('div', 'gr-field'), name = el('label', '', label);
    name.htmlFor = node.id = id;
    f.append(name, node);
    return f;
  };
  const area = (rows) => Object.assign(el('textarea', 'gr-area'), { rows, spellcheck: false });

  // ---- 哪一種、內容 ----
  const pick = el('select', 'gr-input'), about = el('div', 'gr-sm'), text = area(11), locked = el('div', 'gr-fixed');
  const which = field(tr`哪一種`, pick, 'q-kind');
  which.append(about);
  if (got.langs.length > 1) { // 每種語言的書各有一份
    const say = langSelect(got.langs.map((code) => ({ code, name: langName(code) })), lang);
    say.addEventListener('change', () => { d.close(); openPrompts(say.value, here); });
    box.append(field(tr`哪種語言的書`, say, 'q-lang'));
  }
  const mine = field(tr`可以改的部分`, text, 'q-text');
  const how = el('div', 'gr-sm'), why = el('div', 'gr-sm');
  mine.append(how);
  const past = el('div', 'gr-row'), pastSays = el('div', 'gr-sm'); // 舊的提示詞做的：不改內容也能重做（程式更新換了原本的提示詞時用）
  past.append(pastSays, btn(tr`重做舊的`, () => save1()));
  const whose = el('div', 'gr-sm'); // 改的給誰用：只有一個人時不用寫
  box.append(whose, which, mine, past, why, locked);

  // ---- 試 ----
  const sec = el('div', 'gr-sec'), passage = area(4), word = el('input', 'gr-input'), note = el('div', 'gr-sm'), line = el('div', 'gr-row'), out = el('div', 'gr-versus');
  const wordRow = field(tr`查哪個字`, word, 'q-word'), sayRow = field('', passage, 'q-passage'), go = btn(tr`試改`, attempt);
  word.autocomplete = 'off';
  out.hidden = true;
  line.append(note, go);
  sec.append(el('h3', 'gr-t-sec', tr`拿一段試試`), sayRow, wordRow, line, out);
  passage.value = got.sample.text;
  word.value = got.sample.word;
  let sentence = got.sample.sentence, para = got.sample.text;

  const told = el('div', 'gr-sm m-told'), acts = el('div', 'gr-acts'), save = btn(tr`儲存`, () => save1());
  told.setAttribute('role', 'status');
  told.hidden = true;
  const back = btn(tr`還原`, () => { text.value = got.prompts[kind].default; typed(); tell(told, got.owner && !got.prompts[kind].mine ? tr`已經填回原本的，按〔儲存〕才會用。` : tr`已經填回大家用的那一份，按〔儲存〕才會用。`); text.focus(); });
  acts.append(save, back, btn(tr`取消`, () => { delete drafts[draft(kind)]; d.close(); }));
  box.append(sec, told, acts);

  const isWord = () => kind === 'SENSE' || kind === 'SENTENCE';
  const changed = () => text.value.trim() !== got.prompts[kind].text;
  const names = () => {
    pick.replaceChildren(...Object.keys(got.prompts).map((k) => Object.assign(el('option', '', nameOf(k) + (draft(k) in drafts ? tr`（還沒存）` : got.owner && got.prompts[k].mine ? tr`（只有你用）` : got.prompts[k].text !== got.prompts[k].default ? tr`（改過）` : '')), { value: k })));
    pick.value = kind;
  };
  /** 內容變了：記住草稿、按鈕能不能按、會用多少。 */
  function typed() {
    const had = draft(kind) in drafts;
    if (changed()) drafts[draft(kind)] = text.value; else delete drafts[draft(kind)];
    if (had !== draft(kind) in drafts) names();
    setOff(save, busy || !changed(), busy ? tr`正在做` : tr`還沒改`);
    setOff(back, text.value.trim() === got.prompts[kind].default, tr`已經是原本的`);
    past.hidden = busy || changed() || !got.prompts[kind].old;
    pastSays.textContent = tr`有 ${(got.prompts[kind].old ?? 0).toLocaleString()} 段是用以前的提示詞做的。`;
    price();
  }
  function price() {
    const n = (passage.value.match(/\p{L}+/gu) ?? []).length, times = changed() ? 2 : 1, how = changed() ? tr`現在的和改過的各做一次` : tr`還沒改，只試現在的`;
    const about2 = source ? tryCost(source, text.value + got.prompts[kind].locked + passage.value, isWord() ? 15 : n, times) : '';
    note.textContent = source ? tr`${how}，會送到「${source.name}」，${about2}。` : tr`${how}。最多 ${got.words} 個字。`;
  }
  function show(k) {
    if (isWord()) sentence = passage.value; else para = passage.value;
    kind = k;
    const p = got.prompts[k];
    text.value = drafts[draft(k)] ?? p.text;
    locked.textContent = p.locked;
    whose.hidden = !got.many;
    whose.textContent = !got.owner ? tr`你改的只有你自己用，用它做出來的也只有你看得到。別人照樣用大家的。` : p.mine ? tr`這一種你現在用的是只有你自己用的，別人用大家的。` : tr`現在用的是大家的。存的時候可以選只有你自己用。`;
    about.textContent = ABOUT[k] ?? (k === pack.tag ? tr`對照、單頁看中文時用的。` : tr`這一級的改寫要多簡單、保留什麼。每個難度各有一份，改一份不影響別的。`);
    // 短文是拿要複習的字寫的，沒有一段原文可以試
    sec.hidden = k === 'STORY' || k === 'WHY';
    how.textContent = sec.hidden ? tr`中文、英文都可以寫。` : tr`中文、英文都可以寫。改完先試一段，看起來對了再存。`;
    why.textContent = k === 'WHY' ? tr`後面固定接這一段，不能改：程式靠它分成一點一點。` : sec.hidden ? tr`後面固定接這一段，不能改：程式靠它找出標題和要複習的字。` : tr`後面固定接這一段，不能改：程式靠它把每一句對回原文。`;
    passage.value = isWord() ? sentence : para;
    sayRow.firstChild.textContent = isWord() ? tr`句子` : tr`原文（先放你最近讀的一段，可以換成別的）`;
    wordRow.hidden = k !== 'SENSE';
    out.hidden = true;
    tell(told, '');
    typed();
  }

  // ---- 試改：先做現在的，再做改過的 ----
  async function attempt() {
    const k = kind, p = got.prompts[k], both = changed(), ask = (t) => api('POST', '/api/prompts/try', { lang, kind: k, text: t, passage: passage.value, word: word.value });
    const same = JSON.stringify([k, p.text, passage.value, word.value]), next = text.value;
    busy = true;
    setOff(go, true, tr`正在做`);
    pick.disabled = true;
    tell(told, both ? tr`正在用現在的做，等一下換改過的` : tr`正在做`);
    typed();
    try {
      const old = made.get(same) ?? await ask(p.text);
      made.set(same, old);
      draw(old, null, both);
      if (both) { tell(told, tr`正在用改過的做`); draw(old, await ask(next), true); }
      tell(told, '');
    } catch (e) { tell(told, e.message, true); }
    busy = pick.disabled = false;
    setOff(go, false);
    typed();
  }
  function draw(old, fresh, both) {
    const cell = (r, i, side) => {
      const c = el('div', '', !r ? '…' : r.out[i] ?? (r.raw ? tr`沒有照格式回答：${r.raw}` : tr`漏了這一句，書上會顯示原文`));
      if (r && !r.out[i]) c.classList.add('gr-is-warn');
      c.dataset.side = side;
      if (!both) c.style.gridColumn = '1/-1';
      return c;
    };
    const head = (name, r) => el('div', 'gr-sm gr-versus-head', r ? tr`${name}（${r.seconds} 秒）` : name);
    out.replaceChildren(...(both ? [head(tr`現在的`, old), head(tr`改過的`, fresh)] : []),
      ...old.source.flatMap((s, i) => [el('div', 'gr-sm gr-all', s), cell(old, i, tr`現在的`), ...(both ? [cell(fresh, i, tr`改過的`)] : [])]));
    out.hidden = false;
  }

  // ---- 存 ----
  let who = {}; // 給誰用：{} 只有一個人，或只能改自己的
  /** 主人存的時候先問給誰用；其他人只能改自己的，不用問。 */
  function save1() {
    if (!got.owner || !got.many) return keep();
    const q = dialog(tr`給誰用？`, () => {}), row = el('div', 'gr-acts'), go = (v) => { q.close(); who = { for: v }; keep(); };
    q.node.append(el('p', '', tr`大家：家裡每個人都用這一份，自己改過的人除外。`), el('p', '', tr`只有我：別人照舊，用它做出來的也只有你看得到。`), row);
    row.append(btn(tr`大家`, () => go('all')), btn(tr`只有我`, () => go('me')), btn(tr`取消`, () => q.close()));
    q.open();
    return null;
  }
  async function keep(redo) {
    try {
      const r = await api('POST', '/api/prompts', { lang, kind, text: text.value, ...who, ...(redo === undefined ? {} : { redo }) });
      if (r.ask) return ask(r.ask);
      got = { ...got, prompts: r.prompts };
      text.value = got.prompts[kind].text;
      show(kind);
      names();
      tell(told, redo ? tr`存好了，以前做的會重做。` : tr`存好了，之後新做的都用這一份。`);
    } catch (e) { tell(told, e.message, true); }
    return null;
  }
  /** 以前用別的提示詞做好的，要不要重做。舊的一定留著，重做好以前照樣看得到。 */
  function ask({ old, words, seconds }) {
    const q = dialog(tr`以前做好的要重做嗎？`, () => {}), row = el('div', 'gr-acts'), n = old.toLocaleString();
    const lines = kind in ABOUT
      ? [tr`用以前的提示詞查過 ${n} 個。`, tr`重做：下次再查到同一個時重新問模型。`, tr`留著：查過的照舊，只有新查的用新的。`]
      : [tr`「${nameOf(kind)}」已經用以前的提示詞做好 ${n} 段。`, tr`重做：從正在讀的地方開始，背景處理也會跟著做。新的做好以前先看舊的。${much(words, seconds)}`, tr`留著：做好的照舊，只有還沒做的用新的。單獨想換的，在閱讀頁按〔重新改寫〕。`];
    q.node.append(...lines.map((t) => el('p', '', t)), row);
    row.append(btn(tr`留著`, () => { q.close(); keep(false); }), btn(tr`重做`, () => { q.close(); keep(true); }), btn(tr`取消`, () => q.close()));
    q.open();
  }
  const much = (words, seconds) => {
    if (!words) return '';
    if (!source) return tr`書架上的全部重做約 ${span(seconds)}。`;
    const c = cost(source, kind, words);
    return tr`書架上的全部重做約 ${tokens(Math.round(c.tokens))} token${c.cost === null ? '' : tr`，${money(c.cost, source.currency)}`}；用外部 API 時只做正在讀的幾頁，和你按過〔開始處理〕的書。`;
  };

  pick.addEventListener('change', () => show(pick.value));
  text.addEventListener('input', typed);
  passage.addEventListener('input', price);
  names();
  show(kind);
  if (Object.keys(drafts).some((k) => k.startsWith(`${lang}/`))) tell(told, tr`上次改到一半的還在。`);
  d.open();
}
