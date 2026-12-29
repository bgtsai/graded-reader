// 在背景把每一章都排過一次，數出真的有幾頁。用看不見的框，樣式、大小照閱讀器現在的，所以翻過去時的頁數一樣。
// 不用模型、不用顯示卡；只在使用者停下來時做，一次一章，版面一變就整批丟掉重來（counter.js 決定）。
import { place } from './bridge.js';
import { Compare, blocksOf } from './compare.js';
import { paragraphs } from './paras.js';
import { CSS } from './position.js';
import { homeTag } from '../hanzi.js';
import { type } from './type.js';

const SLICE_MS = 12;      // 對照一頁一頁排：連續做這麼久就讓一下，畫面才不會卡
const IDLE_MS = 500;
const idle = () => new Promise((r) => { if (window.requestIdleCallback) requestIdleCallback(r, { timeout: IDLE_MS }); else setTimeout(r, 30); });
const hiddenFrame = () => { const f = document.createElement('iframe'); f.className = 'read-measure'; f.setAttribute('aria-hidden', 'true'); f.tabIndex = -1; return f; };

/** 只排頁、不給人看的對照：排法全部用原本那一份，大小照畫面上的。 */
class Ghost extends Compare {
  constructor(flow) {
    super(flow);
    this.frame.className = 'read-measure';
    this.frame.setAttribute('aria-hidden', 'true');
    this.frame.tabIndex = -1;
    this.frame.hidden = false;
    this.sizes = { observe() {}, unobserve() {} };
  }
  listen() {}
  measure() { return Object.getPrototypeOf(this.flow).cmp.measure(); }

  /** 每一頁從第幾個字開始。還沒做完就不要了（stop() 是 true）回傳 null。 */
  async starts(stop) {
    const { doc } = this, { ch } = this.flow, out = [];
    this.reset();
    this.dressed = null;
    this.blocks = blocksOf(ch.doc, ch.els);
    this.dress();
    if (!this.blocks.length) return [0];
    this.fill({ b: 0, n: 0 }); // 先放一頁，字型才會開始載
    await Promise.all(['en', 'zh'].map((l) => type.of(window.__cwfm.settings, l).fontFamily).filter(Boolean).map((n) => doc.fonts.load(`16px ${JSON.stringify(n)}`, 'Aa\u4e2d').catch(() => {})));
    await doc.fonts.ready;
    let at = { b: 0, n: 0 }, since = performance.now();
    while (at.b < this.blocks.length) {
      if (stop()) return null;
      out.push(this.wordsUntil(at));
      at = this.fill(at);
      if (performance.now() - since > SLICE_MS) { await idle(); since = performance.now(); }
    }
    this.all = Math.max(1, this.wordsUntil({ b: this.blocks.length, n: 0 }));
    return out;
  }
}

export class Measurer {
  constructor(flow) { Object.assign(this, { flow, ghost: null, self: null }); }

  idle() { return idle(); }

