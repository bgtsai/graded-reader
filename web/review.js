// 複習：一次一張。〔認字〕看書裡那一句想意思，〔拼字〕看中文把字打出來；答完自己評忘了、有點難、記得。〔短文〕在 story.js，〔句子〕在 read-sentences.js。
import { places } from './places.js';
import { btn, el, ipa, seg, setOff, stepper, toaster } from '/ui/gr-ui.js';
import { locale, tr } from '/ui/text.js';
import { api } from './reader/store.js';
import { live } from './live.js';
import { langName } from './ready.js';
import { dictText, homeText, useScript } from './hanzi.js';
import { dressed, speaker, voice } from './say.js';
import { followScheme } from './theme.js';
import { openStorySettings, StoryPage } from './story.js';
import { Letters, worded } from './letters.js';
import { openLists } from './lists.js';
import { SentenceReader } from './read-sentences.js';

const MORE = 10; // 〔今天多學〕一次加幾個
const GRADES = [tr`忘了`, tr`有點難`, tr`記得`];
const app = document.getElementById('app'), toast = toaster();
let daily = null; // 〔每天總共〕那一格：{ spec, step, now 幾個, row 畫面上的那幾樣 }，讀到設定才有
let way = 'read', queue = [], later = [], now = null, open = false, busy = false, answered = 0, last = null, typed = '', hinted = false, rest = {}, chosen = false, aside = false; // rest：今天排不下的有幾個。aside：短文讀完了，正在用單字卡考剩下的。 chosen：設定還沒讀到就先按了一種

