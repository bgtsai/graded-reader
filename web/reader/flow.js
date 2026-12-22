// 改寫的流程：目前頁的狀態、什麼時候換成改寫、告訴小程式接下來要改哪些。
// 原則：已經在看的頁不會自己換掉。翻頁、跳轉、使用者自己換難度時，準備好的直接就是改寫；
// 正在看的頁等使用者點一下才換。
import { change, place } from './bridge.js';
import { Chapters } from './chapters.js';
import { pagesFrom } from './pages.js';
import { offsetIn, paraText, paragraphs, pointAt } from './paras.js';
import { sentenceAt, spansOf } from './position.js';
import { api } from './store.js';

export const LEVELS = ['A2', 'B1', 'B2', 'C1'];
const LEVEL_WAIT_MS = 400;   // 連按〔更簡單〕〔更難〕，停手這麼久才送
const FRESH_GREEN_MS = 500;  // 剛變綠的這段時間，點下去多半是想查字
const JUMP_WAIT_MS = 1500;   // 跳到別章時，最多等這麼久把那章的改寫讀好
const SCROLL_REST_MS = 400;
const HOLD_MS = 1500;
const BEFORE_CHARS = 3000;
const SENTENCE_BEFORE_CHARS = 600;
const COMMON = /\b(the|and|of|to|a|in|he|she|it|was|is|that|you|i)\b/gi;
const ENOUGH_LETTERS = 300, COMMON_SHARE = 0.12;

const pick = (x) => (Array.isArray(x) ? x[0] : x);
const wait = (ms) => new Promise((r) => { setTimeout(r, ms); });
const words = (s) => s.match(/[A-Za-z]+/g)?.length ?? 0;

export class Flow {
  constructor(mod, { bookId, title, settings, level, onState }) {
    Object.assign(this, { mod, bookId, title, settings, level, onState });
    this.view = mod.view;
    this.renderer = mod.view.renderer;
    this.mode = settings.mode === 'original' ? 'original' : 'rewrite';
    this.client = crypto.randomUUID();
    this.chapters = new Chapters(this.view);
    this.ch = null;            // 開著的那一章 { index, doc, els, paras, texts }
    this.shown = new WeakMap(); // 段落 → 顯示的是哪一級
    this.stale = new WeakSet(); // 段落 → 要換掉（重新改寫、換難度）
    this.pages = [[]];
    this.engine = { state: 'stopped', message: '' };
    this.progress = null;
    this.sent = '';
    this.greenAt = 0;
    this.blocked = '';
  }

  start() {
    const { view, renderer } = this;
    view.addEventListener('load', ({ detail: { doc, index } }) => this.enter(doc, index));
    renderer.addEventListener('relocate', ({ detail: { reason } }) => {
      if (reason !== 'anchor') this.onMove?.();
      // 手指滑動翻頁不經過 next／prev。微工作在畫出來之前做，看不到換的過程
      if (reason === 'snap') queueMicrotask(() => this.arrive());
      this.soon();
    });
    // 閱讀器停下來 0.25 秒才報捲動，要知道「還在捲」得看捲動的那個框。它的 scrollBy 有範圍限制，也直接動這個框
    this.scroller = window.__cwfm.shadowMap.get(renderer).getElementById('container');
    this.scroller.addEventListener('scroll', () => this.restSoon(), { passive: true });
    this.wrapTurns();
    const now = renderer.getContents()[0];
    if (now) this.enter(now.doc, now.index);
    this.listen();
    for (const kind of ['beforeunload', 'pagehide']) addEventListener(kind, () => { this.leaving = true; });
    addEventListener('pageshow', () => { this.leaving = false; });
  }

  // ---- 章節 ----
  enter(doc, index) {
    const els = paragraphs(doc), c = this.chapters.known(index, els);
    this.pages = [[]];
    this.ch = { index, doc, els, texts: null, paras: null };
    const mine = this.ch;
    this.checkLanguage(els);
    if (c) {
      // 在排版之前就換好，打開就是改寫
      Object.assign(mine, c);
      place(this.take());
    }
    this.chapters.read(index, els, this.level).then(async (r) => {
      if (this.ch !== mine) return;
      Object.assign(mine, r);
      this.arrive();
      this.refresh(!c);
      for (const i of [index + 1, index - 1]) await this.chapters.ahead(i, this.level);
      this.soon(); // 這一章剩不到幾頁時，後面幾頁在下一章
    }).catch((e) => this.trouble(e));
  }

