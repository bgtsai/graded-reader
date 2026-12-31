// 複習短文：要複習的字畫底線，點了看解釋、選記不記得；其他的字照書裡一樣查。按〔完成〕才算作答。
import { btn, dialog, el, ipa, seg, setOff, several, toggle } from '/ui/gr-ui.js';
import { locale, tr } from '/ui/text.js';
import { money, tokens } from './cost.js';
import { dictText, homeText } from './hanzi.js';
import { api, saver } from './reader/store.js';
import { Card, DOUBLE_MS } from './reader/card.js';
import { gapOf, use as speak } from './reader/tongue.js';
import { worded } from './letters.js';
import { dressed, speaker } from './say.js';

const DOUBLE_PX = 10, DRAG_PX = 5;
const homeGap = gapOf(locale); // 翻譯的句子之間要不要空格
const HARD = 1, GOOD = 2;
const PICKS = [[0, tr`忘了`], [HARD, tr`有點難`], [GOOD, tr`記得`], ['known', tr`已經會了`], ['remove', tr`移除`]];
const wait = (days) => (days ? tr`${days} 天後再考` : tr`10 分鐘後再考`);

const costText = ({ tokens: n, cost, currency }) => tr`約 ${tokens(n)} token${cost === null ? '' : tr`，${money(cost, currency)}`}`;
const howKnown = ({ known }) => (known ? tr`照你實際用過的算。` : tr`這是粗估，用過之後會照實際的算。`);