const flat = (s) => s.toLowerCase().replace(/[’‘]/g, "'").replace(/\s+/g, ' ').trim();
const gap = (days) => (days ? tr`${days} 天` : tr`10 分鐘`);
const sorry = (e) => toast.say(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`);

followScheme(document.body);
voice();

// ---- 上方 ----
const head = el('header'), top = el('div', 'v-line v-top'), tools = el('div', 'v-line'), left = el('span', 'gr-sm'), there = el('div', 'v-places'), body = el('div');
left.setAttribute('role', 'status');
const back = btn(tr`上一題`, () => (way === 'sentences' ? reading.undo() : undo()));
left.classList.add('v-count');
const plan = btn(tr`短文設定`, () => openStorySettings({ sorry, onClose: (changed) => { if (changed && way === 'story' && !aside) story.look(true); } })); // 只有短文才有，放在最裡面
const listed = btn(tr`單字表`, () => lists());
// 單字表、每天總共幾個字：跟句子無關
const suit = () => { plan.hidden = way !== 'story'; listed.hidden = way === 'sentences'; for (const n of daily?.row ?? []) n.hidden = listed.hidden; back.textContent = listed.hidden ? tr`上一句` : tr`上一題`; };
back.classList.add('v-undo');
plan.classList.add('v-plan');
listed.classList.add('v-listed');
top.append(el('h1', 'gr-t-page', tr`複習`), left, back, plan, listed, there); // 〔上一題〕〔短文設定〕會藏起來，放在最裡面，右邊幾顆不會動
there.append(...places('review', { words: () => (way === 'sentences' ? '/words#sentences' : '/words') }).all);
const ways = seg([['read', tr`認字`], ['type', tr`拼字`], ['story', tr`短文`], ['sentences', tr`句子`]], way, (v) => {
  const other = ['story', 'sentences'].some((x) => (way === x) !== (v === x));
  way = v;
  chosen = true;
  suit();
  history.replaceState(null, '', location.pathname);
  api('PUT', '/api/settings', { review_way: v }).catch(sorry);
  aside = false;
  if (other) { now = last = null; answered = 0; begin(); } else if (now) { open = false; draw(); }
});
ways.node.setAttribute('aria-label', tr`練習方式`);
const how = el('div', 'v-way'); // 手機上自成一列，跟上下兩列的按鈕同一套格子，左邊寫是什麼
how.append(el('span', '', tr`練習方式`), ways.node);
const phone = matchMedia('(max-width:480px)'), widen = () => { const full = phone.matches && 'wide' in document.documentElement.dataset; ways.node.classList.toggle('gr-full', full); ways.node.classList.toggle('gr-slim', !full); }; // 字長的母語放不下，拉到滿寬
phone.addEventListener('change', widen);
widen();
const fresh = el('div', 'v-new');
const tongue = el('select', 'gr-input'); // 單詞本裡有兩種以上的語言才需要
tongue.setAttribute('aria-label', tr`依語言篩選`);
const spoken = el('div', 'v-tongue'); // 外面包一層：靠左、手機上滿寬是這一格的事，選單的樣子不動
spoken.append(tongue);
spoken.hidden = true;
tongue.addEventListener('change', () => { now = null; begin(); });
fresh.append(spoken); // 跟〔每天總共〕同一列、靠左；放在練習方式旁邊會把它往左擠，跟上下都對不齊
tools.append(how, fresh);
head.append(top, tools);
const letters = new Letters(document.body, (own) => api('PUT', '/api/settings', { review_type: own }).catch(sorry));
fresh.append(letters.button); // 跟〔每天總共〕同一組，放不下時一起換到下一列；跟上面的〔單詞本〕同一格，〔每天總共〕的右緣就跟〔書架〕切齊
head.append(letters.node);
app.append(head, body);
document.body.append(toast.node);

suit();
function count(n = queue.length + later.length + (now ? 1 : 0)) {
  left.textContent = n ? tr`還有 ${n} 個` : '';
  back.hidden = !last;
}

/** 單詞本裡有哪幾種語言。 */
function speaks(langs) {
  if (langs.join() !== [...tongue.options].slice(1).map((o) => o.value).join()) {
    const was = tongue.value;
    tongue.replaceChildren(new Option(tr`全部語言`, ''), ...langs.map((c) => new Option(langName(c), c)));
    tongue.value = langs.includes(was) ? was : '';
  }
  spoken.hidden = langs.length < 2;
}
const story = new StoryPage({ body, toast, sorry, say, finish, speaks, lang: () => tongue.value, count: (n) => { queue = []; later = []; count(n); }, cards: () => { aside = true; answered = 0; load(); } });
const reading = new SentenceReader({ body, toast, sorry, say, speaks, lang: () => tongue.value, count: (n, can) => { left.textContent = n ? tr`還有 ${n} 句` : ''; back.hidden = !can; } });
const begin = () => {
  aside = false;
  if (way !== 'story') story.leave();
  reading.leave();
  if (way === 'story') story.look(); else if (way === 'sentences') reading.load(); else load();
};

/** 單字表的對話框。改過東西，今天要考的就可能不一樣：還沒看答案的才換，看到一半的先答完。 */
const lists = (start = '') => daily && openLists({ day: daily.now, spec: daily.spec, lang: tongue.value, start, onDay: (v) => { daily.now = v; daily.step.set(v); }, onClose: (changed) => { if (!changed || (now && open)) return; if (way === 'story' && !aside) story.look(true); else load(); } });

// ---- 排隊 ----
async function load() {
  let got;
  try { got = await api('GET', `/api/review?lang=${encodeURIComponent(tongue.value)}`); } catch (e) {
    now = null;
    say(tr`讀不到單字`, e.code ? e.message : tr`小程式沒有在執行，開啟後重新整理。`);
    return;
  }
  if ((way === 'story' && !aside) || way === 'sentences') return; // 等回應時換成短文、句子了
  speaks(got.langs);
  queue = got.cards.map((c) => ({ ...c, zh: c.from_model ? homeText(c.zh) : dictText(c.zh), seen: c.seen && { ...c.seen, zh: homeText(c.seen.zh), sense: homeText(c.seen.sense) } }));
  later = [];
  if (queue.length) next(); else finish(got);
}
/** 剛剛忘了的，10 分鐘到了就插隊；前面都考完就不等了（重新問一次，小程式會把它們給回來）。 */
function next() {
  const ripe = later[0]?.due <= Date.now() / 1000;
  now = ripe ? later.shift() : queue.shift() ?? null;
  if (!now) { load(); return; }
  open = hinted = false;
  typed = '';
  draw();
}

async function grade(g) {
  if (busy || !now) return;
  busy = true;
  try {
    const got = await api('POST', '/api/review', { id: now.id, grade: g, way: way === 'story' ? 'read' : way });
    last = got.log;
    answered += 1;
    if (g === 0 && got.card) later.push(got.card);
    next();
  } catch (e) { if (e.code === 'not_found') next(); else sorry(e); } finally { busy = false; }
}
async function undo() {
  if (busy || !last) return;
  busy = true;
  try {
    const { card } = await api('POST', '/api/review/undo', { log: last });
    last = null;
    if (!card) { count(); toast.say(tr`這一題收不回來了`); return; }
    answered -= 1;
    later = later.filter((c) => c.id !== card.id);
    queue = queue.filter((c) => c.id !== card.id);
    if (now) queue.unshift(now);
    now = card;
    open = hinted = false;
    typed = '';
    draw();
  } catch (e) { sorry(e); } finally { busy = false; }
}
/** 移除、已經會了：不算作答，直接換下一張，可以復原。 */
async function drop(card, how, text, undoing) {
  if (busy) return;
  busy = true;
  try {
    await api('POST', '/api/words/state', { ids: [card.id], do: how });
    next();
    toast.say(text, { button: btn(tr`復原`, async () => {
      try {
        await api('POST', '/api/words/state', { ids: [card.id], do: undoing });
        toast.hide();
        if (now) queue.unshift(now);
        now = card;
        open = false;
        draw();
      } catch (e) { sorry(e); }
    }) });
  } catch (e) { sorry(e); } finally { busy = false; }
}

// ---- 一張卡片 ----
const answers = (c) => [c.word, c.seen?.surface].filter(Boolean).map(flat);
const right = () => answers(now).includes(flat(typed));

function draw() {
  count();
  const c = now, s = c.seen, box = el('section', 'gr-box v-card'), acts = el('div', 'v-acts'), type = way === 'type';
  const zh = c.zh || tr`中文等模型有空時補上`;
  const name = () => {
    const line = el('div', 'v-word'), sound = speaker(c.word, c.say);
    line.append(worded(el('span', '', c.word), c.lang, true), ...(c.ipa ? [ipa(c.ipa)] : []), ...(sound ? [sound] : []));
    return line;
  };
  const sentence = (hide) => {
    const en = worded(el('div', 'v-en'), c.lang);
    // 挖空時同一個字每一處都要挖，不然答案就在旁邊
    dressed(en, s.shown, s.surface, (w) => { if (!hide) return el('mark', '', w); const h = el('span', 'v-hole'); h.setAttribute('aria-label', tr`空格`); return h; }, hide);
    return en;
  };
  let field = null, main;
  if (type && !open) {
    box.append(worded(el('div', '', zh), locale, true));
    if (s) box.append(sentence(true), ...(s.zh ? [worded(el('div', 'v-zh', s.zh))] : []));
    const form = el('form', 'v-type');
    field = el('input', 'gr-input');
    field.type = 'text';
    field.autocomplete = field.autocapitalize = 'off';
    field.spellcheck = false;
    field.setAttribute('autocorrect', 'off');
    field.setAttribute('aria-label', tr`把這個字打出來`);
    field.placeholder = tr`把這個字打出來`;
    field.value = typed;
    field.addEventListener('input', () => { typed = field.value; });
    form.addEventListener('submit', (e) => { e.preventDefault(); show(); });
    const hint = btn(tr`提示`, () => { hinted = true; toast.say(tr`${c.word[0]} 開頭，${c.word.length} 個字母`); field.focus(); });
    form.append(field, hint);
    box.append(form);
  } else {
    if (type) box.append(el('div', right() ? 'v-ok' : 'gr-is-bad', right() ? tr`對了` : typed.trim() ? tr`你寫的是 ${typed.trim()}` : tr`沒有寫`));
    box.append(name());
    if (s) box.append(sentence(false));
  }
  if (!open) {
    main = btn(type ? tr`檢查` : tr`看答案`, show, { wide: true });
    acts.append(main);
  } else {
    const more = el('div', 'v-back');
    more.append(worded(el('div', '', zh)));
    if (s?.sense && s.sense !== c.zh) more.append(worded(el('div', 'v-zh', tr`這裡的意思：${s.sense}`)));
    if (s?.zh) more.append(worded(el('div', 'v-zh', s.zh)));
    if (s) more.append(el('div', 'gr-sm v-from', [s.title, s.chapter, c.clicks ? tr`點過 ${c.clicks} 次` : ''].filter(Boolean).join('　')));
    box.append(more);
    const best = type ? (!right() ? 0 : hinted ? 1 : 2) : 2;
    GRADES.forEach((text, g) => {
      const one = el('div', 'v-grade'), b = btn(text, () => grade(g));
      if (g === best) { b.dataset.main = ''; main = b; }
      one.append(b, el('span', 'gr-sm', gap(c.next[g])));
      acts.append(one);
    });
  }
  const other = el('div', 'v-more');
  if (open) {
    if (!c.zh) other.append(ask(c));
    if (s?.on_shelf && s.cfi) other.append(btn(tr`到書裡看`, () => { location.href = `/read/${s.book_id}#cfi=${encodeURIComponent(s.cfi)}`; }));
    other.append(btn(tr`已經會了`, () => drop(c, 'known', tr`不再考 ${c.word}`, 'learn')), btn(tr`移除`, () => drop(c, 'remove', tr`已移除 ${c.word}`, 'restore')));
  }
  const keys = el('div', 'gr-sm v-keys', open ? tr`1 忘了　2 有點難　3 記得　空白鍵＝藍框那一個` : type ? tr`Enter 檢查` : tr`空白鍵 看答案`);
  body.replaceChildren(box, acts, other, keys);
  (field ?? main).focus({ preventScroll: true });
}
function show() { open = true; draw(); }
/** 單字表的字，詞典沒有、模型也還沒補：想馬上知道就按了問。 */
function ask(c) {
  const b = btn(tr`問模型`, async () => {
    setOff(b, true, tr`正在問`);
    try { c.zh = homeText((await api('POST', `/api/words/${c.id}/explain`, {})).zh); if (now === c && open) draw(); } catch (e) { sorry(e); setOff(b, false); }
  });
  return b;
}

