// 單詞本的〔句子〕：收藏的句子。清單只看得到原文，先自己想；點開才有改寫、翻譯、難在哪裡。複習頁的〔句子〕在 read-sentences.js。
import { btn, dialog, el, icon, level, setOff } from '/ui/gr-ui.js';
import { joined, tr } from '/ui/text.js';
import { api } from './reader/store.js';
import { homeText } from './hanzi.js';
import { voice } from './say.js';

const CHUNK = 60; // 一次畫這麼多句，捲到底再畫下一批
const STATES = {
  '': [tr`全部的句子`, () => true],
  due: [tr`該讀了`, (s) => s.state === 'due' || s.state === 'new'],
  learning: [tr`還在讀`, (s) => s.state !== 'known'],
  known: [tr`讀懂了`, (s) => s.state === 'known'],
};
const SORTS = {
  recent: [tr`最近收藏`, (a, b) => b.added_at - a.added_at],
  book: [tr`照書排`, (a, b) => a.title.localeCompare(b.title) || a.added_at - b.added_at],
  long: [tr`長的在前`, (a, b) => b.text.length - a.text.length],
};
const mine = (d) => ({ ...d, zh: homeText(d.zh), why: homeText(d.why) });

/** 〔唸出來〕：電腦沒有那種語音就停用。 */
export function reader(text, lang) {
  const said = voice(lang), b = btn(tr`唸出來`, () => {
    const u = new SpeechSynthesisUtterance(text);
    u.voice = said;
    u.lang = said.lang;
    speechSynthesis.cancel();
    speechSynthesis.speak(u);
  });
  setOff(b, !said, tr`這台電腦沒有這種語言的語音`);
  return b;
}
/** 改寫、翻譯、難在哪裡：名稱在左、內容在右。清單與複習共用。 */
export function answers(s) {
  const box = el('div', 'w-pair'), line = (name, text, lang) => { const t = el('div', '', text); if (lang) t.lang = lang; box.append(el('span', 'gr-sm', name), t); return t; };
  if (s.shown) line(tr`改寫 ${s.level}`, s.shown, s.lang);
  if (!s.same) line(tr`翻譯`, s.zh || tr`翻譯等模型有空時補上`).classList.toggle('w-wait', !s.zh);
  if (s.why) {
    const ul = el('ul', 'w-why');
    const said = el('div');
    ul.append(...s.why.split('\n').map((x) => el('li', '', x)));
    said.append(ul, el('div', 'gr-sm', tr`模型寫的，可能有錯。`));
    box.append(el('span', 'gr-sm', tr`難在哪裡`), said);
  }
  return box;
}
/** 〔難在哪裡〕：問過一次就存起來，之後變成〔再問一次〕。done(新的內容)、wrong(原因)。 */
export function whyButton(s, done, wrong) {
  const name = () => (s.why ? tr`再問一次` : tr`難在哪裡`);
  const b = btn(name(), async () => {
    setOff(b, true, tr`模型在想`);
    b.textContent = tr`在想`;
    try { done(mine(await api('POST', `/api/sentences/${s.id}/why`, { again: !!s.why }))); } catch (e) {
      setOff(b, false);
      b.textContent = name();
      wrong(e.code ? e.message : tr`跟小程式連不上，確認它還開著再試一次。`);
    }
  });
  return b;
}
export const bookLink = (s) => {
  const go = btn(tr`到書裡看`, () => { location.href = `/read/${s.book_id}#cfi=${encodeURIComponent(s.cfi)}`; });
  setOff(go, !s.on_shelf || !s.cfi, s.on_shelf ? tr`沒有記到位置` : tr`這本書不在書架上，加回書架就能看`);
  return go;
};
export const readSentences = async (url) => { const d = await api('GET', url); return { ...d, ...(d.sentences && { sentences: d.sentences.map(mine) }), ...(d.cards && { cards: d.cards.map(mine) }) }; };
export { mine as sentenceOf };

