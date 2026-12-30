// 最下面的進度：把閱讀器的那一條換成一把刻度尺，刻度寫頁數；最右邊寫百分比與「第幾頁/共幾頁」。
// EPUB 沒有固定的頁數：看過的章節用真的頁數，還沒看過的先照它的檔案大小、每一頁大約放多少估，
// 停下來時在背景一章一章排過（measure.js），全部排完一次換成真的。字型、大小、視窗、單頁對照一變就全部重來。
import { tr } from '/ui/text.js';
import { el, ruler } from '/ui/gr-ui.js';
import { DENSE_SCRIPT, type } from './type.js';

const SLIPS_MAX = 3;
const ENOUGH_PAGES = 3;    // 這麼多頁以上的章節才拿來推別章：書名頁、版權頁大半是空的
const FULL = 0.8;          // 一頁通常只放到這麼滿
const BYTES = { west: 2.2, east: 3 }; // 一個字高的正方形裡大約幾個位元組（英文一個字母約半格寬；中文一個字三個位元組）
const REST_MS = 1200;      // 停下來這麼久才在背景算
const MADE_MS = 3000;      // 又做好一段改寫：等這麼久沒有新的，才重算那一章
const EDGE = 1e-6;         // 換算成書的幾分之幾時，離章節的交界遠一點點
const sum = (list) => list.reduce((a, b) => a + b, 0);
const wait = (ms) => new Promise((r) => { setTimeout(r, ms); });

class Counter {
  constructor() {
    this.nodes = []; // 跟著深淺色換的
    this.view = this.flow = null;
    this.moved = 0;
    this.reset('');
  }

  /** 閱讀器做好底部那一排時呼叫。 */
  dress({ prev, room, slider, next, label }) {
    const bar = this.bar = el('div', 'gr gr-ruler'), at = el('div', 'gr-ruler-at'), pick = this.slider = document.createElement('input');
    this.pages = el('span');
    prev.before(bar);
    for (const b of [prev, next]) b.classList.add('gr-ruler-turn');
    room.classList.add('gr-ruler-room'); // 原本的名稱要留著：閱讀器的滾輪會看它的範圍
    bar.append(prev, room, next, at);
    at.append(label, this.pages);
    // 閱讀器的滑桿照檔案大小走，跟頁數對不齊：藏起來，自己放一支照頁數的，拖完再換算給它
    this.inner = slider;
    slider.hidden = true;
    Object.assign(pick, { type: 'range', min: 1, max: 1, step: 1, value: 1 });
    pick.setAttribute('aria-label', tr`第幾頁`);
    room.append(pick);
    this.draw = ruler(bar, room, pick);
    const pass = (kind) => { slider.value = String(this.fractionOf(+pick.value)); slider.dispatchEvent(new Event(kind)); };
    pick.addEventListener('input', () => { this.dragging = true; pass('input'); this.write(+pick.value, this.total, this.about); });
    pick.addEventListener('change', () => { this.dragging = false; pass('change'); });
    this.nodes = [bar];
    bar.classList.toggle('gr-dark', document.documentElement.dataset.cwfmScheme === 'dark');
  }
  /** 改寫接上之後才知道是單頁還是對照，在那之前不寫頁數，免得先寫一個馬上又換掉。 */
  connect(flow, measurer) { // measurer 由 read.js 給：這裡直接載入 measure.js 會繞成一圈
    this.flow = flow;
    this.measurer = measurer;
    flow.onMade = () => { if (!this.loose.size) return; clearTimeout(this.madeTimer); this.madeTimer = setTimeout(() => this.again(), MADE_MS); };
    this.show();
  }

  /** known＝每一章幾頁（真的），loose＝排過但改寫還沒做完、之後還會變的，spots＝對照每一頁從第幾個字開始，ready＝全部排過了。 */
  reset(key) { Object.assign(this, { key, known: new Map(), loose: new Set(), spots: new Map(), ready: false, turned: null, exact: null, seen: [0, 0], run: (this.run ?? 0) + 1 }); }

  /** 每一章多大（位元組），跟閱讀器算百分比用的一樣。 */
  get sizes() { return this.view.book.sections.map((s) => (s.linear !== 'no' && s.size > 0 ? s.size : 0)); }