function say(title, ...lines) {
  if (way !== 'sentences' && (way !== 'story' || aside)) count();
  const box = el('section', 'gr-box v-card v-done');
  box.append(el('p', 'gr-t-sec', title), ...lines.map((x) => (typeof x === 'string' ? el('p', 'gr-sm', x) : x)));
  body.replaceChildren(box);
}
/** 今天的份做完了還想學。 */
async function more() {
  try { await api('POST', '/api/review/more', { count: Math.min(MORE, rest.over + rest.waiting) }); begin(); } catch (e) { sorry(e); }
}
/** 沒有要考的了。did＝短文剛讀完：{title, lines, acts}。 */
function finish(got, did = null) {
  const { words, next: soon, waiting, over } = got;
  now = null;
  rest = got;
  if (!words) { say(tr`還沒有單字`, tr`讀書時點一下不懂的字，就會加進單詞本，也就能在這裡複習。`, tr`想背一份現成的單字，可以匯入單字表。`); return; }
  const lines = did?.lines ?? [answered ? tr`這次答了 ${answered} 題。` : tr`現在沒有要複習的字。`];
  if (soon.at) lines.push(tr`下次：${new Date(soon.at * 1000).toLocaleDateString(locale, { month: 'numeric', day: 'numeric', weekday: 'short' })}，${soon.count} 個。`);
  if (over) lines.push(tr`今天的份做完了，還有 ${over} 個到期的排到明天。`);
  if (waiting) lines.push(tr`還有 ${waiting} 個字沒開始學，每天會排一些進來。`);
  const acts = did?.acts ?? el('div', 'v-acts');
  if (over || waiting) acts.append(btn(tr`今天多學`, more));
  if (acts.childNodes.length) lines.push(acts);
  say(did?.title ?? (answered ? tr`複習完了` : tr`都複習過了`), ...lines);
}