/** host：{ total, undoer, toast, choose, day(時間), book（只看哪一本）, changed()（有幾句變了） }。 */
export class SentenceTab {
  constructor(host) {
    this.host = host;
    this.items = [];
    this.shown = [];
    this.done = []; // 做過的事，最近的在最後
    this.opened = this.picked = this.anchor = null;
    this.drawn = 0;
    this.where = 'sentences';
    this.review = '/review#sentences';
    const find = this.find = el('input', 'gr-input w-find');
    find.type = 'search';
    find.placeholder = tr`搜尋句子`;
    find.setAttribute('aria-label', tr`搜尋句子`);
    find.addEventListener('input', () => this.draw());
    const pick = (label, cls, all) => {
      const s = el('select', `gr-input ${cls}`);
      s.setAttribute('aria-label', label);
      s.append(...Object.entries(all).map(([v, [t]]) => new Option(t, v)));
      s.addEventListener('change', () => this.draw());
      return s;
    };
    this.books = pick(tr`依書篩選`, 'w-by', {});
    this.kind = pick(tr`依進度篩選`, '', STATES);
    this.order = pick(tr`排序`, 'w-order', SORTS);
    this.tools = el('div', 'gr-cells w-tools w-plain'); // 清單沒有書名那一欄，不用跟它切齊
    this.tools.append(find, this.books, this.kind, this.order);
    this.batch = el('div', 'gr-cells w-batch');
    this.many = el('span');
    this.many.setAttribute('role', 'status');
    this.acts = [btn(tr`全選`, () => { const all = this.shown.every((s) => this.picked.has(s.id)); for (const s of this.shown) all ? this.picked.delete(s.id) : this.picked.add(s.id); this.mark(); }),
      btn(tr`已經懂了`, () => this.handle('known', tr`不再出現`, 'learn')), btn(tr`還要讀`, () => this.handle('learn', tr`會再出現`, 'known')), btn(tr`移除`, () => this.handle('remove', tr`已移除`, 'restore'))];
    this.batch.append(this.many, ...this.acts);
    this.batch.hidden = true;
    this.list = el('ul', 'gr-box gr-list w-list');
    this.empty = el('div', 'w-empty');
  }

  async load() {
    try {
      this.items = (await readSentences('/api/sentences')).sentences;
      const was = this.books.value, seen = new Map(this.items.map((s) => [s.title, s.title || tr`沒有書名`]));
      this.books.replaceChildren(new Option(tr`全部的書`, ''), ...[...seen].sort((a, b) => a[1].localeCompare(b[1])).map(([v, t]) => new Option(t, v || ' ')));
      this.books.value = [...this.books.options].some((o) => o.value === was) ? was : '';
      this.keep(() => this.draw());
    } catch (e) {
      console.error('[gr]', e);
      this.items = [];
      this.draw();
      this.empty.replaceChildren(el('p', 'gr-t-sec', tr`讀不到收藏的句子`), el('p', 'gr-sm', e.code ? e.message : tr`小程式沒有在執行，開啟後重新整理。`));
    }
    this.host.changed();
  }

  draw() {
    const q = this.find.value.trim().toLowerCase(), book = this.books.value, [, fits] = STATES[this.kind.value];
    this.shown = this.items.filter((s) => (!q || [s.text, s.shown, s.zh].some((x) => x.toLowerCase().includes(q))) && (!book || (s.title || ' ') === book) && fits(s)).sort(SORTS[this.order.value][1]);
    this.list.replaceChildren();
    this.drawn = 0;
    this.more();
    this.list.hidden = !this.shown.length;
    this.tools.hidden = !this.items.length;
    this.empty.hidden = !!this.shown.length;
    if (this.picked) this.mark();
    if (!this.shown.length) {
      this.empty.replaceChildren(...(this.items.length
        ? [el('p', 'gr-t-sec', tr`沒有符合的句子`), el('p', 'gr-sm', tr`換個字找，或把篩選改回「全部」。`)]
        : [el('p', 'gr-t-sec', tr`還沒有收藏的句子`), el('p', 'gr-sm', tr`讀書時點兩下看不懂的那一句，按卡片上的〔收藏〕。`)]));
    }
    this.count();
  }
  count() { this.host.total.textContent = this.shown.length === this.items.length ? tr`${this.items.length} 句` : tr`${this.items.length} 句裡的 ${this.shown.length} 句`; }
  more() {
    const part = this.shown.slice(this.drawn, this.drawn + CHUNK);
    this.drawn += part.length;
    this.list.append(...part.map((s) => this.row(s)));
  }
  /** 重畫時已經捲到的地方要先畫夠，不然會跳回上面。 */
  keep(fn) {
    const y = scrollY, n = this.drawn;
    fn();
    while (this.drawn < Math.min(n, this.shown.length)) this.more();
    scrollTo(0, y);
  }

