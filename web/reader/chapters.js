// 每一章有哪些段落、切成哪些句子，以及已經改寫好的內容。翻譯當成另一種難度（繁體中文叫 ZH）。
import { paraText, paragraphs } from './paras.js';
import { mixed } from '../two.js';
import { compose } from './mix.js';
import { api } from './store.js';

const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);

export class Chapters {
  constructor(view, bookId) {
    Object.assign(this, { view, bookId });
    this.split = new Map();  // 第幾章 → { texts, paras }
    this.done = new Map();   // 難度 → Map(段落 → 每句的改寫)
    this.asked = new Map();  // 難度 → 問過小程式的段落
    this.lines = new Map();  // 段落 → 每句的原文（練單字換在書上時用）
    this.ratio = 4;          // 練單字：每一百個字換幾個
    this.words = new Map();  // 練單字：語言 → { first, known }
    this.mixes = new Map();  // 練單字：組好的
  }

  /** 已經切好的就直接給；沒切過，或內容跟切的時候不一樣，回傳 null。 */
  known(index, els) {
    const c = this.split.get(index);
    return c && same(c.texts, els.map(paraText)) ? c : null;
  }

  async read(index, els, levels) {
    let c = this.known(index, els);
    if (!c) {
      const texts = els.map(paraText);
      c = { texts, paras: (await api('POST', '/api/text/split', { texts, book_id: this.bookId })).paras };
      this.split.set(index, c);
      c.paras.forEach((p, i) => this.lines.set(p.key, p.sentences.map(([a, b]) => c.texts[i].slice(a, b).replace(/\s+/g, ' '))));
    }
    await this.fetchAll(c, levels);
    return c;
  }

  /** 還沒翻到的章先讀好，翻過去時一打開就是改寫。 */
  async ahead(index, levels) {
    const s = this.view.book.sections[index];
    if (!s?.createDocument) return null;
    const had = this.split.get(index);
    if (had) { await this.fetchAll(had, levels); return had; }
    return this.read(index, paragraphs(await s.createDocument()), levels);
  }

  fetchAll(c, levels) {
    const keys = c.paras.map((p) => p.key);
    const bases = levels.map((lv) => mixed(lv)?.base).filter(Boolean);
    return Promise.all([...new Set([...levels, ...bases])].map((lv) => this.fetch(keys, lv)));
  }

  /** 問小程式哪些段落已經有這一級的改寫。 */
  async fetch(keys, level) {
    const mix = mixed(level);
    if (mix && !this.words.has(mix.lang)) {
      const got = await api('GET', `/api/mix/words?lang=${mix.lang}`).catch((e) => { console.error('[gr] 不知道哪些字該複習', e); return { first: [], known: [] }; });
      if (!this.words.has(mix.lang)) this.words.set(mix.lang, { first: new Set(got.first), known: new Set(got.known) }); // 打開這本書時的樣子：看到一半不換
    }
    if (!this.asked.has(level)) { this.asked.set(level, new Set()); this.done.set(level, this.done.get(level) ?? new Map()); }
    const asked = this.asked.get(level), rest = [...new Set(keys)].filter((k) => !asked.has(k));
    if (!rest.length) return;
    const { paras } = await api('POST', '/api/rewrite/get', { keys: rest, level, book_id: this.bookId });
    for (const k of rest) {
      asked.add(k);
      if (paras[k] && !this.done.get(level).has(k)) this.done.get(level).set(k, paras[k].out); // 等回應時剛改寫好的比較新
    }
  }

  /** 小程式存的；練單字是挑好的字，不是整段。 */
  raw(key, level) { return this.done.get(level)?.get(key); }
  /** 要顯示的內容。練單字：翻譯還沒好就沒有；翻譯好了、字還沒挑好，先給翻譯。 */
  get(key, level) {
    const mix = mixed(level), picks = this.raw(key, level);
    if (!mix) return picks;
    const base = mix.base ? this.raw(key, mix.base) : picks && this.lines.get(key);
    if (!base || !picks) return base;
    const at = `${level} ${key}`, had = this.mixes.get(at);
    if (had?.base === base && had.picks === picks && had.ratio === this.ratio) return had.out;
    const out = compose(base, picks, { ratio: this.ratio, key, words: this.words.get(mix.lang) });
    this.mixes.set(at, { base, picks, ratio: this.ratio, out });
    return out;
  }
  put(key, level, out) {
    if (!this.done.has(level)) this.done.set(level, new Map());
    this.done.get(level).set(key, out);
  }
  drop(key, level) { this.done.get(level)?.delete(key); }
  /** 重新連線：斷線時改寫好的沒收到，要再問一次。 */
  forget() { this.asked.clear(); }
}