// 數字鍵在哪裡都能按；空白鍵與 Enter 交給有焦點的按鈕，焦點不在按鈕上時才自己處理
addEventListener('keydown', (e) => {
  if (e.ctrlKey || e.altKey || e.metaKey || e.repeat || e.target.closest('input,select')) return;
  if (way === 'sentences') {
    if (reading.key(e.key)) e.preventDefault();
    else if (reading.now && (e.key === ' ' || e.key === 'Enter') && !e.target.closest('button')) { e.preventDefault(); if (reading.open) app.querySelector('[data-main]').click(); else reading.show(); }
    return;
  }
  if (!now) return;
  if (open && '123'.includes(e.key)) { e.preventDefault(); grade(Number(e.key) - 1); return; }
  if ((e.key === ' ' || e.key === 'Enter') && !e.target.closest('button')) { e.preventDefault(); if (open) app.querySelector('[data-main]').click(); else show(); }
});

live((e) => story.heard(e), (text) => toast.say(text));
// 在別的分頁改了閱讀的文字，切回來就跟著
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && letters.reading) api('GET', '/api/settings').then((got) => got && letters.use(got.values, got.last)).catch((e) => console.error('[gr]', e));
});
addEventListener('pageshow', (e) => { if (e.persisted && !now && !reading.now) begin(); });

async function start() {
  try {
    const { values, spec, last } = await api('GET', '/api/settings');
    if (!chosen) way = location.hash === '#sentences' ? 'sentences' : values.review_way; // 從單詞本的〔句子〕過來：這次就讀句子，不改平常的練習方式
    await useScript(values.script);
    story.settings = values;
    await letters.use(values, last);
    ways.set(way);
    const step = stepper({ ...spec.review_day, step: 5 }, values.review_day, async (v) => {
      try { await api('PUT', '/api/settings', { review_day: v }); daily.now = v; if (way === 'story' && !aside) story.look(true); else if (way !== 'sentences' && !open) load(); } catch (e) { sorry(e); }
    }, tr`每天總共幾個字`);
    step.node.classList.add('gr-slim');
    const row = [el('span', '', tr`每天總共`), step.node];
    daily = { spec: spec.review_day, step, now: values.review_day, row };
    spoken.after(...row);
    suit();
  } catch (e) { console.error('[gr]', e); }
  await begin();
}
start();