/** 〔短文設定〕：長度、類型、要不要先寫好。改了就生效，從下一篇開始。onClose(有沒有改過)。 */
export async function openStorySettings({ sorry, onClose }) {
  let got, changed = false;
  try { got = await api('GET', '/api/story/options'); } catch (e) { sorry(e); return; }
  const box = dialog(tr`短文設定`, () => onClose(changed)), wrong = el('div', 'gr-sm gr-is-bad');
  wrong.setAttribute('role', 'status');
  const put = async (url, body) => {
    wrong.textContent = '';
    try { const out = await api('PUT', url, body); changed = true; return out; } catch (e) { wrong.textContent = e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`; return null; }
  };
  const field = (name, ...parts) => { const f = el('div', 'gr-field'); f.append(el('label', '', name), ...parts); return f; };

  const long = el('div', 'gr-sm'), kinds = el('div', 'gr-sm'), early = el('div', 'gr-sm');
  let on = got.genres.filter((g) => g.on).map((g) => g.id);
  const tell = () => {
    const s = got.sizes.find((x) => x.id === got.size);
    long.textContent = tr`大約 ${s.words} 字，最多放 ${s.put} 個要複習的字。只剩 ${got.few} 個字以下時，自動寫短的。`;
    kinds.textContent = !on.length ? tr`沒有選：每次拿最久沒寫的三種，讓模型照那幾個字挑最適合的。` : on.length === 1 ? tr`每一篇都寫這一種。` : tr`從選的裡面，讓模型照那幾個字挑最適合的。`;
    const lines = [got.outside ? tr`打開之後自動用「${s.price.name}」寫今天的短文，不再問；沒打開就按了才寫。` : tr`模型閒著時先把今天的短文寫好，讀完一篇不用等下一篇。`];
    if (got.outside) {
      const all = { ...s.price, tokens: s.price.tokens * s.a_day, cost: s.price.cost === null ? null : s.price.cost * s.a_day };
      lines.push(tr`一篇${costText(s.price)}；一天最多 ${s.a_day} 篇，${costText(all)}。${howKnown(s.price)}`);
      if (s.price.cost === null) lines.push(tr`這一組沒有填價格，算不出多少錢。`);
      lines.push(tr`到了這一組的每月上限，或連續 ${got.quiet} 天沒讀短文，就會停。`);
    } else lines.push(tr`連續 ${got.quiet} 天沒讀短文就會停。`);
    early.replaceChildren(...lines.map((x) => el('div', '', x)));
  };
  const size = seg([['short', tr`短`], ['medium', tr`中`], ['long', tr`長`]], got.size, async (v) => { if (await put('/api/settings', { story_size: v })) got.size = v; else size.set(got.size); tell(); });
  size.node.classList.add('gr-full'); // 左右跟下面的類型切齊
  size.node.setAttribute('aria-label', tr`短文的長度`);
  const chosen = several(got.genres.map((g) => [g.id, g.name]), on, (ids) => { on = ids; tell(); put('/api/settings', { story_genres: ids }); }, tr`短文的類型`);
  const ahead = toggle(got.ahead, async (v) => { const out = await put('/api/story/ahead', { on: v }); if (out) got = out; ahead.set(got.ahead); tell(); }, tr`先寫好`);
  const row = el('div', 'gr-row'), sec = el('div', 'gr-sec');
  row.append(el('span', '', tr`先寫好`), ahead.node);
  sec.append(row, early);
  tell();
  box.node.append(el('div', 'gr-sm', tr`改了從下一篇開始，已經寫好的不會重寫。`), field(tr`長度`, size.node, long), field(tr`類型`, chosen.node, kinds), sec, wrong);
  box.open();
}

/** 查字卡片，不過字在這一頁上、不在書裡。 */
class StoryCard extends Card {
  constructor(flow) {
    super(flow, null);
    for (const n of [this.node, this.peek]) n.classList.remove('gr'); // 這一頁整頁都是 .gr：再套一次會變回淺色
  }
  get chapter() { return tr`複習短文`; }
  where(node) {
    const s = node.parentElement.closest('gr-s'), range = document.createRange();
    if (!s) return null;
    range.selectNodeContents(s);
    return { text: s.textContent, shown: s.textContent, before: '', level: '', cfi: '', range };
  }
  /** 標出查的字、整句。包一層再拿掉，字的位置不會動。 */
  both(where, range, word) {
    if (!word) {
      const s = range.startContainer;
      s.classList.add('gr-mark');
      this.lit = { clear: () => { s.classList.remove('gr-mark'); this.lit = null; } };
      return;
    }
    const m = el('mark');
    try { range.surroundContents(m); } catch { return; } // 那個字有一半在底線的字裡面：不標
    this.lit = { clear: () => { const up = m.parentNode; m.replaceWith(...m.childNodes); up?.normalize(); this.lit = null; } };
  }
  close() {
    const back = this.back;
    this.back = null;
    super.close();
    if (back?.isConnected) back.focus({ preventScroll: true });
  }
  /** 頁面捲動：卡片跟著那個字走，不換邊；字捲出畫面就關掉。 */
  follow(dy) {
    if (!this.open) return;
    const r = this.rects(this.spot.anchor)[0];
    if (!r || r.bottom < 0 || r.top > innerHeight) { this.close(); return; }
    if (this.spot.side) this.spot.side.y -= dy;
    this.place();
  }
}

export class StoryPage {
  /** host：複習頁給的 body、toast、sorry、say、finish、speaks、lang()、count()、cards()（換成單字卡，考完再回來）。 */
  constructor(host) {
    Object.assign(this, { host, stage: '', turn: 0, settings: {} });
    this.flow = { mode: 'story', cmp: { on: false }, bookId: null, inCompare: () => false, simpler: () => '', get level() { return this.story.level; }, get title() { return this.story.title; }, get lang() { return this.story.lang; }, get pack() { return this.story.pack; } };
    let y = scrollY, down = null;
    addEventListener('scroll', () => { this.card?.follow(scrollY - y); y = scrollY; }, { passive: true });
    addEventListener('resize', () => this.card?.close());
    addEventListener('pointerdown', (e) => {
      down = { x: e.clientX, y: e.clientY };
      if (this.card?.open && !e.target.closest?.('.read-card,.v-text')) this.card.close();
    }, true);
    addEventListener('keydown', (e) => { if (e.key === 'Escape' && this.card?.open) { e.preventDefault(); this.card.close(); } });
    // 拖曳選了一段。放開之後選取才算定下來
    addEventListener('pointerup', (e) => {
      const from = down;
      if (this.stage !== 'read' || !from || (e.pointerType === 'mouse' && Math.hypot(e.clientX - from.x, e.clientY - from.y) < DRAG_PX)) return;
      setTimeout(() => {
        const sel = getSelection();
        if (sel.rangeCount && !sel.isCollapsed && this.text?.contains(sel.anchorNode) && this.text.contains(sel.focusNode)) this.card.selection(sel);
      });
    });
  }

  leave() { this.turn += 1; this.stage = ''; this.card?.close(); }

  /** 現在該看到什麼：寫好的那一篇、正在寫、還沒寫。quiet＝正在讀的不重畫。 */
  async look(quiet = false) {
    if (quiet && this.stage === 'read') return null;
    const mine = ++this.turn;
    let got;
    try { got = await api('GET', `/api/story?lang=${encodeURIComponent(this.host.lang())}`); } catch (e) {
      if (mine === this.turn) { this.stage = 'lost'; this.host.count(0); this.host.say(tr`讀不到短文`, e.code ? e.message : tr`小程式沒有在執行，開啟後重新整理。`); }
      return null;
    }
    if (mine !== this.turn || !got) return null; // 沒有內容＝正要離開這一頁
    this.show(got);
    return got;
  }
  show(got) {
    this.card?.close();
    this.host.speaks(got.langs);
    this.host.count(got.words);
    if (got.story) this.read(got.story, got.genres);
    else if (got.writing) { this.stage = 'wait'; this.host.say(tr`正在寫短文`, tr`寫好會自己出現，這段時間可以先做別的。`); }
    else if (got.next.length) this.offer(got);
    else if (got.words) this.cards(got);
    else this.rest();
  }
  /** 短文寫完了，今天還有字：很熟的、剛才忘了的，或模型一直沒寫進去的。 */
  cards({ words, quick }) {
    this.stage = 'none';
    const go = btn(tr`看單字卡`, () => this.host.cards(), { wide: true }), acts = el('div', 'v-acts');
    acts.append(go);
    this.host.say(tr`剩下的用單字卡`, ...[quick && tr`${quick} 個很熟的、或剛才忘了的字，看一眼就好。`, words > quick && tr`${words - quick} 個字這次沒有寫進短文。`].filter(Boolean), acts);
    if (document.activeElement === document.body) go.focus({ preventScroll: true });
  }
  async rest(did) {
    this.stage = 'none';
    const mine = ++this.turn;
    try {
      const got = await api('GET', `/api/review?lang=${encodeURIComponent(this.host.lang())}`);
      if (mine !== this.turn || !got) return;
      this.host.count(got.cards.length);
      if (did) {
        const left = got.cards.length;
        if (left) did.lines.push(tr`還有 ${left} 個字要複習。`);
        did.acts = el('div', 'v-acts');
        did.acts.append(...(left ? [got.cards.every((c) => c.quick) ? btn(tr`看單字卡`, () => this.host.cards()) : btn(tr`下一篇`, () => this.another())] : []), btn(tr`復原`, () => this.undo(did)));
        if (left) { this.host.say(did.title, ...did.lines, did.acts); return; }
      }
      this.host.finish(got, did);
    } catch (e) { this.host.sorry(e); }
  }

  // ---- 還沒寫 ----
  offer({ next, quick, error, ready, outside, price }) {
    this.stage = 'offer';
    const go = btn(tr`寫短文`, () => this.write(), { wide: true }), acts = el('div', 'v-acts'), words = el('p', 'v-next', next.join(tr`、`));
    setOff(go, !ready, tr`模型還沒好`);
    acts.append(go);
    const lines = [tr`把這 ${next.length} 個字寫成一篇短文，讀的時候順便複習：`, words];
    if (quick) lines.push(tr`另外 ${quick} 個很熟的、或剛才忘了的字，讀完再用單字卡看一眼。`);
    if (error) lines.push(el('p', 'gr-is-bad', error));
    if (outside) {
      lines.push(tr`一篇${costText(price)}，會送到「${price.name}」。${howKnown(price)}`);
    }
    if (!ready) lines.push(tr`模型還沒好，好了才能寫。`);
    this.host.say(tr`寫一篇短文`, ...lines, acts);
    if (document.activeElement === document.body) go.focus({ preventScroll: true });
  }
  async write() {
    const mine = ++this.turn;
    try {
      const got = await api('POST', '/api/story', { lang: this.host.lang() });
      if (mine === this.turn) this.show(got);
    } catch (e) { this.host.sorry(e); this.look(); }
  }
  /** 換一篇、下一篇：先寫好的直接給；這台電腦的模型不用錢，沒有就馬上寫；外部 API 要按了才寫；打開了〔先寫好〕的，小程式自己會寫。 */
  async another() {
    const got = await this.look();
    if (got && this.stage === 'offer' && got.ready && !got.outside && !got.error) this.write();
  }
  heard(e) {
    if (e.type === 'engine' || e.type === 'hello') this.card?.setEngine(e.type === 'hello' ? e.engine : e);
    if (this.stage === 'read' && ['story', 'hello'].includes(e.type)) this.fresh();
    if (['wait', 'offer'].includes(this.stage) && ['story', 'engine', 'hello'].includes(e.type)) this.look(true);
  }

  // ---- 讀 ----
  read(story, genres) {
    this.stage = 'read';
    this.story = this.flow.story = story;
    this.flow.settings = this.settings;
    speak(story.pack);
    this.card ??= new StoryCard(this.flow);
    this.marks = { ...story.marks };
    this.save = saver('PUT', `/api/story/${story.id}`);
    this.spots = story.words.map(() => []);
    this.rows = [];
    const box = el('section', 'gr-box v-card'), head = el('div', 'gr-row'), title = worded(el('h2', 'v-title', story.title), story.lang, true), text = this.text = worded(el('div', 'v-text'), story.lang);
    text.append(...story.paras.map((p) => {
      const node = el('p');
      p.forEach((s, i) => { if (i && story.gap) node.append(story.gap); node.append(this.sentence(s)); });
      return node;
    }));
    head.append(title);
    if (!story.pack.same) { // 每一段下面放那一段的翻譯，預設收著
      this.zh = false;
      this.zhSays = el('div', 'gr-sm');
      this.zhSays.setAttribute('role', 'status');
      this.zhBtn = btn('', () => { this.zh = !this.zh; this.wanted = false; this.turned(); });
      head.append(this.zhBtn);
      this.turned();
    }
    let last = null;
    text.addEventListener('click', (e) => {
      const before = last, sel = getSelection();
      last = { t: performance.now(), x: e.clientX, y: e.clientY };
      if (before && last.t - before.t < DOUBLE_MS && Math.hypot(last.x - before.x, last.y - before.y) < DOUBLE_PX) {
        last = null;
        sel.removeAllRanges(); // 瀏覽器自己會把連點兩下的字選起來
        if (!story.pack.same) this.card.sentence(e);
        return;
      }
      if (!sel.isCollapsed) return;
      const due = e.target.closest('.gr-due');
      if (due) this.explain(due); else this.card.word(e);
    });
    text.addEventListener('keydown', (e) => {
      const due = e.target.closest('.gr-due');
      if (due && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); this.explain(due, true); }
    });
    box.append(el('div', 'gr-sm', [genres.find((g) => g.id === story.genre)?.name, story.level].filter(Boolean).join('　')), head, el('div', 'gr-sm', story.pack.same ? tr`畫底線的是要複習的字，點一下看解釋。` : tr`畫底線的是要複習的字。點一下看解釋，點兩下看整句的翻譯。`), ...(story.pack.same ? [] : [this.zhSays]), text);
    if (['facts', ''].includes(story.genre)) { // 空的＝模型沒說寫的是哪一種，可能是知識短文
      const note = el('div', 'v-note');
      note.append(el('div', 'gr-sm', tr`內容是模型寫的，不保證正確。`));
      box.append(note);
    }
    this.host.body.replaceChildren(box, this.list(), this.acts());
    story.words.forEach((_, n) => this.paint(n));
    scrollTo(0, 0);
  }
  /** 整篇翻譯：打開或收起。還沒翻好就請小程式翻，翻好的事件來了再放上去。 */
  turned() {
    const { story, text } = this;
    this.zhBtn.textContent = this.zh ? tr`收起翻譯` : tr`看翻譯`;
    this.zhBtn.setAttribute('aria-expanded', String(this.zh));
    for (const x of text.querySelectorAll('.v-turned')) x.remove();
    this.zhSays.textContent = '';
    if (!this.zh) return;
    if (!story.translated) {
      if (story.translating) this.zhSays.textContent = tr`正在翻譯，好了會自己出現。`;
      else if (this.wanted) this.zhSays.textContent = tr`沒有翻譯好，收起來再按一次〔看翻譯〕。`;
      else {
        this.wanted = story.translating = true;
        this.zhSays.textContent = tr`正在翻譯，好了會自己出現。`;
        api('POST', `/api/story/${story.id}/zh`, {}).then(() => this.fresh()).catch((e) => { story.translating = false; if (this.story === story) this.zhSays.textContent = e.message; });
      }
      return;
    }
    [...text.querySelectorAll('p')].forEach((p, i) => {
      const zh = worded(el('p', 'v-turned', story.paras[i].map((s) => homeText(s.zh) || tr`（這一句沒有翻到，點兩下原文再問一次）`).join(homeGap)));
      p.after(zh);
    });
  }
  /** 正在讀的這一篇，翻譯有新的消息：只更新翻譯，不重畫。 */
  async fresh() {
    const { story } = this, mine = this.asked = (this.asked ?? 0) + 1; // 先問的可能後到，只收最後問的那一次
    if (story.translated) return;
    const got = await api('GET', `/api/story?lang=${encodeURIComponent(this.host.lang())}`).catch(() => null);
    if (this.stage !== 'read' || this.story !== story || mine !== this.asked || got?.story?.id !== story.id) return;
    const { paras, translated, translating } = got.story;
    Object.assign(story, { paras, translated, translating });
    if (this.zh) this.turned();
  }
  sentence({ bits }) {
    const s = el('gr-s');
    for (const b of bits) {
      if (typeof b === 'string' || !this.story.words[b.w].on) { s.append(b.t ?? b); continue; } // 後來在單字卡考過的，就是普通的字
      const w = el('span', 'gr-due', b.t);
      w.dataset.w = b.w;
      w.tabIndex = 0;
      w.setAttribute('role', 'button');
      this.spots[b.w].push(w);
      s.append(w);
    }
    s.normalize();
    return s;
  }
  list() {
    const box = el('section', 'gr-box v-list'), all = el('ul', 'gr-list gr-open');
    this.story.words.forEach((w, n) => {
      if (!w.on) return;
      const li = el('li'), row = el('div', 'gr-item'), what = el('div'), name = el('div', '', w.word), pick = el('select', 'gr-input gr-w2');
      name.lang = this.story.lang;
      what.append(name, el('div', 'gr-sm', this.meaning(w)));
      pick.setAttribute('aria-label', tr`${w.word} 記不記得`);
      pick.append(...PICKS.map(([v, text]) => new Option(text, v)));
      pick.addEventListener('change', () => this.mark(n, PICKS.find(([v]) => String(v) === pick.value)[0]));
      this.rows[n] = pick;
      row.append(what, pick);
      li.append(row);
      all.append(li);
    });
    box.append(el('h2', 'gr-t-sec', tr`這一篇的字`), el('div', 'gr-sm', tr`沒點過的當作記得，點開看過的當作有點難，都可以改。`), all);
    return box;
  }
  acts() {
    const line = el('div', 'v-acts'), n = this.story.words.filter((w) => w.on).length;
    for (const [text, says, act, main] of [[tr`完成`, tr`記錄 ${n} 個字`, () => this.done(), true], [tr`換一篇`, tr`字留到下一篇`, () => this.skip()], [tr`離開`, tr`不會記錄`, () => { location.href = '/'; }]]) {
      const one = el('div', 'v-grade'), b = btn(text, act);
      if (main) b.dataset.main = '';
      one.append(b, el('span', 'gr-sm', says));
      line.append(one);
    }
    return line;
  }
  meaning(w) { return homeText(w.said) || (w.from_model ? homeText(w.zh) : dictText(w.zh)) || tr`中文等模型有空時補上`; }

  mark(n, how) {
    this.marks[n] = how;
    this.save({ marks: this.marks });
    this.paint(n);
  }
  paint(n) {
    if (this.rows[n]) this.rows[n].value = String(this.marks[n] ?? GOOD);
    for (const s of this.spots[n]) s.toggleAttribute('data-done', n in this.marks);
  }
  /** 要複習的字的卡片：意思、書裡那一句、記不記得。 */
  explain(node, keys = false) {
    const { card } = this, n = Number(node.dataset.w), w = this.story.words[n], range = document.createRange(), all = document.createRange();
    range.selectNodeContents(node);
    all.selectNodeContents(node.closest('gr-s'));
    const mine = card.show(range, { range: all }, tr`要複習的字`), row = el('div', 'gr-row'), sound = speaker(w.word, this.story.pack.say), now = this.marks[n] ?? HARD;
    node.dataset.on = '';
    card.lit = { clear: () => { delete node.dataset.on; card.lit = null; } };
    const name = el('div', 'gr-head', w.word);
    name.lang = this.story.lang;
    row.append(name, ...(sound ? [sound] : []));
    card.node.append(row, ...(w.ipa ? [ipa(w.ipa)] : []), el('div', 'gr-ctx', this.meaning(w)));
    const more = w.from_model ? '' : dictText(w.zh);
    if (more && more !== this.meaning(w)) card.node.append(el('div', 'gr-sm', more));
    if (w.seen?.shown) {
      const from = el('div', 'gr-sec'), said = el('div');
      said.lang = this.story.lang;
      dressed(said, w.seen.shown, w.seen.surface, (x) => el('mark', '', x));
      from.append(said, ...(w.seen.zh ? [el('div', 'gr-sm', homeText(w.seen.zh))] : []), el('div', 'gr-sm', [w.seen.title, w.seen.chapter].filter(Boolean).join('　')));
      card.node.append(from);
    }
    const choose = el('div', 'gr-sec'), set = (v) => { this.mark(n, v); card.close(); }, says = (v) => (v === 'known' ? tr`不再考` : v === 'remove' ? tr`從單詞本移除` : wait(w.next[v]));
    const one = seg(PICKS.slice(0, 3), now, set), two = el('div', 'gr-acts gr-thirds');
    one.node.classList.add('gr-full');
    for (const [v, text] of PICKS.slice(3)) { const b = btn(text, () => set(v)); b.setAttribute('aria-pressed', String(v === now)); two.append(b); }
    one.node.setAttribute('aria-label', tr`記不記得`);
    choose.append(one.node, el('div', 'gr-sm', tr`${PICKS.find(([v]) => v === now)[1]}：${says(now)}`), two);
    card.node.append(choose);
    card.place();
    if (keys) { card.back = node; choose.querySelector('[aria-pressed=true]').focus({ preventScroll: true }); }
    // 看過解釋＝有點難；點兩下查整句的第一下不算
    if (!(n in this.marks)) card.timer = setTimeout(() => { if (card.now === mine) this.mark(n, HARD); }, DOUBLE_MS);
  }

  // ---- 讀完、不讀了 ----
  async end(what) {
    if (this.busy) return;
    this.busy = true;
    this.card.close();
    try { await what(); } catch (e) {
      this.host.sorry(e);
      if (e.code === 'bad_story') this.look(); // 在別的地方讀完了
    } finally { this.busy = false; }
  }
  done() {
    return this.end(async () => {
      const { story, marks } = this, got = await api('POST', `/api/story/${story.id}/done`, { marks });
      const how = story.words.flatMap((w, n) => (w.on ? [marks[n] ?? GOOD] : [])), lines = [PICKS.map(([v, text]) => [text, how.filter((x) => x === v).length]).filter(([, k]) => k).map(([text, k]) => tr`${text} ${k} 個`).join(tr`、`)];
      await this.rest({ title: tr`讀完了`, lines, id: story.id, undo: got.undo });
    });
  }
  undo({ id, undo }) {
    return this.end(async () => { await api('POST', `/api/story/${id}/undo`, { undo }); await this.look(); });
  }
  skip() {
    return this.end(async () => {
      const { id } = this.story;
      await api('POST', `/api/story/${id}/skip`, {});
      this.host.toast.say(tr`換掉這一篇了`, { button: btn(tr`復原`, () => this.end(async () => { await api('POST', `/api/story/${id}/keep`, {}); this.host.toast.hide(); await this.look(); })) });
      await this.another();
    });
  }
}