  row(s) {
    const li = el('li'), item = el('div', 'gr-item'), b = el('button', 'gr-item-press gr-loose w-row w-say'), text = el('span', 'w-full', s.text), meta = el('span', 'w-meta'), known = s.state === 'known';
    b.type = 'button';
    text.lang = s.lang;
    const left = level(s.left, known);
    if (known) { left.lastChild.textContent = tr`讀懂了`; left.title = tr`連續看懂夠多次，或你標成懂了，不再出現`; } else left.title = tr`再連續看懂 ${s.left} 次就算讀懂了`;
    const about = el('span', 'w-about');
    about.append(el('span', 'gr-sm w-from', s.title || tr`沒有書名`), el('span', 'gr-sm', this.host.day(s.added_at)));
    meta.append(about, left);
    b.append(text, meta);
    item.append(b);
    li.append(item);
    li.classList.toggle('w-known', known);
    li.toggleAttribute('data-quiet', known);
    if (this.picked) { b.setAttribute('role', 'checkbox'); b.setAttribute('aria-checked', String(this.picked.has(s.id))); b.addEventListener('click', (e) => this.tick(s, e.shiftKey)); return li; }
    b.setAttribute('aria-expanded', 'false');
    b.addEventListener('click', () => this.toggle(s, li, b));
    item.append(icon('trash', tr`移除這一句`, () => this.drop(s)));
    if (this.opened === s.id) this.toggle(s, li, b);
    return li;
  }
  toggle(s, li, b) {
    const old = li.querySelector('.w-more');
    if (old) { old.remove(); b.setAttribute('aria-expanded', 'false'); this.opened = null; return; }
    const other = this.list.querySelector('.w-more'); // 一次只展開一句
    other?.parentNode.querySelector('.w-row').setAttribute('aria-expanded', 'false');
    other?.remove();
    this.opened = s.id;
    b.setAttribute('aria-expanded', 'true');
    const box = el('div', 'w-more');
    li.append(box);
    this.fill(s, box);
  }
  fill(s, box) {
    const acts = el('div', 'gr-acts'), known = s.state === 'known';
    acts.append(bookLink(s), reader(s.text, s.say), whyButton(s, (got) => { Object.assign(s, got); this.fill(s, box); }, (text) => this.host.toast.say(text)),
      known ? btn(tr`還要讀`, () => this.handle('learn', tr`會再出現`, 'known', [s])) : btn(tr`已經懂了`, () => this.handle('known', tr`不再出現`, 'learn', [s])));
    box.replaceChildren(answers(s), acts);
  }

  // ---- 選取好幾句 ----
  pick(set) {
    this.picked = set;
    this.anchor = this.opened = null;
    this.batch.hidden = !set;
    this.keep(() => this.draw());
  }
  tick(s, range) {
    const at = this.shown.indexOf(s), from = range && this.anchor ? this.shown.findIndex((x) => x.id === this.anchor) : at, on = !this.picked.has(s.id);
    for (const x of this.shown.slice(Math.min(at, from < 0 ? at : from), Math.max(at, from) + 1)) on ? this.picked.add(x.id) : this.picked.delete(x.id);
    this.anchor = s.id;
    this.mark();
  }
  mark() {
    this.many.textContent = tr`已選 ${this.picked.size} 句`;
    this.acts[0].textContent = this.shown.length && this.shown.every((s) => this.picked.has(s.id)) ? tr`全不選` : tr`全選`;
    for (const b of this.acts.slice(1)) setOff(b, !this.picked.size, tr`先點選句子`);
    [...this.list.children].forEach((li, i) => li.querySelector('.w-row').setAttribute('aria-checked', String(this.picked.has(this.shown[i].id))));
  }

