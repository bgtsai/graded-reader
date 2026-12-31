// 複習頁的〔句子〕：一次一句，先只看原文；看了改寫和翻譯，再說看懂了沒有。
import { btn, el } from '/ui/gr-ui.js';
import { locale, tr } from '/ui/text.js';
import { api } from './reader/store.js';
import { bookLink, reader, readSentences, sentenceOf, whyButton } from './sentences.js';
import { worded } from './letters.js';

const GRADES = [tr`還不懂`, tr`看懂了`];
const after = (days) => (days === 1 ? tr`明天再讀` : tr`${days} 天後再讀`);

/** host：複習頁給的 { body, toast, sorry, say(標題, …內容), speaks(語言), lang(), count(還有幾句, 能不能回上一句) }。 */
export class SentenceReader {
  constructor(host) {
    Object.assign(this, { host, queue: [], now: null, open: false, last: null, read: 0, busy: false, on: false });
  }
  leave() { this.on = false; this.now = this.last = null; this.queue = []; this.read = 0; window.speechSynthesis?.cancel(); }
  async load() {
    this.on = true;
    let got;
    try { got = await readSentences(`/api/sentences/review?lang=${encodeURIComponent(this.host.lang())}`); } catch (e) {
      this.now = null;
      if (this.on) this.host.say(tr`讀不到收藏的句子`, e.code ? e.message : tr`小程式沒有在執行，開啟後重新整理。`);
      return;
    }
    if (!this.on) return; // 等回應時換成別種練習了
    this.host.speaks(got.langs);
    this.queue = got.cards;
    if (this.queue.length) this.next(); else this.finish(got);
  }
  next() {
    this.now = this.queue.shift() ?? null;
    if (!this.now) { this.load(); return; }
    this.open = false;
    this.draw();
  }
  count() { this.host.count(this.queue.length + (this.now ? 1 : 0), !!this.last); }

  draw() {
    this.count();
    const s = this.now, box = el('section', 'gr-box v-card'), acts = el('div', 'v-acts'), more = el('div', 'v-more');
    box.append(worded(el('div', '', s.text), s.lang, true), el('div', 'gr-sm v-where', [s.title, s.chapter].filter(Boolean).join('　')));
    let main;
    if (!this.open) {
      main = btn(s.same ? tr`看改寫` : tr`看改寫和翻譯`, () => this.show(), { wide: true });
      acts.append(main);
    } else {
      const back = el('div', 'v-back'), part = (name, text, lang) => back.append(el('div', 'gr-sm', name), worded(el('div', 'v-zh', text), lang));
      if (s.shown) part(tr`改寫 ${s.level}`, s.shown, s.lang);
      if (!s.same) part(tr`翻譯`, s.zh || tr`翻譯等模型有空時補上`, locale);
      if (s.why) {
        back.append(el('div', 'gr-sm', tr`難在哪裡`));
        const ul = el('ul', 'v-why');
        ul.append(...s.why.split('\n').map((x) => el('li', '', x)));
        back.append(worded(ul, locale), el('div', 'gr-sm', tr`模型寫的，可能有錯。`));
      }
      box.append(back);
      GRADES.forEach((text, g) => {
        const one = el('div', 'v-grade'), b = btn(text, () => this.grade(g));
        if (g) { b.dataset.main = ''; main = b; }
        one.append(b, el('span', 'gr-sm', after(s.next[g])));
        acts.append(one);
      });
      more.append(whyButton(s, (got) => { if (this.now?.id === got.id) { Object.assign(s, got); this.draw(); } }, (text) => this.host.toast.say(text)), reader(s.text, s.say), bookLink(s), btn(tr`移除`, () => this.drop()));
    }
    this.host.body.replaceChildren(box, acts, more, el('div', 'gr-sm v-keys', this.open ? tr`1 還不懂　2 看懂了　空白鍵＝藍框那一個` : tr`空白鍵 看改寫和翻譯`));
    main.focus({ preventScroll: true });
  }
  show() { this.open = true; this.draw(); }

  async #once(fn) {
    if (this.busy || !this.now) return;
    this.busy = true;
    try { await fn(); } catch (e) { if (e.code === 'not_found') this.next(); else this.host.sorry(e); } finally { this.busy = false; }
  }
  grade(g) {
    return this.#once(async () => {
      this.last = (await api('POST', '/api/sentences/grade', { id: this.now.id, grade: g })).log;
      this.read += 1;
      this.next();
    });
  }
  /** 〔上一句〕：收回剛才那一次。讀完了也收得回。 */
  async undo() {
    if (this.busy || !this.last) return;
    this.busy = true;
    try {
      const { card } = await api('POST', '/api/sentences/undo', { log: this.last });
      this.last = null;
      if (!card) { this.count(); this.host.toast.say(tr`這一句收不回來了`); return; }
      this.read -= 1;
      if (this.now) this.queue.unshift(this.now);
      this.now = sentenceOf(card);
      this.open = false;
      this.draw();
    } catch (e) { this.host.sorry(e); } finally { this.busy = false; }
  }
  drop() {
    const s = this.now;
    return this.#once(async () => {
      await api('POST', '/api/sentences/state', { ids: [s.id], do: 'remove' });
      this.next();
      this.host.toast.say(tr`已移除這一句`, { button: btn(tr`復原`, async () => {
        try {
          await api('POST', '/api/sentences/state', { ids: [s.id], do: 'restore' });
          this.host.toast.hide();
          if (!this.on) return;
          if (this.now) this.queue.unshift(this.now);
          this.now = s;
          this.open = false;
          this.draw();
        } catch (e) { this.host.sorry(e); }
      }) });
    });
  }

  finish({ total, next: soon }) {
    this.count();
    if (!total) { this.host.say(tr`還沒有收藏的句子`, tr`讀書時點兩下看不懂的那一句，按卡片上的〔收藏〕，就能在這裡反覆讀。`); return; }
    const lines = [this.read ? tr`這次讀了 ${this.read} 句。` : tr`現在沒有該讀的句子。`];
    if (soon.at) lines.push(tr`下次：${new Date(soon.at * 1000).toLocaleDateString(locale, { month: 'numeric', day: 'numeric', weekday: 'short' })}，${soon.count} 句。`);
    this.host.say(this.read ? tr`讀完了` : tr`都讀過了`, ...lines);
  }
  /** 鍵盤：按到了回傳 true。 */
  key(k) {
    if (!this.now) return false;
    if (this.open && (k === '1' || k === '2')) { this.grade(Number(k) - 1); return true; }
    return false;
  }
}