  /** 不是英文的書不改寫。書沒有標語言時，看常用字的比例。 */
  checkLanguage(els) {
    if (this.guessed) return;
    const tag = pick(this.view.book?.metadata?.language);
    if (typeof tag === 'string' && tag && !/^(und|mul|zxx)/i.test(tag)) {
      this.guessed = true;
      if (!/^en/i.test(tag)) this.blocked = '這本書不是英文，不改寫。';
      return;
    }
    const text = els.slice(0, 40).map(paraText).join(' ');
    if (text.replace(/[\s\d\p{P}]/gu, '').length < ENOUGH_LETTERS) return; // 書名頁之類，下一章再看
    this.guessed = true;
    if ((text.match(COMMON)?.length ?? 0) < words(text) * COMMON_SHARE || !words(text)) this.blocked = '這本書看起來不是英文，不改寫。';
  }

  // ---- 哪些段落 ----
  wanted(i) { return this.ch.paras[i].rewrite && !this.blocked; }
  ready(i) { return !!this.chapters.get(this.ch.paras[i].key, this.level); }
  /** 已經是該顯示的樣子。 */
  fine(i) {
    const p = this.ch.els[i], lv = this.shown.get(p);
    return !!lv && !this.stale.has(p) && (lv === this.level || !this.settings.redo_on_back);
  }
  pending(list = this.pages[0]) { return this.ch?.paras ? list.filter((i) => this.wanted(i) && !this.fine(i)) : []; }

  /** 這一章所有準備好、還沒換的段落，標成已經換了。 */
  take(which = () => true) {
    if (!this.ch?.paras || this.mode !== 'rewrite') return [];
    const out = [];
    this.ch.els.forEach((p, i) => {
      if (!this.wanted(i) || this.fine(i) || !this.ready(i) || !which(i)) return;
      const { key, sentences } = this.ch.paras[i];
      out.push({ p, sentences, out: this.chapters.get(key, this.level) });
      this.shown.set(p, this.level);
      this.stale.delete(p);
    });
    return out;
  }

  /** 把準備好的都換上，at 那一句排在頁首。回傳有沒有換。 */
  swap(at = this.pageStart()) {
    const list = this.take();
    if (list.length) change(list, at);
    return !!list.length;
  }
  /** 還在捲就重新等；改寫好一段時已經在等的話不延後，不然一直有新的就一直輪不到。 */
  restSoon(moving = true) {
    if (!this.renderer.scrolled || (!moving && this.scrollTimer)) return;
    clearTimeout(this.scrollTimer);
    this.scrollTimer = setTimeout(() => { this.scrollTimer = 0; this.swapAround(); }, SCROLL_REST_MS);
  }
  /** 捲動模式沒有「翻到下一頁」的時機：停下來時把畫面外的先換好，看得到的不動。 */
  swapAround() {
    if (!this.renderer.scrolled || !this.ch?.paras) return;
    this.refresh();
    const seen = new Set(this.pages[0].map((i) => this.ch.els[i])), { els } = this.ch;
    const keep = els.find((p) => seen.has(p)), top = () => keep.getBoundingClientRect().top + this.ch.doc.defaultView.frameElement.getBoundingClientRect().top;
    const list = this.take((i) => !seen.has(els[i]));
    if (!list.length) return;
    const was = keep && top();
    change(list, this.pageStart());
    if (!keep) return;
    // 重新排版只會停在同一行附近，差的那一點補回來。瀏覽器量到高度變了，稍後還會再排一次
    const { renderer } = this, fix = () => { const d = top() - was; if (Math.abs(d) >= 0.5) this.scroller.scrollTop += d; };
    const again = ({ detail: { reason } }) => { if (reason === 'anchor') fix(); };
    this.release?.();
    fix();
    // 圖片晚載好也會再排一次，所以要守一陣子；使用者一動就放手
    const { doc } = this.ch, hands = ['wheel', 'pointerdown', 'touchstart', 'keydown'], places = [doc, document];
    const release = this.release = () => {
      clearTimeout(timer);
      renderer.removeEventListener('relocate', again);
      for (const d of places) for (const h of hands) d.removeEventListener(h, release);
    };
    const timer = setTimeout(release, HOLD_MS);
    renderer.addEventListener('relocate', again);
    for (const d of places) for (const h of hands) d.addEventListener(h, release, { passive: true });
  }
  pageStart() { return this.mod.pageStart().cfi; }