  // ---- 移除、已經懂了，都能復原 ----
  remember() {
    const last = this.done.at(-1);
    setOff(this.host.undoer, !last, tr`還沒有可以復原的動作`);
    if (last) this.host.undoer.title = tr`復原：${last.text}（Ctrl+Z）`;
  }
  async undo() {
    const last = this.done.pop();
    if (!last) return;
    try {
      const { count } = await api('POST', '/api/sentences/state', { ids: last.ids, do: last.undoing });
      await this.load();
      this.host.toast.say(count ? tr`已復原：${last.text}` : tr`回收桶裡已經沒有這一句了`);
    } catch (e) { this.done.push(last); this.host.toast.say(tr`沒有復原：${e.message}`); }
    this.remember();
  }
  async drop(s) {
    const at = this.shown.indexOf(s), keys = document.activeElement?.matches('.gr-item>.gr-icon');
    await this.handle('remove', tr`已移除`, 'restore', [s]);
    if (keys) (this.list.children[Math.min(at, this.list.children.length - 1)]?.querySelector('.gr-item>.gr-icon') ?? this.host.undoer).focus();
  }
  async handle(what, text, undoing, which = null) {
    const ids = which ? which.map((s) => s.id) : [...this.picked];
    try {
      await api('POST', '/api/sentences/state', { ids, do: what });
      this.opened = null;
      this.picked?.clear();
      await this.load();
      const said = joined(text, tr`${ids.length} 句`);
      this.done.push({ ids, undoing, text: said });
      this.remember();
      this.host.toast.say(said, { button: btn(tr`復原`, () => this.undo()) });
    } catch (e) { this.host.toast.say(tr`沒有存到：${e.message}`); }
  }

  // ---- 回收桶 ----
  async openBin() {
    let gone;
    const get = async () => { gone = (await api('GET', '/api/sentences/removed')).sentences; };
    try { await get(); } catch (e) { this.host.toast.say(e.message); return; }
    const box = dialog(tr`回收桶`), line = el('div', 'gr-row w-bin'), wrong = el('div', 'gr-sm gr-is-bad'), rows = el('ul', 'gr-box gr-list'), clear = btn(tr`清空`, () => sure(true));
    wrong.setAttribute('role', 'status');
    const act = async (what, ids) => {
      try {
        const { count } = await api('POST', '/api/sentences/state', { ids, do: what });
        await get();
        this.done = this.done.filter((d) => d.undoing !== 'restore' || d.ids.some((id) => gone.some((s) => s.id === id)));
        this.remember();
        draw();
        wrong.textContent = what === 'restore' && !count ? tr`這一句已經永久刪除了。` : '';
        this.load();
      } catch (e) { wrong.textContent = e.message; }
    };
    function sure(ask) {
      if (!gone.length) line.replaceChildren(el('span', 'gr-sm', tr`回收桶是空的。移除的句子會在這裡放 30 天。`));
      else if (!ask) line.replaceChildren(el('span', 'gr-sm', tr`${gone.length} 句，放 30 天後自動刪除`), clear);
      else {
        const acts = el('div', 'gr-row'), no = btn(tr`取消`, () => { sure(false); clear.focus(); });
        acts.append(btn(tr`永久刪除`, () => act('purge', gone.map((s) => s.id))), no);
        line.replaceChildren(el('span', '', tr`${gone.length} 句刪掉就救不回來了。`), acts);
        no.focus();
      }
    }
    function draw() {
      sure(false);
      rows.hidden = !gone.length;
      rows.replaceChildren(...gone.map((s) => {
        const li = el('li'), item = el('div', 'gr-item'), what = el('div', 'w-gone'), days = Math.max(1, Math.ceil((s.until - Date.now() / 1000) / 86400)), again = btn(tr`復原`, () => act('restore', [s.id]));
        what.append(el('span', 'w-mean', s.text), el('span', 'gr-sm', tr`剩 ${days} 天`));
        item.append(what, again);
        li.append(item);
        return li;
      }));
    }
    draw();
    box.node.append(wrong, line, rows);
    box.open();
  }
}