  /** 每一章幾頁：看過的是真的，沒看過的用估的。 */
  counts() {
    const { sizes, known } = this, good = [...known].filter(([i, n]) => n >= ENOUGH_PAGES && sizes[i]);
    const per = good.length ? sum(good.map(([i]) => sizes[i])) / sum(good.map(([, n]) => n)) : this.guess();
    return sizes.map((size, i) => (size ? known.get(i) ?? (this.fixed ? 1 : Math.max(1, Math.round(size / per))) : 0));
  }
  /** 固定版面的書：一章就是一頁，不用排。 */
  get fixed() { return this.view.book.rendition?.layout === 'pre-paginated'; }
  /** 還沒看過夠長的章節：照版面大小與字級估一頁幾個位元組。 */
  guess() {
    const { renderer } = this.view, o = renderer.getBoundingClientRect(), { fontSize, lineSpacing } = type.of(window.__cwfm.settings, type.book), px = 16 * fontSize / 100;
    let wide = o.width / 2 - this.flow.settings.compare_margin, high = o.height;
    if (!this.flow.cmp.on) { // 真的放字的那一塊：幾欄、一欄多寬問排版的結果，留白不算
      const root = renderer.getContents()[0].doc.documentElement, css = getComputedStyle(root), column = parseFloat(css.columnWidth);
      wide = column ? column * Math.max(1, Math.round(renderer.size / (column + (parseFloat(css.columnGap) || 0)))) : root.clientWidth;
      if (column) high = root.clientHeight || high;
    }
    return Math.max(200, wide * high / (px * px * lineSpacing) * BYTES[DENSE_SCRIPT.test(type.book) ? 'east' : 'west'] * FULL);
  }

  /** 這一章的第幾頁、一共幾頁。 */
  here(index) {
    const { cmp } = this.flow, { renderer: r } = this.view;
    if (cmp.on) return cmp.at && cmp.start && this.turn(index, cmp.at);
    if (r.scrolled) {
      const all = Math.max(1, Math.ceil(r.viewSize / r.size - 0.05));
      return { now: r.end >= r.viewSize - 2 ? all : Math.min(all, Math.floor(r.start / r.size + 0.5) + 1), all };
    }
    if (!(r.pages > 2)) return { now: 1, all: 1 }; // 固定版面：一章就是一頁
    const all = r.pages - 2; // 前後各有一頁空白
    return { now: Math.min(all, Math.max(1, r.page)), all };
  }
  /** 對照自己排頁，不會先把整章排完：跳過去的用估的，之後翻一頁就是一頁。 */
  turn(index, at) {
    const old = this.turned;
    if (old?.at === at) return old;
    const mine = old?.index === index ? old : null, long = at.end - at.start, spots = this.spots.get(index);
    if (spots) { // 整章都排過了：看這一頁的開頭落在哪一頁。跳到中間時頁界會跟從頭排的差一點，所以翻頁時照上一頁加減
      const all = spots.starts.length, scale = spots.words / at.all, found = Math.max(1, spots.starts.filter((x) => x <= at.start * scale + 0.5).length);
      // 只有一張圖的頁沒有字，開頭跟下一頁一樣，所以也看結尾；原地重排（anchor）還是同一頁
      const next = !mine || at.reason === 'navigation' ? found : at.reason === 'page' ? mine.now + Math.sign(at.start - mine.at.start || at.end - mine.at.end) : mine.now;
      const now = !at.start ? 1 : at.last ? all : Math.max(Math.min(2, all), Math.min(all, Math.abs(next - found) <= 1 ? next : found));
      return (this.turned = { index, at, now, all });
    }
    if (!at.last && at.start !== mine?.at.start) this.seen = [this.seen[0] + long, this.seen[1] + 1];
    const per = this.seen[1] ? this.seen[0] / this.seen[1] : Math.max(long, at.all / this.counts()[index] || 1);
    let now;
    if (!at.start) now = 1;
    else if (mine && at.reason !== 'navigation') now = Math.max(2, mine.now + Math.sign(at.start - mine.at.start));
    else now = at.last && this.exact === index ? this.known.get(index) : Math.max(2, Math.round(at.start / per) + 1);
    if (at.last) this.exact = index;
    const all = at.last ? now : this.exact === index && now < this.known.get(index) ? this.known.get(index) : now + Math.max(1, Math.round((at.all - at.end) / per));
    return (this.turned = { index, at, now, all });
  }

  /** 位置或排版變了（閱讀器每次更新百分比時呼叫）。 */
  show() {
    const { view, flow } = this, index = view?.lastLocation?.section?.current;
    if (!flow || index === undefined) return;
    this.moved = performance.now();
    const o = view.renderer.getBoundingClientRect(), s = flow.settings,
      key = JSON.stringify([flow.mode, flow.kinds, flow.two, o.width, o.height, s.compare_ratio, s.compare_gap, s.compare_margin, s.compare_edge, window.__cwfm.settings]);
    if (key !== this.key) this.reset(key);
    const at = this.here(index);
    if (!at) return;
    this.known.set(index, at.all);
    const all = this.counts();
    if (!this.dragging) this.write(sum(all.slice(0, index)) + at.now, sum(all), !this.fixed && !(this.ready && !this.loose.size));
    this.again();
  }

