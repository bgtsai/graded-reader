// 改寫的流程：目前頁的狀態、什麼時候換成改寫、告訴小程式接下來要改哪些。
// 原則：已經在看的頁不會自己換掉。翻頁、跳轉、使用者自己換難度時，準備好的直接就是改寫；
// 正在看的頁等使用者點一下才換。
import { native, tr } from '/ui/text.js';
import { foreign, useScript } from '../hanzi.js';
import { live } from '../live.js';
import { change, coverWith, place } from './bridge.js';
import { Chapters } from './chapters.js';
import { Compare, MIN_WIDTH } from './compare.js';
import { pagesFrom } from './pages.js';
import { offsetIn, paraText, paragraphs, pointAt } from './paras.js';
import { sentenceAt, spansOf } from './position.js';
import { api } from './store.js';
import { type } from './type.js';

/** 沒有合的語言包的書也打得開，只是不改寫；這些值只是讓畫面有東西可以算。 */
const NO_PACK = { code: '', levels: ['A2', 'B1', 'B2', 'C1'], level: 'B1', tag: 'ZH', same: false, say: 'en-US', notes: {}, spaced: true };
const LEVEL_WAIT_MS = 400;   // 連按〔更簡單〕〔更難〕，停手這麼久才送
const FRESH_GREEN_MS = 500;  // 剛變綠的這段時間，點下去多半是想查字
const JUMP_WAIT_MS = 1500;   // 跳到別章時，最多等這麼久把那章的改寫讀好
const SCROLL_REST_MS = 400;
const HOLD_MS = 1500;
const SIZE_WAIT_MS = 200;
const BEFORE_CHARS = 3000;
const SENTENCE_BEFORE_CHARS = 600;
const ENOUGH_LETTERS = 300;

import { putSide } from '../sides.js';
import { aim, changeOf, keepOf, localeOf, mixed, nameOf, rewritten, seen, slotOf, stepsOf, tongueOf, translated } from '../two.js';
import { use as useTongue } from './tongue.js';

const pick = (x) => (Array.isArray(x) ? x[0] : x);
const wait = (ms) => new Promise((r) => { setTimeout(r, ms); });
const words = (s) => s.match(/\p{L}+/gu)?.reduce((n, w) => n + (/[\u3040-\u30ff\u3400-\u9fff\u0e00-\u0e7f]/.test(w) ? Math.ceil(w.length / 2) : 1), 0) ?? 0; // 沒有空格的文字：兩個字算一個，跟 segment.py 一樣

/** 這本書記著要看原文或改寫，跟這台裝置平常看的不一樣時，只改這一次打開的樣子，不存回設定。 */
export function enter(settings, view) {
  if (!view || view === 'rows') return; // rows＝在「要處理什麼」一列一列選的，照選的就好
  const want = view === 'original' ? 'original' : 'simple', other = want === 'simple' ? 'original' : 'simple', sides = ['compare_left', 'compare_right'];
  if (settings.mode === 'compare') {
    if (sides.some((k) => settings[k] === want)) { if (want === 'original') for (const k of sides) if (settings[k] === 'simple') settings.mode = 'original'; return; }
    const k = sides.find((x) => settings[x] === other);
    if (k) settings[k] = want;
  } else settings.mode = want === 'simple' ? 'rewrite' : 'original';
}

export class Flow {
  constructor(mod, { bookId, title, settings, pack, tag, grade, level, two, alone, plain, onState }) {
    this.pack = pack ?? NO_PACK; // 這本書的語言：有哪幾級、翻譯存成什麼代碼（packs.py 的 public）
    Object.assign(this, { mod, bookId, title, settings, tag, grade, level: level ?? this.pack.level, plain, onState }); // level：改寫的難度，看的是兩種翻譯時也留著
    this.face = two ?? [this.level, this.pack.same ? '' : this.pack.tag]; // 對照時的兩份
    this.solo = alone ?? this.level; // 單頁看哪一份的代碼，'original'＝原文；跟對照各記各的
    this.two = this.face; // 畫面上的兩份各是哪一份（two.js）：simple 是第 1 份、zh 是第 2 份
    useTongue(this.pack);
    this.view = mod.view;
    this.renderer = mod.view.renderer;
    this.want = settings.mode; // 使用者選的；視窗太窄時對照放不下，mode 會先退回單頁
    this.client = crypto.randomUUID();
    this.chapters = new Chapters(this.view, bookId);
    this.chapters.ratio = settings.mix_ratio;
    this.ch = null;            // 開著的那一章 { index, doc, els, paras, texts }
    this.shown = new WeakMap(); // 段落 → 顯示的是哪一級
    this.outs = new WeakMap(); // 段落 → 顯示的內容
    this.stale = new WeakSet(); // 段落 → 要換掉（重新改寫、換難度）
    this.zh = new WeakMap();   // 段落 → 第 2 份顯示的內容
    this.zhCode = new WeakMap(); // 段落 → 第 2 份顯示的是哪一份
    this.zhStale = new WeakSet();
    this.pages = [[]];
    this.engine = { state: 'stopped', message: '' };
    this.progress = null;
    this.sent = '';
    this.greenAt = 0;
    this.blocked = pack ? '' : tr`還沒有這種語言的語言包，不改寫。`;
    this.cmp = new Compare(this);
    this.mode = this.fitting();
    this.two = this.placed();
    coverWith(() => this.cmp.range());
  }

  get narrow() { return innerWidth < MIN_WIDTH; }
  /** 現在真的能用哪一種。 */
  fitting() { return this.want === 'compare' && (this.narrow || this.blocked) ? this.alone : this.want; }
  /** 單頁看哪一種：rewrite 第 1 格、zh 第 2 格、original。 */
  get other() { return this.solo === 'original' ? 'original' : this.slotOf(this.solo) ? 'zh' : 'rewrite'; }
  slotOf(code) { return slotOf(this.face, code); }
  /** 畫面上的兩格現在各是哪一份。 */
  placed(mode = this.mode) { const { solo, face } = this; return mode === 'compare' || solo === 'original' || face.includes(solo) ? face : face.map((x, n) => (n === this.slotOf(solo) ? solo : x)); }
  /** 離開對照時單頁看什麼。原文夠簡單的書（plain）不會自己跑去改寫。 */
  get alone() { return this.plain && rewritten(this.solo) ? 'original' : this.other; }

