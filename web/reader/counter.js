// 最下面的進度：把閱讀器的進度條換成刻度尺，右邊多一列「第幾頁/共幾頁」。
// EPUB 沒有固定的頁數：看過的章節用真的頁數，還沒看過的照它的檔案大小、每一頁大約放多少估。字型、大小、視窗、單頁對照一變就全部重來。
import { el, ruler } from '/ui/gr-ui.js';
import { type } from './type.js';

const ENOUGH_PAGES = 3;    // 這麼多頁以上的章節才拿來推別章：書名頁、版權頁大半是空的
const FULL = 0.8;          // 一頁通常只放到這麼滿
const BYTES = { en: 2.2, zh: 3 }; // 一個字高的正方形裡大約幾個位元組（英文一個字母約半格寬；中文一個字三個位元組）
const sum = (list) => list.reduce((a, b) => a + b, 0);

class Counter {
  constructor() {
    this.nodes = []; // 跟著深淺色換的
    this.view = this.flow = null;
    this.reset('');
  }

  /** 閱讀器做好底部那一排時呼叫。 */
  dress({ prev, room, slider, next, label }) {
    const bar = el('div', 'gr gr-ruler'), at = el('div', 'gr gr-ruler-at');
    this.pages = el('span');
    prev.before(bar);
    for (const b of [prev, next]) b.classList.add('gr-ruler-turn');
    room.classList.add('gr-ruler-room'); // 原本的名稱要留著：閱讀器的滾輪會看它的範圍
    bar.append(prev, room, next);
    label.before(at);
    at.append(label, this.pages);
    ruler(room, slider);
    slider.addEventListener('input', () => this.drag(+slider.value));
    this.nodes = [bar, at];
    for (const n of this.nodes) n.classList.toggle('gr-dark', document.documentElement.dataset.cwfmScheme === 'dark');
  }
  /** 改寫接上之後才知道是單頁還是對照，在那之前不寫頁數，免得先寫一個馬上又換掉。 */
  connect(flow) {
    this.flow = flow;
    this.show();
  }

  reset(key) { Object.assign(this, { key, known: new Map(), turned: null, exact: null, seen: [0, 0] }); }

  /** 每一章多大（位元組），跟閱讀器算百分比用的一樣。 */
  get sizes() { return this.view.book.sections.map((s) => (s.linear !== 'no' && s.size > 0 ? s.size : 0)); }

  /** 每一章幾頁：看過的是真的，沒看過的用估的。 */
  counts() {
    const { sizes, known } = this, good = [...known].filter(([i, n]) => n >= ENOUGH_PAGES && sizes[i]);
    const per = good.length ? sum(good.map(([i]) => sizes[i])) / sum(good.map(([, n]) => n)) : this.guess();
    return sizes.map((size, i) => (size ? known.get(i) ?? Math.max(1, Math.round(size / per)) : 0));
  }
  /** 還沒看過夠長的章節：照版面大小與字級估一頁幾個位元組。 */
  guess() {
    const { renderer } = this.view, o = renderer.getBoundingClientRect(), { fontSize, lineSpacing } = type.of(window.__cwfm.settings, type.book), px = 16 * fontSize / 100;
    let wide = o.width / 2 - this.flow.settings.compare_margin, high = o.height;
    if (!this.flow.cmp.on) { // 真的放字的那一塊：幾欄、一欄多寬問排版的結果，留白不算
      const root = renderer.getContents()[0].doc.documentElement, css = getComputedStyle(root), column = parseFloat(css.columnWidth);
      wide = column ? column * Math.max(1, Math.round(renderer.size / (column + (parseFloat(css.columnGap) || 0)))) : root.clientWidth;
      if (column) high = root.clientHeight || high;
    }
    return Math.max(200, wide * high / (px * px * lineSpacing) * BYTES[type.book] * FULL);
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
    const mine = old?.index === index ? old : null, long = at.end - at.start;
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
    const o = view.renderer.getBoundingClientRect(), s = flow.settings,
      key = JSON.stringify([flow.mode, flow.kinds, flow.level, o.width, o.height, s.compare_ratio, s.compare_gap, s.compare_margin, s.compare_edge, window.__cwfm.settings]);
    if (key !== this.key) this.reset(key);
    const at = this.here(index);
    if (!at) return;
    this.known.set(index, at.all);
    const all = this.counts();
    this.write(sum(all.slice(0, index)) + at.now, sum(all));
  }
  /** 拖著的時候：放開會到第幾頁。 */
  drag(fraction) {
    if (!this.flow || !this.known.size) return;
    const { sizes } = this, all = this.counts(), total = sum(all);
    let left = fraction * sum(sizes), page = 0, i = 0;
    for (; i < sizes.length - 1 && left >= sizes[i]; i++) { left -= sizes[i]; page += all[i]; }
    this.write(Math.min(total, page + Math.floor(all[i] * left / (sizes[i] || 1)) + 1), total);
  }
  write(now, all) { this.pages.textContent = `${Math.min(now, all)}/${all}`; }
}

export const counter = new Counter();