  // ---- 背景把沒看過的章節排過 ----
  /** 還有沒排過的，或改寫後來做完的，就開始做；已經在做就不用再叫。 */
  again() {
    if (this.busy || !this.flow || this.fixed || this.off) return;
    if (this.ready && ![...this.loose].some((i) => this.done(i))) return;
    this.busy = true;
    this.work().catch((e) => { this.off = true; console.error('[gr] 背景算頁數停了，總頁數用估的', e); }).finally(() => { this.busy = false; if (!this.off && this.worked !== this.run) this.again(); });
  }
  done(i) { return this.measurer.complete(this.flow.chapters.split.get(i)); }

  async work() {
    const { run } = this, { sizes, measurer, flow } = this, got = new Map();
    let slips = 0;
    const stop = () => run !== this.run, still = async () => { do await wait(Math.max(50, this.moved + REST_MS - performance.now())); while (!stop() && (performance.now() - this.moved < REST_MS || this.dragging || !flow.ch?.doc.defaultView)); await measurer.idle(); };
    await still();
    const here = this.view.lastLocation.section.current, near = (i) => (i >= here ? i - here : sizes.length + here - i);
    const list = sizes.map((_, i) => i).filter((i) => sizes[i] && (this.ready ? this.loose.has(i) && this.done(i) : true)).sort((a, b) => near(a) - near(b));
    for (const i of list) {
      if (stop()) break;
      let one = null;
      // 讀到一半閱讀器剛好把那一章收掉、或正在換書，會讀不到：晚一點再試，連續好幾次都不行才真的停
      try { one = await measurer.chapter(i, stop); slips = 0; } catch (e) { slips += 1; if (slips > SLIPS_MAX) throw e; }
      if (!one) { if (stop()) break; await still(); list.push(i); continue; } // 剛好在換章，等一下再排
      if (i === flow.ch.index && !this.agrees(one)) { this.off = true; return; }
      got.set(i, one);
      await still();
    }
    this.worked = run;
    if (stop()) return;
    // 全部排完才一次換上，數字不會一直跳
    for (const [i, one] of got) {
      if (i !== flow.ch.index || flow.mode === 'compare') this.known.set(i, one.all);
      if (one.starts) this.spots.set(i, one);
      if (one.loose) this.loose.add(i); else this.loose.delete(i);
    }
    this.ready = true;
    this.turned = null;
    this.show();
  }
  /** 背景排的跟畫面上這一章一樣嗎。差超過一頁，表示這本書有什麼沒有照樣排到，寧可繼續用估的。 */
  agrees({ all, loose, starts }) {
    if (starts || loose || this.flow.ch.els.some((_, i) => this.flow.kinds.some((k) => this.flow.ch.paras && this.flow.wanted(i, k) && !this.flow.fine(i, k)))) return true;
    const real = this.here(this.flow.ch.index)?.all;
    if (Math.abs(real - all) <= 1) return true;
    console.warn(`[gr] 背景算的頁數跟畫面不同（${all}、${real}），總頁數用估的`);
    return false;
  }

  /** 第幾頁是整本書的幾分之幾（閱讀器跳過去要的是這個）。 */
  fractionOf(page) {
    const { sizes } = this, all = this.counts(), total = sum(sizes);
    let left = page - 1, i = 0, before = 0;
    for (; i < sizes.length - 1 && left >= all[i]; i++) { left -= all[i]; before += sizes[i]; }
    const spots = this.spots.get(i), share = spots && this.flow.mode === 'compare' ? (spots.starts[left] + 0.5) / spots.words : all[i] > 1 ? left / (all[i] - 1) : 0;
    return Math.min(1 - EDGE / 10, (before + sizes[i] * Math.min(1 - EDGE, Math.max(0, share))) / total + EDGE / 1000);
  }
  /** about＝總頁數還是估的。 */
  write(now, all, about) {
    const page = Math.min(now, all), text = `${page}/${all}`;
    this.pages.parentNode.toggleAttribute('data-about', !!about); // 畫面上不寫，給測試與除錯看
    Object.assign(this, { total: all, about });
    this.slider.max = all;
    if (!this.dragging) this.slider.value = page;
    this.slider.setAttribute('aria-valuetext', text);
    this.pages.textContent = text;
    this.draw();
  }
}

export const counter = new Counter();