  /** 排第 index 章。回傳 { all 幾頁, loose 還有沒做好的改寫（做好之後頁數會變）, starts, words 對照每一頁的開頭 }；中途不要了回傳 null。 */
  async chapter(index, stop) {
    const { flow } = this, { view, mod, kinds } = flow, s = view.book.sections[index], frame = hiddenFrame(), was = flow.ch.index;
    let url = null;
    try {
      url = await s.load();
      const blob = window.__cwfm.blobMap?.get(url), text = blob ? await blob.text() : null;
      if (stop()) return null;
      const { renderer: r } = view, live = flow.ch.doc.documentElement, box = flow.ch.doc.defaultView?.frameElement;
      if (!box) return null; // 正在換章
      frame.setAttribute('sandbox', 'allow-same-origin'); // 書裡的程式不跑
      Object.assign(frame.style, { width: `${r.scrolled ? box.offsetWidth : r.size}px`, height: `${r.scrolled ? r.size : box.offsetHeight}px` });
      await new Promise((done) => { frame.onload = done; if (text !== null) frame.srcdoc = text; else frame.src = url; document.body.append(frame); });
      const doc = frame.contentDocument;
      if (stop() || !doc?.body) return null;
      const css = [mod.css()].flat(), sheet = (t) => { const e = doc.createElement('style'); e.textContent = t; return e; };
      if (css.length > 1) doc.head?.prepend(sheet(css[0]));
      (doc.head ?? doc.documentElement).append(sheet(css.at(-1)), sheet(CSS));
      mod.dressDoc(doc, index);
      const els = paragraphs(doc);
      let c = null, loose = false;
      if (kinds.length || flow.mode === 'compare') { // 對照要照句子排，左右都是原文也要先切句
        c = await flow.chapters.read(index, els, flow.levels);
        if (stop()) return null;
        loose = !this.complete(c);
        if (flow.mode !== 'compare') {
          const [kind] = kinds;
          place(c.paras.flatMap(({ key, sentences }, i) => { const out = flow.needs(c.paras[i], kind) && flow.chapters.get(key, flow.levelOf(kind)); return out ? [{ p: els[i], sentences, out, lang: kind === 'zh' ? homeTag() : undefined }] : []; }));
        }
      }
      // 分欄、高度這些是閱讀器直接寫在標籤上的，照抄；圖片的上限它是一張一張寫的
      for (const [to, from] of [[doc.documentElement, live], [doc.body, flow.ch.doc.body]]) for (const k of from.style) to.style.setProperty(k, from.style.getPropertyValue(k), from.style.getPropertyPriority(k));
      const margin = parseFloat(r.getAttribute('margin')) || 0, tall = (parseFloat(live.style.height) || r.size) - 2 * margin;
      for (const x of doc.body.querySelectorAll('img,svg,video')) {
        const wide = doc.defaultView.getComputedStyle(x).maxWidth;
        for (const [k, v] of [['max-height', `${tall}px`], ['max-width', wide !== 'none' && wide !== '0px' ? wide : '100%'], ['object-fit', 'contain'], ['page-break-inside', 'avoid'], ['break-inside', 'avoid'], ['box-sizing', 'border-box']]) x.style.setProperty(k, v, 'important');
      }
      doc.body.getBoundingClientRect();
      await doc.fonts.ready;
      if (stop()) return null;
      if (flow.mode === 'compare') {
        this.ghost ??= new Ghost(this.self = Object.create(flow, { ch: { writable: true, value: null }, outOf: { value(i, kind = 'simple') { return flow.chapters.get(this.ch.paras[i].key, flow.levelOf(kind)); } } }));
        this.self.ch = { index, doc, els, ...c };
        const starts = await this.ghost.starts(stop);
        return starts && { all: starts.length, loose, starts, words: this.ghost.all };
      }
      const html = doc.documentElement.getBoundingClientRect();
      if (r.scrolled) return { all: Math.max(1, Math.ceil((html.height + 2 * margin) / r.size - 0.05)), loose };
      const range = doc.createRange();
      range.selectNodeContents(doc.body);
      const b = range.getBoundingClientRect(), before = doc.defaultView.getComputedStyle(doc.body).direction === 'rtl' ? html.right - b.right : b.left - html.left;
      return { all: Math.max(1, Math.ceil((before + b.width) / r.size)), loose };
    } finally {
      frame.remove();
      if (this.ghost) { this.ghost.reset(); this.ghost.page.replaceChildren(); }
      if (url && (index === was || (flow.ch.index !== index && !flow.going))) s.unload?.(); // 算到一半使用者剛好翻到這一章：兩邊同時載入，次數會少算一次，寧可留著
    }
  }

  /** 這一章要做的改寫、翻譯都做好了。 */
  complete(c = null) { return !!c && c.paras.every((p) => this.flow.kinds.every((k) => !this.flow.needs(p, k) || this.flow.chapters.get(p.key, this.flow.levelOf(k)))); }
}