  /** 畫面上有哪幾份要等模型做的：simple 第 1 份、zh 第 2 份。 */
  get kinds() {
    if (this.mode !== 'compare') return { rewrite: ['simple'], zh: ['zh'] }[this.mode] ?? [];
    const { compare_left: a, compare_right: b } = this.settings;
    return ['simple', 'zh'].filter((k) => k === a || k === b);
  }
  levelOf(kind) { return this.two[kind === 'zh' ? 1 : 0]; }
  /** 單頁看的是翻譯。 */
  get reads() { return !this.cmp.on && this.kinds.length > 0 && this.foreign(this.kinds[0]); }
  /** 這一段現在顯示的是哪一份。 */
  codeOf(kind, p) { return (kind === 'zh' ? this.zhCode : this.shown).get(p) ?? ''; }
  /** 這一份是翻譯，不是改寫。 */
  foreign(kind) { return translated(this.levelOf(kind)); }
  /** 內容是哪種語言，跟書一樣是 undefined。 */
  langOf(kind) { return localeOf(this.pack, this.levelOf(kind)) || undefined; }
  /** 要先跟小程式拿存檔的難度。 */
  get levels() { return this.kinds.includes('zh') ? [...new Set(this.two)] : [this.two[0]]; }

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
    this.tongues();
    addEventListener('resize', () => { clearTimeout(this.sizeTimer); this.sizeTimer = setTimeout(() => this.fit(), SIZE_WAIT_MS); });
    const now = renderer.getContents()[0];
    if (now) this.enter(now.doc, now.index);
    this.dress();
    if (this.mode === 'compare') this.cmp.open(renderer.getVisibleRange());
    this.listen();
    for (const kind of ['beforeunload', 'pagehide']) addEventListener(kind, () => { this.leaving = true; });
    addEventListener('pagehide', () => this.keepLevel());
    addEventListener('pageshow', () => { this.leaving = false; });
  }

  // ---- 章節 ----
  enter(doc, index) {
    const els = paragraphs(doc), c = this.chapters.known(index, els);
    this.pages = [[]];
    this.ch = { index, doc, els, texts: null, paras: null };
    const mine = this.ch;
    this.cmp.leave();
    this.checkLanguage(els);
    if (this.mode !== this.fitting()) this.fit();
    if (c) {
      // 在排版之前就換好，打開就是改寫
      Object.assign(mine, c);
      const list = this.take();
      if (!this.cmp.on) place(list);
    }
    this.chapters.read(index, els, this.levels).then(async (r) => {
      if (this.ch !== mine) return;
      Object.assign(mine, r);
      // 開書時閱讀器自己跳到上次的位置，那一次沒有經過下面的 goTo
      if (this.cmp.on && !this.cmp.start && this.cmp.target === null && !this.going) this.cmp.land(this.renderer.getVisibleRange());
      else if (!this.cmp.draw()) this.arrive();
      this.refresh(!c);
      for (const i of [index + 1, index - 1]) await this.chapters.ahead(i, this.levels);
      this.soon(); // 這一章剩不到幾頁時，後面幾頁在下一章
    }).catch((e) => this.trouble(e));
  }

  /** 書是中日韓的文字嗎。書沒有標語言時看內文。 */
  checkLanguage(els) {
    if (this.guessed) return;
    const tag = this.tag || pick(this.view.book?.metadata?.language);
    if (typeof tag === 'string' && tag && !/^(und|mul|zxx)/i.test(tag)) {
      this.guessed = true;
      this.written(type.groupOf(tag));
      return;
    }
    const text = els.slice(0, 40).map(paraText).join(' ');
    if (text.replace(/[\s\d\p{P}]/gu, '').length < ENOUGH_LETTERS) return; // 書名頁之類，下一章再看
    this.guessed = true;
    this.written((text.match(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/gu)?.length ?? 0) > text.length / 3 ? 'zh' : 'en');
  }
  /** 原文照哪一種語言那一組排。 */
  written(now) {
    if (now === type.book) return;
    type.book = now;
    this.mod.restyle();
  }

  /** 單頁、對照時，字的左右各留白多少 px（取比較窄的一邊）；用不到的那一種是 null。 */
  blanks() {
    const { ch, view } = this, o = view.getBoundingClientRect(), out = { single: null, compare: null };
    if (!this.narrow && !this.blocked) out.compare = Math.round(Math.min(o.left, innerWidth - o.right) + this.settings.compare_margin);
    const f = ch?.doc.defaultView?.frameElement?.getBoundingClientRect();
    if (!f) return out;
    // 量段落的框，不量字：最後一行很短的時候，右邊的留白看起來會比較寬
    let left = Infinity, right = Infinity;
    for (const p of ch.els) for (const r of p.getClientRects()) {
      const a = r.left + f.left, b = r.right + f.left;
      if (r.width < 20 || a < -1 || b > innerWidth + 1) continue;
      left = Math.min(left, a);
      right = Math.min(right, innerWidth - b);
    }
    if (left < Infinity) out.single = Math.round(Math.min(left, right));
    return out;
  }

  /** 翻頁的箭頭看哪一條留白：螢幕邊緣到內文，x 是正中央（最後停在哪裡由 bridge.js 的 arrowX() 算）。跟點擊區多寬無關。
      用整章的段落算，不只看這一頁：每頁縮排不一樣，箭頭才不會跳來跳去；翻頁滑到一半時量也一樣。 */
  arrowAt(dir) {
    const { ch, view, renderer } = this, o = view.getBoundingClientRect(), out = { left: o.left, right: innerWidth - o.right };
    let left = Infinity, right = Infinity;
    if (this.cmp.on) left = right = this.settings.compare_margin;
    else {
      const wide = renderer.size || o.width, beside = (o.width - wide) / 2; // 一頁比畫面窄時放在正中間
      for (const p of ch?.els ?? []) for (const r of p.getClientRects()) {
        if (r.width < 20 || r.width > wide) continue;
        const x = ((r.left % wide) + wide) % wide;
        left = Math.min(left, beside + x);
        right = Math.min(right, beside + wide - x - r.width);
      }
    }
    if (left < Infinity) this.sides = { left: Math.max(0, left), right: Math.max(0, right) };
    if (!this.sides) return null; // 還沒有看過有字的章節（封面）：閱讀器用原本的位置
    const blank = out[dir] + this.sides[dir];
    // room＝比較窄的那一邊：兩邊的箭頭用同一個大小，移得才會一樣多
    return { x: dir === 'left' ? blank / 2 : innerWidth - blank / 2, y: o.top + o.height / 2, blank, room: Math.min(out.left + this.sides.left, out.right + this.sides.right) };
  }

  // ---- 哪些段落 ----
  /** 太短的段落（“Yes, sir.”）不改寫，但中文還是要翻。 */
  wanted(i, kind = 'simple') { return this.needs(this.ch.paras[i], kind); }
  needs(p, kind) { return (this.foreign(kind) ? p.words > 0 : p.rewrite) && !this.blocked; }
  ready(i, kind = 'simple') { return !!this.chapters.get(this.ch.paras[i].key, this.levelOf(kind)); }
  /** 已經是該顯示的樣子。 */
  fine(i, kind = 'simple') {
    const p = this.ch.els[i];
    const lv = (kind === 'zh' ? this.zhCode : this.shown).get(p);
    return !!lv && !(kind === 'zh' ? this.zhStale : this.stale).has(p) && (lv === this.levelOf(kind) || !this.settings.redo_on_back);
  }
  pending(kind = 'simple') { return this.ch?.paras ? this.pages[0].filter((i) => this.wanted(i, kind) && !this.fine(i, kind)) : []; }
  /** 這一種在目前頁還有沒換上的，而且全部都好了。 */
  waiting(kind) { const left = this.pending(kind); return left.length > 0 && left.every((i) => this.ready(i, kind)); }

  /** 這一章所有準備好、還沒換的段落，標成已經換了。 */
  take(which = () => true) {
    if (!this.ch?.paras) return [];
    const out = [], { kinds } = this;
    if (kinds.includes('zh')) this.ch.els.forEach((p, i) => {
      if (!this.wanted(i, 'zh') || this.fine(i, 'zh') || !this.ready(i, 'zh') || !which(i)) return;
      const { key, sentences } = this.ch.paras[i], got = this.chapters.get(key, this.two[1]);
      this.zh.set(p, got);
      this.zhCode.set(p, this.two[1]);
      this.zhStale.delete(p);
      out.push({ p, sentences, out: got, lang: this.langOf('zh') });
    });
    if (kinds.includes('simple')) this.ch.els.forEach((p, i) => {
      if (!this.wanted(i) || this.fine(i) || !this.ready(i) || !which(i)) return;
      const { key, sentences } = this.ch.paras[i], got = this.chapters.get(key, this.two[0]);
      out.push({ p, sentences, out: got, lang: this.langOf('simple') });
      this.outs.set(p, got);
      this.shown.set(p, this.two[0]);
      this.stale.delete(p);
    });
    return out;
  }

  /** 對照模式要畫的內容；還沒有就回傳 undefined。 */
  outOf(i, kind = 'simple') { const p = this.ch.els[i]; if (kind === 'zh') return this.zh.get(p); return this.shown.has(p) ? this.outs.get(p) : undefined; }

  /** 把準備好的都換上，at 那一句排在頁首。回傳有沒有換。 */
  swap(at) {
    if (this.cmp.on) {
      if (!this.cmp.start || !this.take().length) return false;
      this.cmp.show(this.cmp.start, 'anchor');
      return true;
    }
    at ??= this.pageStart();
    const list = this.take();
    if (list.length) change(list, at);
    return !!list.length;
  }
  /** 還在捲就重新等；改寫好一段時已經在等的話不延後，不然一直有新的就一直輪不到。 */
  restSoon(moving = true) {
    if (!this.renderer.scrolled || this.cmp.on || (!moving && this.scrollTimer)) return;
    clearTimeout(this.scrollTimer);
    this.scrollTimer = setTimeout(() => { this.scrollTimer = 0; this.swapAround(); }, SCROLL_REST_MS);
  }
  /** 捲動模式沒有「翻到下一頁」的時機：停下來時把畫面外的先換好，看得到的不動。 */
  swapAround() {
    if (!this.renderer.scrolled || this.cmp.on || !this.ch?.paras) return;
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
      if (this.cmp.on) return this.cmp.turn(1);
      const from = renderer.start, moved = next(distance); // 同一章裡，位置在這一行就已經換好了
      // 停在新的一頁、畫面還沒畫出來時換上改寫，看不到原文閃過去
      if (!renderer.scrolled && renderer.start !== from && renderer.page <= renderer.pages - 2) this.swap();
      return moved;
    });
    renderer.prev = turn((distance) => {
      if (this.cmp.on) return this.cmp.turn(-1);
      // 先換好、這一頁的開頭不動，前一頁的結尾才會剛好接到這裡
      if (!renderer.scrolled && renderer.page > 1) this.swap();
      return prev(distance);
    });
    renderer.goTo = async (target) => {
      this.release?.();
      const nav = await target;
      if (nav && this.mode !== 'original') {
        if (nav.index === this.ch?.index) { if (!this.cmp.on) this.swap(); }
        else if (nav.index >= 0) await Promise.race([this.chapters.ahead(nav.index, this.levels).catch(() => {}), wait(JUMP_WAIT_MS)]);
      }
      this.jumped = true;
      this.going = true;
      let done;
      try { done = await goTo(nav); } finally { this.going = false; }
      if (this.cmp.on && nav && nav.index === this.ch?.index) this.cmp.land(nav.end ? 'end' : nav.anchor);
      return done;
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
    if (!this.ch?.paras || !this.ch.doc.defaultView) return; // 還在讀、或正在換到別章
    const count = 1 + this.settings.pages_stock;
    this.pages = this.cmp.on ? this.cmp.pages(count) : pagesFrom(this.renderer, this.ch.doc, this.ch.els, count);
    this.tell(now);
    this.update();
  }

  /** 目前頁的狀態。kind＝圓點顏色，ring＝光圈（沒有就不亮）。 */
  state() {
    const S = (kind, text, more) => ({ kind, text, ring: null, ...more });
    if (this.blocked) return S('idle', this.blocked);
    if (this.mode === 'original') return S('idle', tr`看原文`);
    if (!this.ch?.paras) return this.error ? S('bad', this.error) : S('idle', tr`正在讀這一章`);
    const page = this.pages[0], { kinds } = this, want = page.filter((i) => kinds.some((k) => this.wanted(i, k))), left = kinds.filter((k) => this.pending(k).length);
    const drill = (k) => mixed(this.levelOf(k)), zhOnly = kinds.every((k) => this.foreign(k) || drill(k)), done1 = kinds.every(drill) ? tr`已經換好` : zhOnly ? tr`已經翻好` : tr`已改寫`;
    if (!want.length) return S('idle', zhOnly ? tr`這一頁不用翻譯` : tr`這一頁不用改寫`);
    const gaps = want.reduce((n, i) => n + (this.gapsOf(i)), 0);
    if (!left.length) return gaps ? S('warn', done1, { gaps }) : S('ok', done1, { gaps });
    // 哪一種先好就先換哪一種，不用等另一種
    const go = left.filter((k) => this.waiting(k));
    if (go.length) return S('ok', tr`${go.map((k) => (this.foreign(k) || drill(k) ? nameOf(this.pack, this.levelOf(k)) : tr`改寫`)).join(tr`和`)}好了，點一下書頁就換`, { ring: 1, green: true, gaps });
    const lines = left.includes('simple') ? this.pending() : [], shown = lines.map((i) => this.shown.get(this.ch.els[i])).find(Boolean);
    const original = (this.readsOriginal && lines.some((i) => !this.shown.has(this.ch.els[i]))) || (this.mode === 'zh' && this.pending('zh').some((i) => !this.zh.has(this.ch.els[i])));
    if (this.error) return S('bad', this.error, { gaps, original });
    const e = this.engine;
    if (e.state !== 'ready') {
      const text = e.eta_s ? tr`${e.message}，約 ${this.about(e.eta_s)}` : e.message.replace(/[。.]$/, '');
      return S(e.state === 'error' ? 'bad' : 'idle', text, { gaps, original, engine: true });
    }
    const p = this.told && this.progress?.level === this.two[0] ? this.progress : null;
    if (p?.failed.length || p?.failed_zh.length) return S('warn', tr`這一頁有段落一直沒${this.foreign(p.failed.length ? 'simple' : 'zh') ? tr`翻譯` : tr`改寫`}成功`, { gaps, original, failed: { simple: p.failed, zh: p.failed_zh } });
    let total = 0, done = 0;
    for (const k of kinds) for (const i of page) {
      if (!this.wanted(i, k)) continue;
      const n = this.ch.paras[i].sentences.length;
      total += n;
      if (this.ready(i, k) || this.fine(i, k)) done += n;
    }
    const share = Math.max(done / total, p?.sentences ? p.done / p.sentences : 0);
    const eta = p?.eta_s ? tr`，約 ${this.about(p.eta_s)}` : '';
    const now = lines.length ? 'simple' : 'zh', code = this.levelOf(now), name = nameOf(this.pack, code);
    if (mixed(code) && (!mixed(code).base || page.every((i) => !this.wanted(i, now) || this.chapters.raw(this.ch.paras[i].key, mixed(code).base)))) return S('busy', tr`${name}，正在挑字${eta}`, { ring: share, gaps, original });
    if (this.foreign(now)) return S('busy', tr`${mixed(code) ? native : name}翻譯中${eta}`, { ring: share, gaps, original });
    if (now === 'zh') return S('busy', tr`${code} 改寫中${eta}`, { ring: share, gaps, original });
    const other = shown && !original && shown !== code ? tr`先顯示 ${translated(shown) ? nameOf(this.pack, shown) : shown}，` : '';
    return S('busy', tr`${other}${code} ${shown === code ? tr`重新` : ''}改寫中${eta}`, { ring: share, gaps, original });
  }
  about(s) { return s >= 90 ? tr`${Math.round(s / 60)} 分` : tr`${Math.max(1, Math.round(s))} 秒`; }
  /** 這一段在目前頁上有幾句是補的原文。 */
  /** 眼前讀的是原文代替的改寫：對照時原文本來就在旁邊的不算。 */
  get readsOriginal() { return !this.cmp.on || ![this.settings.compare_left, this.settings.compare_right].includes('original'); }
  gapsOf(i) {
    if (this.cmp.on) return this.cmp.gaps(i);
    const gaps = spansOf(this.ch.els[i])?.filter((s) => s.classList.contains('gr-gap')) ?? [];
    return gaps.length && pagesFrom(this.renderer, this.ch.doc, gaps, 1)[0].length;
  }

  update() {
    for (const d of [this.ch?.doc, this.cmp.on && this.cmp.doc]) d?.documentElement?.toggleAttribute('data-gr-bare', !this.settings.mix_line);
    const s = this.state();
    if (s.green && !this.green) this.greenAt = performance.now();
    this.green = !!s.green;
    const why = s.engine || s.kind === 'bad' ? s.text.replace(/，約.*$/, '') : '', ready = (k) => this.cmp.on && this.ch?.paras && this.waiting(k);
    const drill = (k) => mixed(this.levelOf(k)), says = (k) => (drill(k) ? (ready(k) ? tr`${nameOf(this.pack, this.levelOf(k))}好了，點一下就換` : why || tr`${nameOf(this.pack, this.levelOf(k))}，正在挑字${''}`) : this.foreign(k) ? (ready(k) ? tr`${tongueOf(this.pack, this.levelOf(k))}好了，點一下就換` : why || tr`翻譯中`) : ready(k) ? tr`改寫好了，點一下就換` : why || tr`改寫中`);
    this.cmp.status({ simple: says('simple'), zh: says('zh') });
    this.onState({ ...s, pack: this.pack, level: this.level, two: this.two, main: this.main, codes: this.codes, mode: this.mode, kinds: this.kinds, left: this.settings.compare_left, right: this.settings.compare_right, narrow: this.narrow, blocked: this.blocked, engineState: this.engine, ahead: this.told && this.mode !== 'original' ? this.progress?.ahead ?? null : null });
  }

  trouble(e) {
    if (this.leaving) return; // 換頁時送到一半的請求會被瀏覽器切斷
    console.error('[gr]', e);
    this.error = e.code ? e.message : tr`跟小程式連不上`;
    this.update();
  }

  // ---- 告訴小程式接下來要改哪些 ----
  tell(now) {
    if (this.blocked || this.mode === 'original') return;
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
    const body = { client: this.client, book_id: this.bookId, title: this.title, level: this.two[0], ...(this.two[1] && { other: this.two[1] }), show: this.kinds, before: before.slice(-BEFORE_CHARS), paras, pages };
    const text = JSON.stringify(body);
    if (text === this.sent && !now) return;
    this.sent = text;
    this.told = false;
    api('PUT', '/api/rewrite/plan', { ...body, now }).then(({ progress, engine }) => {
      if (this.sent !== text) return;
      Object.assign(this, { progress, engine, told: true, error: this.cut ? this.error : '' }); // 斷線前送的，回應可能比斷線晚到：重新連上才算好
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
    let first = true;
    live((e) => {
      this.onEvent?.(e);
      if (e.type === 'hello') {
        this.engine = e.engine;
        this.error = '';
        this.cut = false;
        if (!first) this.catchUp();
        first = false;
      } else if (e.type === 'engine') {
        this.engine = e;
      } else if (e.type === 'progress') {
        if (e.level) this.progress = e;
      } else if (e.type === 'para') {
        this.chapters.put(e.key, e.level, e.out);
        this.onMade?.();
        this.heard(e.key, e.level);
        this.restSoon(false);
      } else if (e.type === 'remade') {
        this.remade(e).catch((x) => this.trouble(x));
        return;
      } else if (e.type === 'renamed') {
        if (this.two.some((x) => aim(x)[0] === e.level)) this.reword(e.keys, e.level).catch((x) => this.trouble(x));
        return;
      } else return;
      this.update();
    }, (text) => this.say(text), `/api/events?client=${this.client}`, () => { this.cut = true; this.error = tr`跟小程式的連線斷了，重新連線中`; this.update(); });
    setInterval(() => {
      if (this.engine.eta_s > 1) { this.engine.eta_s--; this.update(); }
    }, 1000);
  }

  /** 存檔裡這一段換了：畫面上用到它的每一份都要看（練單字換在翻譯上，翻譯重做它也跟著變）。 */
  heard(key, level) {
    for (const code of this.two) if (code && (code === level || mixed(code)?.base === level)) { const out = this.chapters.get(key, code); if (out) this.renew({ key, level: code, out }); }
  }
  /** 已經在畫面上的段落又做了一份（改了提示詞、選了重做）：跟〔重新改寫〕一樣，點一下或翻頁才換。 */
  renew({ key, level, out }) {
    const kind = ['simple', 'zh'][this.two.indexOf(level)], text = JSON.stringify(out), [stale, shown] = kind === 'zh' ? [this.zhStale, this.zhCode] : [this.stale, this.shown];
    if (!kind) return;
    this.ch?.paras?.forEach((p, i) => {
      const el = this.ch.els[i], now = p.key === key && this.outOf(i, kind);
      if (now && shown.get(el) === level && JSON.stringify(now) !== text) stale.add(el);
    });
  }

  /** 改了譯名，翻好的已經換掉了：那是使用者自己要的，眼前這一頁直接換，不用再點一下。 */
  async reword(keys, tag) {
    const { ch } = this;
    let any = false;
    for (const [n, code] of this.two.entries()) { // 同一種語言的每一級都換了
      const mine = new Set(aim(code)[0] === tag ? keys.filter((k) => this.chapters.get(k, code)) : []);
      if (!mine.size) continue;
      const { paras } = await api('POST', '/api/rewrite/get', { keys: [...mine], level: mixed(code)?.base ?? code, book_id: this.bookId });
      for (const k of mine) if (paras[k]) this.chapters.put(k, mixed(code)?.base ?? code, paras[k].out);
      if (this.ch !== ch || !ch?.paras) return;
      const [shown, stale] = n ? [this.zhCode, this.zhStale] : [this.shown, this.stale];
      ch.paras.forEach((p, i) => { if (mine.has(p.key) && shown.has(ch.els[i])) stale.add(ch.els[i]); });
      any = true;
    }
    if (!any) return;
    if (this.swap()) this.refresh();
  }

  /** 該看哪一份變了（換成大家共用、刪掉或復原自己的那一份）：跟重做好一樣，點一下或翻頁才換。 */
  async remade({ keys, level }) {
    const asked = this.chapters.asked.get(level), mine = keys.filter((k) => asked?.has(k));
    if (!mine.length) return;
    const { paras } = await api('POST', '/api/rewrite/get', { keys: mine, level, book_id: this.bookId });
    for (const key of mine) {
      const out = paras[key]?.out;
      if (!out) { this.chapters.drop(key, level); continue; }
      this.chapters.put(key, level, out);
      this.heard(key, level);
    }
    this.onMade?.();
    this.restSoon(false);
    this.update();
  }

  /** 斷線又連上：中間改寫好的沒收到，小程式也可能重開過、不知道我們在哪。 */
  catchUp() {
    this.chapters.forget();
    this.sent = '';
    const { ch } = this;
    if (ch?.paras) this.chapters.fetchAll(ch, this.levels).then(() => { if (this.ch === ch) this.refresh(true); }).catch((e) => this.trouble(e));
  }

  // ---- 使用者的動作 ----
  /** 換難度：-1 更簡單、1 更難。 */
  step(d) {
    const { main } = this;
    if (!main) return false; // 眼前沒有分級的東西，換難度看不出變化
    const code = this.levelOf(main), all = stepsOf(this.pack, code);
    this.setCode(main, all[all.indexOf(code) + d]);
  }
  /** 〔−〕〔＋〕換的是哪一份：先看第 1 份，再看第 2 份；難度自動的沒有級數可以換。 */
  get main() { return ['simple', 'zh'].find((k) => this.kinds.includes(k) && stepsOf(this.pack, this.levelOf(k)).length > 0); }
  /** 改寫的難度。看的是兩種翻譯時只記著，換回改寫才用。 */
  setLevel(lv) {
    if (!lv || this.blocked || !this.pack.levels.includes(lv)) return;
    if (rewritten(this.two[0])) { this.setCode('simple', lv); return; }
    this.level = lv;
    this.record();
    this.update();
  }
  /** 這本書要存的，停手了才一起送。 */
  save(what) {
    Object.assign(this.unsaved ??= {}, what);
    clearTimeout(this.levelTimer);
    this.levelTimer = setTimeout(() => this.settle().catch((e) => this.trouble(e)), LEVEL_WAIT_MS);
  }
  /** 第 1 份或第 2 份換成別的語言、別的難度。只影響這一本，所以存在書上（通用設定那一層不動）。 */
  setCode(kind, code) {
    if (!code || this.blocked || code === this.levelOf(kind)) return;
    const n = kind === 'zh' ? 1 : 0, tongue = localeOf(this.pack, code) !== localeOf(this.pack, this.two[n]), [shown, stale] = n ? [this.zhCode, this.zhStale] : [this.shown, this.stale], { settings: s } = this;
    if (this.mode === 'compare') {
      const side = [s.compare_left, s.compare_right].indexOf(kind), now = { level: this.level, two: this.face, sides: [s.compare_left, s.compare_right], alone: this.solo };
      if (side < 0) this.face = this.face.map((x, i) => (i === n ? code : x));
      else ({ level: this.level, two: this.face, alone: this.solo } = changeOf(now, side + 1, code, true));
    } else ({ level: this.level, two: this.face, alone: this.solo } = changeOf({ level: this.level, two: this.face, sides: [s.compare_left, s.compare_right], alone: this.solo }, 0, code, true));
    this.two = this.placed();
    this.told = false;
    if (tongue) this.clear(kind);
    // 翻回去的頁可以留著舊的難度，但從這一頁開始都要新的
    else if (this.ch?.paras) for (let i = this.pages[0][0] ?? 0; i < this.ch.els.length; i++) if (shown.get(this.ch.els[i]) !== code) stale.add(this.ch.els[i]);
    this.update();
    this.record();
  }
  /** 這本用什麼打開，全部寫清楚。 */
  record() { const s = this.settings; this.save(keepOf({ level: this.level, two: this.face, sides: [s.compare_left, s.compare_right], alone: this.solo })); }
  /** 停手了才存：存了背景處理會跟著換，連按時中間那幾級不能每級都換一次。還沒停手就離開這一頁，離開時存。 */
  keepLevel() {
    const what = this.unsaved;
    if (!what) return;
    this.unsaved = null;
    api('PUT', `/api/books/${this.bookId}/state`, what).catch((e) => console.error('[gr] 難度沒有存到', e));
  }

  async settle() {
    const { two, ch, main = 'simple' } = this, level = this.levelOf(main);
    this.keepLevel();
    if (!ch?.paras) return;
    const key = ch.paras[this.pages[0][0]]?.key;
    if (key) api('POST', '/api/feedback', { kind: 'level', level, key, book_id: this.bookId }).catch((e) => this.leaving || console.error('[gr]', e)); // 換頁時送到一半會被切斷，不是出錯
    await this.chapters.fetchAll(ch, this.levels);
    if (this.two !== two || this.ch !== ch) return;
    // 使用者自己要換的，整頁都有存檔就直接換，不用再點
    if (this.kinds.some((k) => this.waiting(k))) this.replace(null);
    this.refresh(true);
    this.chapters.ahead(ch.index + 1, this.levels).then(() => this.soon()).catch(() => {});
  }

  /** 設定面板改了數值（已經合法）：馬上照新的做。存檔由面板負責。 */
  tune(changes) {
    Object.assign(this.settings, changes);
    const is = (...names) => names.some((n) => n in changes);
    if (is('compare_ratio', 'compare_gap', 'compare_margin', 'compare_edge', 'compare_dim')) this.cmp.again();
    if (is('mix_ratio')) this.remix();
    this.retell?.(changes);
    if (is('pages_stock')) this.refresh(); // 要告訴小程式的頁數變了
    else if (is('redo_on_back', 'mix_line')) this.update();
  }

  /** 練單字的比例變了：不用問模型，眼前這一頁馬上換。 */
  remix() {
    this.chapters.ratio = this.settings.mix_ratio;
    if (!this.ch?.paras) return;
    this.two.forEach((code, n) => {
      if (!mixed(code)) return;
      const kind = n ? 'zh' : 'simple', [has, stale] = n ? [this.zhCode, this.zhStale] : [this.shown, this.stale];
      this.ch.paras.forEach((p, i) => { const el = this.ch.els[i]; if (has.get(el) === code && this.outOf(i, kind) !== this.chapters.get(p.key, code)) stale.add(el); });
    });
    if (this.swap()) this.refresh();
  }

  /** 簡繁換一種。書的內文要在排版之前換，所以中文書重新打開；別種語言的書只有翻譯會變，當場換。 */
  async setScript(choice) {
    this.settings.script = choice;
    await api('PUT', '/api/settings', { script: choice });
    if (!foreign()) { location.reload(); return; }
    await useScript(choice, this.tag);
    if (this.cmp.on) { this.cmp.again(true); return; }
    const list = (this.ch?.els ?? []).flatMap((p, i) => (this.zh.has(p) ? [{ p, sentences: this.ch.paras[i].sentences, out: this.zh.get(p), lang: this.langOf('zh') }] : []));
    if (list.length) change(list, this.pageStart());
    this.mod.restyle();
  }

  /** 這本是看改寫還是看原文，記在書上：書架用它決定下次怎麼打開（enter()）。只看中文時兩種都不是。 */
  keepView() {
    const s = this.settings, seen = this.want === 'compare' ? [s.compare_left, s.compare_right] : [this.want === 'rewrite' ? 'simple' : this.want];
    api('PUT', `/api/books/${this.bookId}/state`, { view: seen.includes('simple') ? 'rewrite' : seen.includes('original') ? 'original' : null }).catch((e) => console.error('[gr] 沒有存到', e));
  }
  /** 換成對照，或單頁的某一種（rewrite 第 1 份、zh 第 2 份、original）。單頁看什麼只記在這本；這台裝置記的只有用單頁還是對照。
      show＝這本書實際要看的，跟使用者選的（mode）不同時才給：原文夠簡單的書。 */
  setMode(mode, show = mode) {
    if (show === this.want) return;
    const { was } = this.settings, now = mode === 'compare' ? { mode, single: was.mode === 'compare' ? was.single : was.mode } : { mode: was.mode === 'compare' ? was.single : was.mode, single: was.single };
    if (mode !== 'compare' && mode !== this.other) { this.solo = mode === 'original' ? mode : this.face[mode === 'zh' ? 1 : 0]; if (rewritten(this.solo)) this.level = this.solo; this.record(); }
    this.want = this.settings.mode = show;
    // single 是以前共用的「單頁看哪一種」，還沒有自己選過的語言照它，所以留著原本的值
    if (now.mode !== was.mode || now.single !== was.single) api('PUT', '/api/settings', { mode: now.mode, ...(now.single !== was.single && { single: now.single }) }).catch((e) => console.error('[gr] 沒有存到', e));
    this.settings.was = now;
    this.keepView();
    this.fit();
  }
  toggleCompare() {
    if (this.want === 'compare') this.setMode(this.other, this.alone);
    else if (!this.narrow && !this.blocked) this.setMode('compare');
  }

  /** 換成現在該用的那一種：使用者選了別的、或是視窗變得放不下對照。 */
  fit() {
    const mode = this.fitting(), was = this.mode;
    if (mode === was) { this.update(); return; }
    const compared = this.cmp.on, at = compared ? this.cmp.leaveAt() : this.pageStart();
    const { two } = this;
    this.mode = mode;
    this.two = this.placed();
    this.onMove?.();
    const list = compared ? [] : (this.ch?.els ?? []).filter((p) => this.shown.has(p) || this.zh.has(p));
    this.shown = new WeakMap();
    this.stale = new WeakSet();
    this.zh = new WeakMap();
    this.zhCode = new WeakMap();
    this.zhStale = new WeakSet();
    // 對照時下面那本書是原文；離開對照時書還停在進來的地方，所以一定要重新對位
    if (compared) this.cmp.close();
    if (mode !== 'compare') this.dress();
    const back = list.map((p) => ({ p, out: null })), put = mode === 'compare' ? [] : this.take();
    if (mode === 'compare') {
      const r = this.renderer.getVisibleRange();
      if (back.length) change(back, at);
      this.dress(); // 對照抄的是下面那本書的樣式，要先換好
      this.cmp.open(at ? this.view.resolveCFI(at).anchor : r);
    } else if (at && (compared || back.length || put.length)) change([...back, ...put], at);
    this.refresh(true);
    this.load(two.join() !== this.two.join());
  }

  /** 單頁與對照的排版各記各的，換過去時套用那一組；兩組一樣就不用重排。 */
  dress() {
    const { settings } = window.__cwfm, was = type.view, now = this.mode === 'compare' ? 'compare' : 'single', of = (v) => JSON.stringify(type.here.map((l) => type.of(settings, l, v)));
    type.view = now;
    if (was !== now && of(was) !== of(now)) this.mod.restyle();
  }

  /** 多了一種要顯示的（中文）：先跟小程式拿以前翻好的。 */
  load(fresh = false) {
    const { ch, levels } = this;
    if (!ch?.paras || !fresh && !this.kinds.includes('zh') && !this.foreign('simple')) return;
    this.chapters.fetchAll(ch, levels).then(async () => {
      if (this.ch !== ch) return;
      if (this.swap()) this.refresh();
      await this.chapters.ahead(ch.index + 1, levels);
      this.soon();
    }).catch((e) => this.trouble(e));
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
    if (this.cmp.on) {
      // 原文就在旁邊，頁首不動；點到的那句被擠到下一頁才跟過去
      this.onMove?.();
      if (!this.swap() || !hit) return;
      if (!this.cmp.find2(hit).length) this.cmp.show(this.cmp.pointOf(hit), 'page');
      this.mark(hit);
      return;
    }
    if (hit && this.fine(hit.i, this.kinds[0])) hit = null; // 點到的那段本來就是改寫，不用移動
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
  simpler({ i, n }) { return this.chapters.get(this.ch.paras[i].key, this.two.find(rewritten) ?? this.level)?.[n] ?? ''; }

  inCompare(node) { return this.cmp.on && node?.ownerDocument === this.cmp.doc; }
  /** 書裡的一點是哪一段第幾句。 */
  sentenceOf(node, offset) {
    if (this.inCompare(node)) return this.cmp.hit(node);
    const e = node?.nodeType === 1 ? node : node?.parentElement;
    const i = this.ch?.paras ? this.ch.els.findIndex((p) => p.contains(e)) : -1;
    if (i < 0) return null;
    const s = e.closest('gr-s');
    const n = s ? spansOf(this.ch.els[i]).indexOf(s) : e.closest('gr-p') ? 0 : sentenceAt(this.ch.paras[i].sentences, offsetIn(this.ch.els[i], node, offset));
    return n < 0 ? null : { i, n };
  }
  /** 單頁時，這一句在畫面上的範圍（換成改寫的或原文）。 */
  rangeOf({ i, n }) {
    const p = this.ch.els[i], span = spansOf(p)?.[n], r = p.ownerDocument.createRange();
    if (span) { r.selectNodeContents(span); return r; }
    const [a, b] = this.ch.paras[i].sentences[n], from = pointAt(p, a), to = pointAt(p, b, true);
    r.setStart(from.node, from.offset);
    r.setEnd(to.node, to.offset);
    return r;
  }
  sentenceUnder({ target, clientX: x, clientY: y }) {
    const { doc } = this.ch;
    if (this.inCompare(target)) return this.cmp.hit(target);
    if (target.ownerDocument !== doc || !this.ch.els.some((p) => p.contains(target))) return null; // 點在空白或標題
    const c = doc.caretPositionFromPoint?.(x, y), r = c ? null : doc.caretRangeFromPoint?.(x, y);
    return c ? this.sentenceOf(c.offsetNode, c.offset) : r ? this.sentenceOf(r.startContainer, r.startOffset) : null;
  }
  sentenceAtStart() {
    const r = this.renderer.getVisibleRange();
    return r ? this.sentenceOf(r.startContainer, r.startOffset) : null;
  }

  mark({ i, n }) {
    const one = spansOf(this.ch.els[i])?.[n], all = this.cmp.on ? this.cmp.find2({ i, n }).map((x) => x.el) : one ? [one] : [], keep = this.settings.mark_seconds * 1000;
    if (!keep) return;
    const mine = this.cmp.marked = this.cmp.on ? { i, n } : null; // 對照重新排過也還在
    const now = () => (mine ? (this.cmp.marked === mine ? this.cmp.find2(mine).map((x) => x.el) : []) : all);
    for (const s of all) s.classList.add('gr-mark');
    setTimeout(() => { for (const s of now()) s.classList.add('gr-fade'); }, keep);
    setTimeout(() => { for (const s of now()) s.classList.remove('gr-mark', 'gr-fade'); if (mine && this.cmp.marked === mine) this.cmp.marked = null; }, keep + 700);
  }

  /** 重新做這一頁顯示的（改寫、中文）；which＝{ simple: [段落…], zh: [段落…] } 就只做那幾段（重試）。 */
  async redo(which, reason = 'redo') {
    const { ch } = this;
    if (!ch?.paras) return;
    const page = (k) => [...new Set(this.pages[0].filter((i) => this.wanted(i, k)).map((i) => ch.paras[i].key))];
    const jobs = this.kinds.map((kind) => [kind, which ? which[kind] ?? [] : page(kind)]); // 先記下來：等第一種回應時可能已經翻頁
    for (const [kind, keys] of jobs) if (keys.length) await this.redoOne(ch, kind, keys, reason);
  }
  async redoOne(ch, kind, mine, reason) {
    const level = this.levelOf(kind), [shown, stale] = kind === 'zh' ? [this.zh, this.zhStale] : [this.shown, this.stale];
    // 先丟掉舊的再送：新的可能比這個回應先到
    const old = mine.map((k) => [k, this.chapters.raw(k, level)]);
    for (const k of mine) this.chapters.drop(k, level);
    try {
      await api('POST', '/api/rewrite/redo', { keys: mine, level, kind: reason, book_id: this.bookId });
      if (this.ch !== ch) return;
      ch.paras.forEach((p, i) => { if (mine.includes(p.key) && shown.has(ch.els[i])) stale.add(ch.els[i]); });
      this.refresh(true);
    } catch (e) {
      for (const [k, out] of old) if (out && !this.chapters.raw(k, level)) this.chapters.put(k, level, out);
      this.trouble(e);
    }
  }
  /** 這一頁有漏句的段落，分改寫與中文。 */
  gapKeys() {
    const keys = (k) => this.pages[0].filter((i) => (this.cmp.on ? this.cmp.gaps(i, k) : k === 'simple' && this.gapsOf(i))).map((i) => this.ch.paras[i].key);
    return { simple: keys('simple'), zh: keys('zh') };
  }
  keyOf(node) {
    if (this.inCompare(node)) return this.ch.paras[this.cmp.hit(node)?.i]?.key;
    return this.ch?.paras[this.ch.els.findIndex((p) => p.contains(node))]?.key;
  }

  /** 換成別種語言：舊的留在畫面上會跟選的對不起來，先拿掉。 */
  clear(kind) {
    const [shown, stale, made] = kind === 'zh' ? [this.zhCode, this.zhStale, this.zh] : [this.shown, this.stale, this.outs], old = (this.ch?.els ?? []).filter((p) => shown.has(p));
    for (const p of old) for (const m of [shown, stale, made]) m.delete(p);
    this.tongues();
    if (this.cmp.on) this.cmp.again(); else if (old.length && this.kinds.includes(kind)) change(old.map((p) => ({ p, out: null })), this.pageStart());
  }
  /** 畫面上的翻譯要用哪幾組排版：字型要先拿到。 */
  tongues() {
    const more = ['simple', 'zh'].filter((k) => this.levelOf(k) && this.foreign(k)).map((k) => type.groupOf(this.langOf(k)));
    const fresh = more.some((g) => !type.here.includes(g));
    type.more = more;
    if (fresh) this.mod.restyle();
  }

  /** 第 i 頁（0 左、1 右）直接選要放什麼：'original' 或一份的代碼。都只記在這本。 */
  setPage(i, code) {
    const { level, two, sides, alone } = changeOf({ level: this.level, two: this.face, sides: [this.settings.compare_left, this.settings.compare_right], alone: this.solo }, i + 1, code, true), n = two.findIndex((x, k) => x !== this.face[k]);
    if (n >= 0 && this.mode === 'compare') this.setCode(n ? 'zh' : 'simple', two[n]);
    this.level = level;
    this.solo = alone;
    this.face = two;
    this.two = this.placed();
    this.record();
    if (sides[0] !== this.settings.compare_left || sides[1] !== this.settings.compare_right) this.setSides(...sides);
  }
  /** 單頁看哪一份。只記在這本，對照的左右兩頁不動。 */
  setAlone(code) {
    const kind = code === 'original' ? code : this.slotOf(code) ? 'zh' : 'rewrite';
    if (kind === this.want && code !== 'original') { this.setCode(kind === 'zh' ? 'zh' : 'simple', code); return; }
    ({ level: this.level, two: this.face, alone: this.solo } = changeOf({ level: this.level, two: this.face, sides: [this.settings.compare_left, this.settings.compare_right], alone: this.solo }, 0, code));
    this.record();
    this.setMode(this.other);
  }
  /** 單頁、左頁、右頁現在各是哪一份。 */
  get three() { return { level: this.level, two: this.face, sides: [this.settings.compare_left, this.settings.compare_right], alone: this.solo }; }
  /** 設定面板的三列（two.js 的 threePick）：各改各的；改的是現在沒在看的那一頁，畫面不動。 */
  setThree({ level, two, sides, alone }) {
    if (this.blocked) return;
    const old = this.two, [a, b] = this.three.sides, turned = sides[0] !== a || sides[1] !== b;
    Object.assign(this, { level, face: two, solo: alone });
    this.two = this.placed();
    for (const [n, kind, codes, late] of [[0, 'simple', this.shown, this.stale], [1, 'zh', this.zhCode, this.zhStale]]) {
      const code = this.two[n];
      if (code === old[n]) continue;
      this.told = false;
      if (!code || !old[n] || localeOf(this.pack, code) !== localeOf(this.pack, old[n])) this.clear(kind);
      else for (const p of (this.ch?.els ?? []).slice(this.pages[0][0] ?? 0)) if (codes.get(p) !== code) late.add(p);
    }
    if (turned) this.setSides(...sides); else { this.update(); this.record(); }
    if (this.want === 'compare') this.fit(); else this.setMode(this.other);
  }
  /** 每一頁現在是哪一份（單頁只有一個）；'original'＝原文。 */
  get codes() { return this.mode === 'compare' ? seen({ two: this.two, sides: [this.settings.compare_left, this.settings.compare_right] }) : [this.mode === 'original' ? 'original' : this.two[this.mode === 'zh' ? 1 : 0]]; }
  /** 對照左右對調。 */
  flip() { this.setSides(this.settings.compare_right, this.settings.compare_left); }
  /** 左邊或右邊改放別的；跟另一邊一樣時，兩邊就對調。 */
  setSide(side, what) {
    this.setSides(...putSide([this.settings.compare_left, this.settings.compare_right], side, what));
  }
  setSides(a, b) {
    const now = { compare_left: a, compare_right: b }, was = this.kinds.join();
    Object.assign(this.settings, now);
    this.record();
    this.keepView();
    this.onMove?.();
    if (this.cmp.on) this.take(); // 使用者自己要換的，已經好的就直接放上去
    this.cmp.again();
    if (this.kinds.join() !== was) { this.refresh(true); this.load(); }
    this.update();
  }

  async restartEngine() {
    try { this.engine = await api('POST', '/api/engine/start', {}); this.error = ''; this.refresh(true); } catch (e) { this.trouble(e); }
  }
}