  /** 使用者剛到這一頁（不是停在這頁等改寫）：準備好了就直接是改寫。 */
  arrive() { if (this.swap()) this.soon(); }

  // ---- 翻頁與跳轉 ----
  wrapTurns() {
    const { renderer } = this;
    const next = renderer.next.bind(renderer), prev = renderer.prev.bind(renderer), goTo = renderer.goTo.bind(renderer);
    let busy = false;
    const turn = (move) => async (distance) => {
      if (busy) return; // 閱讀器自己也會擋；這裡不擋的話，會換了內容卻沒有翻頁
      busy = true;
      try { await move(distance); } finally { busy = false; }
    };
    renderer.next = turn((distance) => {
      const from = renderer.start, moved = next(distance); // 同一章裡，位置在這一行就已經換好了
      // 停在新的一頁、畫面還沒畫出來時換上改寫，看不到原文閃過去
      if (!renderer.scrolled && renderer.start !== from && renderer.page <= renderer.pages - 2) this.swap();
      return moved;
    });
    renderer.prev = turn((distance) => {
      // 先換好、這一頁的開頭不動，前一頁的結尾才會剛好接到這裡
      if (!renderer.scrolled && renderer.page > 1) this.swap();
      return prev(distance);
    });
    renderer.goTo = async (target) => {
      this.release?.();
      const nav = await target;
      if (nav && this.mode === 'rewrite') {
        if (nav.index === this.ch?.index) this.swap();
        else if (nav.index >= 0) await Promise.race([this.chapters.ahead(nav.index, this.level).catch(() => {}), wait(JUMP_WAIT_MS)]);
      }
      this.jumped = true;
      return goTo(nav);
    };
  }

  // ---- 狀態 ----
  soon() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => { const now = !!this.jumped; this.jumped = false; this.refresh(now); });
  }

  /** 重新量這一頁，告訴小程式。now：不等停留時間。 */
  refresh(now = false) {
    clearTimeout(this.timer);
    if (!this.ch?.paras) return;
    this.pages = pagesFrom(this.renderer, this.ch.doc, this.ch.els, 1 + this.settings.pages_stock);
    this.tell(now);
    this.update();
  }

  /** 目前頁的狀態。kind＝圓點顏色，ring＝光圈（沒有就不亮）。 */
  state() {
    const S = (kind, text, more) => ({ kind, text, ring: null, ...more });
    if (this.blocked) return S('idle', this.blocked);
    if (this.mode === 'original') return S('idle', '看原文');
    if (!this.ch?.paras) return this.error ? S('bad', this.error) : S('idle', '正在讀這一章');
    const page = this.pages[0], want = page.filter((i) => this.wanted(i)), left = this.pending();
    if (!want.length) return S('idle', '這一頁不用改寫');
    const gaps = want.reduce((n, i) => n + (this.gapsOf(i)), 0);
    if (!left.length) return gaps ? S('warn', '已改寫', { gaps }) : S('ok', '已改寫', { gaps });
    if (left.every((i) => this.ready(i))) return S('ok', '改寫好了，點一下書頁就換', { ring: 1, green: true, gaps });
    const shown = left.map((i) => this.shown.get(this.ch.els[i])).find(Boolean);
    const original = left.some((i) => !this.shown.has(this.ch.els[i]));
    if (this.error) return S('bad', this.error, { gaps, original });
    const e = this.engine;
    if (e.state !== 'ready') {
      const text = e.eta_s ? `${e.message}，約 ${this.about(e.eta_s)}` : e.message.replace(/。$/, '');
      return S(e.state === 'error' ? 'bad' : 'idle', text, { gaps, original, engine: true });
    }
    const p = this.told && this.progress?.level === this.level ? this.progress : null;
    if (p?.failed.length) return S('warn', '這一頁有段落一直沒改寫成功', { gaps, original, failed: p.failed });
    const total = want.reduce((n, i) => n + this.ch.paras[i].sentences.length, 0);
    const done = want.reduce((n, i) => n + (this.ready(i) || this.fine(i) ? this.ch.paras[i].sentences.length : 0), 0);
    const share = Math.max(done / total, p?.sentences ? p.done / p.sentences : 0);
    const eta = p?.eta_s ? `，約 ${this.about(p.eta_s)}` : '';
    const other = shown && !original && shown !== this.level ? `先顯示 ${shown}，` : '';
    return S('busy', `${other}${this.level} ${shown === this.level ? '重新' : ''}改寫中${eta}`, { ring: share, gaps, original });
  }
  about(s) { return s >= 90 ? `${Math.round(s / 60)} 分` : `${Math.max(1, Math.round(s))} 秒`; }
  /** 這一段在目前頁上有幾句是補的原文。 */
  gapsOf(i) {
    const gaps = spansOf(this.ch.els[i])?.filter((s) => s.classList.contains('gr-gap')) ?? [];
    return gaps.length && pagesFrom(this.renderer, this.ch.doc, gaps, 1)[0].length;
  }

  update() {
    const s = this.state();
    if (s.green && !this.green) this.greenAt = performance.now();
    this.green = !!s.green;
    this.onState({ ...s, level: this.level, mode: this.mode, blocked: this.blocked, engineState: this.engine, ahead: this.told && this.mode === 'rewrite' ? this.progress?.ahead ?? null : null });
  }

  trouble(e) {
    if (this.leaving) return; // 換頁時送到一半的請求會被瀏覽器切斷
    console.error('[gr]', e);
    this.error = e.code ? e.message : '跟小程式連不上';
    this.update();
  }

  // ---- 告訴小程式接下來要改哪些 ----
  tell(now) {
    if (this.blocked || this.mode !== 'rewrite') return;
    const { ch } = this, paras = [], place = new Map();
    const add = (c, i, name) => {
      const id = `${name} ${i}`;
      if (!place.has(id)) { place.set(id, paras.length); paras.push({ text: c.texts[i], chapter: name }); }
      return place.get(id);
    };
    const label = this.view.lastLocation?.tocItem?.label?.trim() ?? '';
    const pages = this.pages.map((page) => page.map((i) => add(ch, i, label)));
    this.fillFromNext(pages, add);
    const first = this.pages[0][0] ?? 0;
    let before = '';
    for (let i = first - 1; i >= 0 && before.length < BEFORE_CHARS; i--) before = `${ch.texts[i]} ${before}`;
    const body = { client: this.client, book_id: this.bookId, title: this.title, level: this.level, before: before.slice(-BEFORE_CHARS), paras, pages };
    const text = JSON.stringify(body);
    if (text === this.sent && !now) return;
    this.sent = text;
    this.told = false;
    api('PUT', '/api/rewrite/plan', { ...body, now }).then(({ progress, engine }) => {
      if (this.sent !== text) return;
      Object.assign(this, { progress, engine, told: true, error: '' });
      this.update();
    }).catch((e) => { this.sent = ''; this.trouble(e); });
  }

  /** 這一章剩下的頁數不夠存量，用下一章的開頭補，照這一章每頁的字數估分頁。 */
  fillFromNext(pages, add) {
    const need = 1 + this.settings.pages_stock, c = this.chapters.split.get(this.ch.index + 1);
    if (pages.length >= need || !c) return;
    const per = Math.max(80, this.ch.texts.reduce((n, t) => n + words(t), 0) / Math.max(1, this.renderer.pages - 2));
    let page = [], n = 0;
    for (let i = 0; i < c.texts.length && pages.length < need; i++) {
      page.push(add(c, i, '下一章'));
      n += words(c.texts[i]);
      if (n >= per) { pages.push(page); page = []; n = 0; }
    }
    if (page.length && pages.length < need) pages.push(page);
  }

  // ---- 小程式傳來的 ----
  listen() {
    const es = new EventSource(`/api/events?client=${this.client}`);
    let first = true;
    es.onmessage = ({ data }) => {
      const e = JSON.parse(data);
      if (e.type === 'hello') {
        this.engine = e.engine;
        this.error = '';
        if (!first) this.catchUp();
        first = false;
      } else if (e.type === 'engine') {
        this.engine = e;
      } else if (e.type === 'progress') {
        if (e.level) this.progress = e;
      } else if (e.type === 'para') {
        this.chapters.put(e.key, e.level, e.out);
        this.restSoon(false);
      } else return;
      this.update();
    };
    es.onerror = () => { this.error = '跟小程式的連線斷了，重新連線中'; this.update(); };
    setInterval(() => {
      if (this.engine.eta_s > 1) { this.engine.eta_s--; this.update(); }
    }, 1000);
  }

  /** 斷線又連上：中間改寫好的沒收到，小程式也可能重開過、不知道我們在哪。 */
  catchUp() {
    this.chapters.forget();
    this.sent = '';
    const { ch } = this;
    if (ch?.paras) this.chapters.fetch(ch.paras.map((p) => p.key), this.level).then(() => { if (this.ch === ch) this.refresh(true); }).catch((e) => this.trouble(e));
  }

  // ---- 使用者的動作 ----
  /** 換難度：-1 更簡單、1 更難。 */
  step(d) {
    const lv = LEVELS[LEVELS.indexOf(this.level) + d];
    if (!lv || this.blocked) return;
    this.level = lv;
    this.told = false;
    // 翻回去的頁可以留著舊的難度，但從這一頁開始都要新的
    if (this.ch?.paras) for (let i = this.pages[0][0] ?? 0; i < this.ch.els.length; i++) if (this.shown.get(this.ch.els[i]) !== lv) this.stale.add(this.ch.els[i]);
    this.update();
    clearTimeout(this.levelTimer);
    this.levelTimer = setTimeout(() => this.settle().catch((e) => this.trouble(e)), LEVEL_WAIT_MS);
  }

  async settle() {
    const { level, ch } = this;
    api('PUT', '/api/settings', { level }).catch((e) => console.error('[gr] 難度沒有存到', e));
    api('PUT', `/api/books/${this.bookId}/state`, { level }).catch((e) => console.error('[gr] 難度沒有存到', e));
    if (!ch?.paras) return;
    const key = ch.paras[this.pages[0][0]]?.key;
    if (key) api('POST', '/api/feedback', { kind: 'level', level, key, book_id: this.bookId }).catch((e) => console.error('[gr]', e));
    await this.chapters.fetch(ch.paras.map((p) => p.key), level);
    if (this.level !== level || this.ch !== ch) return;
    // 使用者自己要換的，整頁都有存檔就直接換，不用再點
    const left = this.pending();
    if (this.mode === 'rewrite' && left.length && left.every((i) => this.ready(i))) this.replace(null);
    this.refresh(true);
    this.chapters.ahead(ch.index + 1, level).then(() => this.soon()).catch(() => {});
  }

  setMode(mode) {
    if (mode === this.mode) return;
    this.mode = mode;
    this.settings.mode = mode;
    api('PUT', '/api/settings', { mode }).catch((e) => console.error('[gr] 沒有存到', e));
    const at = this.pageStart();
    if (mode === 'original') {
      const list = (this.ch?.els ?? []).filter((p) => this.shown.has(p));
      for (const p of list) { this.shown.delete(p); this.stale.delete(p); }
      if (list.length) change(list.map((p) => ({ p, out: null })), at);
    } else this.swap(at);
    this.refresh(true);
  }

  /** 綠圈時點書頁或按 Enter。回傳 true＝這一下用掉了，不查字。 */
  press(event) {
    if (!this.green || (event && performance.now() - this.greenAt < FRESH_GREEN_MS)) return false;
    this.replace(event ? this.sentenceUnder(event) : null);
    this.refresh();
    return true;
  }

  /** 換成改寫；hit＝點到的句子，排到頁首，並標出來讓眼睛找得到。 */
  replace(hit) {
    if (hit && this.fine(hit.i)) hit = null; // 點到的那段本來就是改寫，不用移動
    const at = hit ? this.cfiOf(hit) : this.pageStart();
    const mark = hit ?? this.sentenceAtStart();
    this.onMove?.();
    if (this.swap(at) && mark) this.mark(mark);
  }

  cfiOf({ i, n }) {
    const p = this.ch.els[i], q = pointAt(p, this.ch.paras[i].sentences[n][0]), r = this.ch.doc.createRange();
    r.setStart(q.node, q.offset);
    r.collapse(true);
    return this.view.getCFI(this.ch.index, r);
  }

  /** 第 i 段第 n 句的原文，跟它前面的一小段。 */
  original({ i, n }) {
    const { texts, paras } = this.ch, [a, b] = paras[i].sentences[n];
    let before = texts[i].slice(0, a);
    for (let k = i - 1; k >= 0 && before.length < SENTENCE_BEFORE_CHARS; k--) before = `${texts[k]} ${before}`;
    return { text: texts[i].slice(a, b).replace(/\s+/g, ' '), before: before.slice(-SENTENCE_BEFORE_CHARS) };
  }
  /** 這一句的改寫（不管現在顯示的是不是它）；沒有改寫或是漏句回傳空字串。 */
  simpler({ i, n }) { return this.chapters.get(this.ch.paras[i].key, this.level)?.[n] ?? ''; }

  /** 書裡的一點是哪一段第幾句。 */
  sentenceOf(node, offset) {
    const e = node?.nodeType === 1 ? node : node?.parentElement;
    const i = this.ch?.paras ? this.ch.els.findIndex((p) => p.contains(e)) : -1;
    if (i < 0) return null;
    const s = e.closest('gr-s');
    const n = s ? spansOf(this.ch.els[i]).indexOf(s) : e.closest('gr-p') ? 0 : sentenceAt(this.ch.paras[i].sentences, offsetIn(this.ch.els[i], node, offset));
    return n < 0 ? null : { i, n };
  }
  sentenceUnder({ target, clientX: x, clientY: y }) {
    const { doc } = this.ch;
    if (target.ownerDocument !== doc || !this.ch.els.some((p) => p.contains(target))) return null; // 點在空白或標題
    const c = doc.caretPositionFromPoint?.(x, y), r = c ? null : doc.caretRangeFromPoint?.(x, y);
    return c ? this.sentenceOf(c.offsetNode, c.offset) : r ? this.sentenceOf(r.startContainer, r.startOffset) : null;
  }
  sentenceAtStart() {
    const r = this.renderer.getVisibleRange();
    return r ? this.sentenceOf(r.startContainer, r.startOffset) : null;
  }

  mark({ i, n }) {
    const s = spansOf(this.ch.els[i])?.[n], keep = this.settings.mark_seconds * 1000;
    if (!s || !keep) return;
    s.classList.add('gr-mark');
    setTimeout(() => s.classList.add('gr-fade'), keep);
    setTimeout(() => s.classList.remove('gr-mark', 'gr-fade'), keep + 700);
  }

  /** 重新改寫這一頁；keys 給了就只做那幾段（重試）。 */
  async redo(keys, kind = 'redo') {
    const { level, ch } = this;
    if (!ch?.paras) return;
    const mine = keys ?? [...new Set(this.pages[0].filter((i) => this.wanted(i)).map((i) => ch.paras[i].key))];
    if (!mine.length) return;
    // 先丟掉舊的再送：新的可能比這個回應先到
    const old = mine.map((k) => [k, this.chapters.get(k, level)]);
    for (const k of mine) this.chapters.drop(k, level);
    try {
      await api('POST', '/api/rewrite/redo', { keys: mine, level, kind, book_id: this.bookId });
      ch.paras.forEach((p, i) => { if (mine.includes(p.key) && this.shown.has(ch.els[i])) this.stale.add(ch.els[i]); });
      this.refresh(true);
    } catch (e) {
      for (const [k, out] of old) if (out && !this.chapters.get(k, level)) this.chapters.put(k, level, out);
      this.trouble(e);
    }
  }
  gapKeys() { return this.pages[0].filter((i) => this.gapsOf(i)).map((i) => this.ch.paras[i].key); }
  keyOf(node) { return this.ch?.paras[this.ch.els.findIndex((p) => p.contains(node))]?.key; }

  async restartEngine() {
    try { this.engine = await api('POST', '/api/engine/start', {}); this.error = ''; this.refresh(true); } catch (e) { this.trouble(e); }
  }
}
