// 查字卡片：點一下＝單字，點兩下＝整句，拖曳＝選到的範圍。
import { btn, el, icon, ipa, setOff } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { bookText, dictText, homeText } from '../hanzi.js';
import { madeText } from './marks.js';
import { spansOf } from './position.js';
import { namesDo, swapped } from '../names.js';
import { speaker, voice } from '../say.js';
import { mixed, rewritten, translated } from '../two.js';
import { api } from './store.js';
import { countWords, readable } from './tongue.js';
import { caretAt, findWord, looseSentence, said, wordAt } from './words.js';

export const DOUBLE_MS = 300;     // 等這麼久確定不是點兩下，才加入單詞本、才問模型
const GAP_PX = 8, EDGE_PX = 8;
const ROOM_H = 320;        // 剛打開時內容還沒到齊：先挑至少有這麼高的那一邊，之後長出來才不會被截斷
const SOURCE_W = 672;      // 原文卡片最寬 8 格
const DICT_LINES = 3;
const AWAY_MS = 200;       // 滑鼠離開卡片這麼久才關，手滑出去一下不算
const PHRASE_WORDS = 8;    // 選到這麼多字以內當成片語，再長就翻譯
const NOT_READY = tr`模型還沒好`;


export class Card {
  constructor(flow, view) {
    Object.assign(this, { flow, view });
    this.node = el('div', 'gr gr-panel gr-card read-pop read-card');
    this.node.setAttribute('role', 'dialog');
    this.node.hidden = true;
    this.node.addEventListener('click', (e) => { if (e.detail && document.activeElement?.tagName === 'BUTTON') document.activeElement.blur(); });
    // 查單字時，另一頁同時帶出這一句的原文
    this.peek = el('div', 'gr gr-panel gr-card read-pop read-card read-source');
    this.peek.setAttribute('role', 'note');
    this.peek.setAttribute('aria-label', tr`原文`);
    this.peek.hidden = true;
    document.body.append(this.node, this.peek);
    // 滑鼠進過卡片再離開就關掉（兩張都算卡片）。正在拖曳選字、寫回報的時候不關
    for (const n of [this.node, this.peek]) {
      n.addEventListener('wheel', (e) => e.stopPropagation(), { passive: true }); // 閱讀器在最外層聽滾輪翻頁：在卡片上捲的是卡片
      n.addEventListener('pointerenter', () => clearTimeout(this.away));
      n.addEventListener('pointerleave', (e) => {
        if (e.pointerType !== 'mouse' || e.buttons || this.node.querySelector('input')) return;
        clearTimeout(this.away);
        this.away = setTimeout(() => this.close(), AWAY_MS);
      });
    }
    voice(); // 語音清單要先問過一次，瀏覽器才開始載
  }

  get chapter() { return this.view.lastLocation?.tocItem?.label?.trim() ?? ''; }
  get open() { return !this.node.hidden; }
  close() {
    clearTimeout(this.away);
    this.lit?.clear();
    if (!this.open) return;
    this.node.hidden = this.peek.hidden = true;
    this.now = null;
    clearTimeout(this.timer);
    window.speechSynthesis?.cancel();
  }

  /** 標出書裡的字或句子。不動書的內容，位置才不會跑掉；太舊的瀏覽器沒有這個功能，就不標。 */
  light(name, range) {
    const win = range.startContainer.ownerDocument.defaultView, all = win.CSS.highlights;
    if (!all) return;
    all.set(name, new win.Highlight(range));
    this.lit = { clear: () => { all.delete(name); this.lit = null; } };
  }
  /** 對照模式：同一句左右各一份，兩邊都標；另一邊也有同一個字就一起標。 */
  both(where, range, word) {
    const { flow } = this;
    if (!where?.hit || !flow.cmp.on) { this.light(word ? 'gr-word' : 'gr-sentence', range); return; }
    const here = flow.cmp.find2(where.hit).map((x) => x.el), same = word ? here.filter((e) => !e.contains(range.startContainer)).flatMap((e) => findWord(e, word)) : [];
    // 對照的頁面是我們自己排的，字直接蓋一塊底色：用 CSS Highlight 的話，WebKit 會畫到別的段落上
    const boxes = word ? flow.cmp.cover([range, ...same]) : [];
    for (const e of here) e.classList.add('gr-lit');
    this.lit = { clear: () => { for (const b of boxes) b.remove(); for (const e of here) e.classList.remove('gr-lit'); this.lit = null; } };
  }

  // ---- 三種 ----
  word(e) {
    this.close();
    if (this.practice(e)) return;
    if (this.chinese(e)) return;
    const side = this.flow.inCompare(e.target) ? this.flow.sentenceUnder(e) : null, source = this.sourceOf(side);
    if (side && side.side !== 'original' && this.flow.foreign(side.side)) { // 譯文對不到是哪個原文的字，只標出左右對應的那一句
      const one = this.flow.cmp.find2(side).find((x) => x.side === side.side);
      if (source) this.original(side, source); else if (one?.made) this.both({ hit: side }, null);
      return;
    }
    const hit = wordAt(e);
    if (!hit) { // 點在字與字中間
      if (source && e.target.closest('gr-s')) this.original(side, source);
      return;
    }
    const at = caretAt(e), where = this.where(at.node, at.offset);
    this.show(hit.range, where, tr`單字`);
    this.both(where, hit.range, hit.word);
    if (source) {
      this.peek.replaceChildren(el('div', 'gr-sm', tr`原文`), el('div', 'gr-ctx', bookText(source.text)));
      this.peek.hidden = false;
      this.peekSpot = { anchor: source.range, keep: source.range, wide: true };
    }
    this.fill(hit.word, where, true, hit.named);
  }

  /** 練單字換進去的字：查的是要學的那種語言，意思就是原本的詞。回傳有沒有出卡片。 */
  practice(e) {
    const w = e.target.closest?.('gr-mix'), at = w && this.flow.sentenceOf(w.firstChild, 0), code = at && (at.side ? this.flow.codeOf(at.side, this.flow.ch.els[at.i]) : this.flow.codes[0]);
    if (!mixed(code)) return false;
    const { lang } = mixed(code), s = w.closest('gr-s'), range = w.ownerDocument.createRange(), { flow } = this;
    range.selectNodeContents(w);
    const where = { ...(at.side ? this.whereInCompare(w, at, '') : this.where(w.firstChild, 0)), range, tongue: { lang, zh: w.dataset.from, book: flow.pack.code === lang } };
    // 例句：書本身就是那種語言時用原文，不然用換好的那一句
    if (!where.tongue.book) where.text = where.shown = [...s.childNodes].map((n) => (n.nodeName === 'GR-MIX' ? ` ${n.textContent} ` : n.textContent)).join('');
    this.show(range, where, tr`單字`);
    this.both(where, range, w.textContent);
    this.fill(w.textContent, where, true);
    return true;
  }

  /** 單頁看中文：點哪一句就帶出那一句的原文。回傳有沒有出卡片。 */
  chinese(e) {
    const at = this.flow.reads && e.target.closest('gr-s:not(.gr-gap)') ? caretAt(e) : null, where = at && this.where(at.node, at.offset);
    if (!where?.zh) return false;
    this.original(where.hit, { text: where.text, zh: where.range.toString(), range: where.range, where });
    return true;
  }

  /** 左右是改寫和中文、看不到原文時：這一句的原文，跟中文那一頁上的位置。看得到原文、還沒翻好就回傳 null。 */
  sourceOf(hit) {
    const { flow } = this;
    if (!hit || !flow.cmp.on || !flow.settings.compare_source || flow.settings.compare_left === 'original' || flow.settings.compare_right === 'original') return null;
    const all = flow.cmp.find2(hit), there = (x) => flow.foreign(x.side), other = (x) => x.side !== hit.side; // 放在譯文旁邊；兩頁都是譯文、或都是改寫，就放在沒有點的那一頁
    const zh = all.find((x) => there(x) && other(x)) ?? all.find(there) ?? all.find(other);
    if (!zh || all.length < 2 || !all.every((x) => x.made)) return null;
    const range = zh.el.ownerDocument.createRange();
    range.selectNodeContents(zh.el);
    return { text: flow.original(hit).text, zh: zh.el.textContent, range };
  }
  /** 整句的卡片，內容是原文：中文就在旁邊，不用再寫一次。 */
  original(hit, source) {
    const where = source.where ?? this.whereInCompare(this.flow.cmp.find2(hit).find((x) => x.side === hit.side).el, hit, '');
    this.show(source.range, { range: source.range }, tr`原文`, true);
    if (source.where) this.light('gr-sentence', source.range); else this.both({ hit }, null);
    this.zhText = source.zh;
    const acts = el('div', 'gr-acts');
    acts.append(icon('bang', tr`回報`, () => this.report(acts, where)));
    this.node.append(el('div', 'gr-sm', tr`原文`), el('div', 'gr-ctx', bookText(source.text)), acts);
    this.keep(acts, where);
    this.place();
  }

  selection(sel) {
    const range = sel.getRangeAt(0).cloneRange(), text = said(sel, range);
    if (!readable(text)) return;
    const start = range.startContainer.nodeType === 3 ? range.startContainer : null;
    const where = start ? this.where(start, range.startOffset) : { text, shown: text, before: '', level: '', cfi: '', range };
    if (where?.zh) return; // 選到的是譯文
    this.show(range, { ...where, range }, tr`選到的範圍`);
    this.fill(text, where, false);
  }

  sentence(e) {
    const at = caretAt(e);
    if (!at || this.chinese(e)) return;
    const where = this.where(at.node, at.offset);
    if (!where?.text || !readable(where.text)) return;
    const source = this.sourceOf(where.hit);
    if (source) { this.original(where.hit, source); return; }
    if (this.flow.pack.same) return; // 書就是母語寫的：整句沒有東西要翻
    const mine = this.show(where.range, where, tr`整句`);
    this.both(where, where.range);
    this.zh = el('div', 'gr-ctx');
    this.zh.dataset.part = 'zh';
    const acts = el('div', 'gr-acts');
    acts.append(icon('bang', tr`回報`, () => this.report(acts, where)));
    this.node.append(this.zh, acts);
    this.keep(acts, where);
    this.askZh = () => this.ask(mine, this.zh, tr`翻譯中`, '/api/ask/sentence', { text: where.text, before: where.before });
    this.askZh();
    this.place();
  }

  /** 那一點在哪一句：原文、畫面上的那一句、位置。 */
  where(node, offset) {
    const { flow } = this, hit = flow.sentenceOf(node, offset), index = flow.ch.index;
    const cfi = (r) => { if (flow.inCompare(node)) return flow.cmp.cfiOf(node); const x = r.cloneRange(); x.collapse(true); return this.view.getCFI(index, x); };
    if (!hit) {
      const s = looseSentence(node, offset);
      return s && { text: s.text, shown: s.text, before: '', level: '', cfi: cfi(s.range), range: s.range };
    }
    if (flow.inCompare(node)) return this.whereInCompare(node, hit, cfi());
    const p = flow.ch.els[hit.i], span = spansOf(p)?.[hit.n], { text, before } = flow.original(hit), r = flow.rangeOf(hit);
    const made = span && !span.classList.contains('gr-gap'), code = made ? flow.codeOf(flow.kinds[0], p) : '', level = rewritten(code) ? code : '';
    return { text, before, hit, level, code, zh: translated(code), key: flow.ch.paras[hit.i].key, shown: level ? madeText(span) : text, cfi: cfi(r), range: r };
  }

  whereInCompare(node, hit, cfi) {
    const { flow } = this, one = flow.cmp.find2(hit).find((x) => x.side === hit.side), { text, before } = flow.original(hit), r = node.ownerDocument.createRange();
    r.selectNodeContents(one?.el ?? node);
    const made = !!one?.made, code = made && hit.side !== 'original' ? flow.codeOf(hit.side, flow.ch.els[hit.i]) : '', level = rewritten(code) ? code : '';
    return { text, before, hit, level, code, zh: translated(code), key: flow.ch.paras[hit.i].key, shown: level ? madeText(one.el) : text, cfi, range: r };
  }

  // ---- 單字卡的內容 ----
  async fill(word, where, auto, named = false) {
    const mine = this.now, { node, flow } = this, phrase = countWords(word) <= PHRASE_WORDS;
    const head = el('div', 'gr-row'), name = el('div', 'gr-head', word), tone = ipa('');
    head.append(name);
    const sound = phrase && speaker(word, where.tongue ? where.tongue.lang : this.flow.pack.say);
    if (sound) head.append(sound);
    this.zh = el('div', 'gr-ctx');
    this.zh.dataset.part = 'sense';
    const label = el('div', 'gr-sm'), dict = el('div', 'gr-sec'), simple = el('div', 'gr-sm'), book = el('div', 'gr-sec gr-row');
    label.hidden = simple.hidden = dict.hidden = true;
    dict.dataset.part = 'dict';
    simple.dataset.part = 'simple';
    node.append(head, tone, label, this.zh, simple, dict, book);
    this.wait(this.zh, phrase ? tr`查詢中` : tr`翻譯中`);
    this.place();

    // 看原文時點的字，改寫版換成了什麼
    const simpler = where.hit && !where.level && phrase && !where.tongue ? flow.simpler(where.hit) : '';
    const askZh = this.askZh = () => (where.tongue ? (delete this.zh.dataset.wait, this.zh.textContent = tr`這裡的意思：${where.tongue.zh}`, this.place()) : phrase
      ? this.ask(mine, this.zh, tr`查詢中`, '/api/ask/sense', { word, sentence: where.shown, simpler }).then((r) => {
        if (this.now !== mine || !r?.simple) return;
        simple.textContent = tr`簡單說法：${r.simple}`;
        simple.hidden = false;
        this.place();
      })
      : this.ask(mine, this.zh, tr`翻譯中`, '/api/ask/sentence', { text: word, before: where.before }));
    const save = { word, book_id: flow.bookId, title: flow.title, chapter: this.chapter, lang: flow.lang, ...(where.tongue && { tongue: where.tongue.lang }), cfi: where.cfi, sentence: where.text, shown: where.shown, level: where.level };
    const begin = performance.now();
    let found = null;
    if (phrase) {
      try { found = await api('GET', `/api/dict?w=${encodeURIComponent(word)}${where.tongue ? `&lang=${where.tongue.lang}` : this.flow.bookId ? `&book=${this.flow.bookId}` : `&lang=${this.flow.lang}`}`); } catch (e) { console.error('[gr] 查不了詞典', e); }
      if (this.now !== mine) return;
      const has = found && this.dictionary(dict, tone, found, auto);
      if (!has) { label.textContent = tr`模型解釋`; label.hidden = false; }
    }
    if (found?.name) { const row = el('div', 'gr-sec gr-row'); dict.after(row); this.nameRow(row, found.name); }
    this.bookRow(book, save, phrase);
    this.place();
    this.timer = setTimeout(() => {
      if (this.now !== mine) return;
      askZh();
      if (auto && flow.settings.auto_add && !named && !found?.proper) this.addWord(book, save);
    }, Math.max(0, auto ? DOUBLE_MS - (performance.now() - begin) : 0));
  }

  /** 詞典：先給最可能的那一條前 3 行，〔更多〕全部展開。回傳有沒有查到。 */
  dictionary(box, tone, found, parts) {
    const main = found.entries[0], same = found.entries.find((x) => !x.form) ?? main;
    const lines = [];
    if (main) {
      tone.textContent = same.ipa && !same.form ? `[${same.ipa}]` : '';
      for (const [i, x] of found.entries.entries()) {
        if (x.form) lines.push([tr`${x.word} 的${x.form}`, 'gr-sm', i, !tone.textContent && x.ipa]);
        else if (i && x.zh.length) lines.push([x.word, 'gr-sm', i]); // 母語不是中文時沒有解釋，只剩字本身就不列
        for (const z of x.zh) lines.push([dictText(z), '', i]);
      }
    } else if (parts) {
      for (const p of found.parts) if (p.entries[0]) lines.push([tr`${p.text}：${dictText(p.entries[0].zh[0])}`, '', 0]);
    }
    tone.hidden = !tone.textContent;
    if (!lines.length) return false;
    const list = el('ul', 'gr-def');
    let shown = 0;
    for (const [text, cls, i, sound] of lines) {
      const li = el('li', cls, text);
      if (sound) li.append(' ', ipa(sound));
      li.hidden = i > 0 || (!cls && ++shown > DICT_LINES);
      list.append(li);
    }
    box.append(list);
    const rest = [...list.children].filter((x) => x.hidden);
    if (rest.length) {
      const more = el('button', 'gr-link', tr`更多`);
      more.type = 'button';
      more.addEventListener('click', () => { for (const x of rest) x.hidden = false; more.remove(); this.place(); });
      box.append(more);
    }
    box.hidden = false;
    return !!main;
  }

  /** 點到人名：這本書的譯名，可以當場改。 */
  nameRow(row, who, note = '', undo = null) {
    const mine = this.now, { bookId } = this.flow, again = (...a) => { if (this.now === mine) { this.nameRow(row, ...a); this.place(); } };
    const act = async (what, said) => { try { const r = await namesDo(bookId, what); again({ ...who, said: r.names.find((n) => n.name === who.name)?.said ?? '' }, said(r), r.change); } catch (e) { again(who, e.message); } };
    const edit = () => {
      const input = el('input', 'gr-input'), save = () => act({ do: 'set', name: who.name, said: input.value }, (r) => (input.value.trim() ? swapped(r.n) : tr`翻譯時再決定`));
      Object.assign(input, { value: who.said, maxLength: 60, autocomplete: 'off', placeholder: tr`譯名` });
      input.setAttribute('aria-label', tr`${who.name} 的譯名`);
      input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); save(); } });
      row.replaceChildren(input, btn(tr`儲存`, save));
      this.place();
      input.focus();
    };
    row.dataset.part = 'name';
    row.replaceChildren(el('span', 'gr-sm', note || (who.said ? tr`人名 ${who.name}，譯名 ${who.said}` : tr`人名 ${who.name}，還沒有譯名`)), undo ? btn(tr`復原`, () => act({ do: 'undo', change: undo }, () => tr`已經換回來了`)) : btn(tr`改譯名`, edit));
  }

  /** 整句卡片的〔收藏〕：在右下角，跟單字卡的〔加入〕同一個位置；收藏過的同一格換成〔移除〕，左邊寫「已收藏」。 */
  keep(acts, where) {
    const mine = this.now, { flow } = this, say = el('span', 'gr-sm'), end = el('div', 'gr-end'), who = { text: where.text, book_id: flow.bookId, lang: flow.lang };
    say.setAttribute('role', 'status');
    const show = (text, b) => { if (this.now !== mine) return; say.textContent = text; end.replaceChildren(...(text ? [say] : []), b); this.place(); };
    const add = btn(tr`收藏`, async () => {
      try {
        const { id } = await api('POST', '/api/sentences', { ...who, title: flow.title, chapter: this.chapter, cfi: where.cfi, level: where.level || flow.level || '', shown: where.level ? where.shown : '', key: where.key ?? '', n: where.hit?.n ?? null, zh: this.zhText ?? '' });
        kept(id);
      } catch (e) { console.error('[gr] 沒有收藏', e); show(tr`沒有存到`, add); }
    });
    const kept = (id) => show(tr`已收藏`, btn(tr`移除`, async () => {
      try { await api('POST', '/api/sentences/state', { ids: [id], do: 'remove' }); show('', add); } catch (e) { show(e.message, add); }
    }));
    end.append(add);
    acts.append(end);
    api('POST', '/api/sentences/look', who).then(({ id }) => { if (id) kept(id); }).catch((e) => console.error('[gr] 查不到收藏過沒有', e));
  }

  bookRow(row, save, phrase) {
    const add = btn(tr`加入`, () => this.addWord(row, save));
    if (!phrase) setOff(add, true, tr`單詞本只收 ${PHRASE_WORDS} 個字以內的`);
    row.replaceChildren(el('span', 'gr-sm', phrase ? tr`單詞本` : tr`太長了，單詞本不收`), add);
  }
  async addWord(row, save, again = null) {
    const mine = this.now, note = (text, b) => { if (this.now === mine) { row.replaceChildren(el('span', 'gr-sm', text), b); this.place(); } };
    try {
      if (again) await api('POST', `/api/words/${again.id}/restore`);
      const got = again ?? await api('POST', '/api/words', save);
      note(got.clicks > 1 ? tr`已加入單詞本，點過 ${got.clicks} 次` : tr`已加入單詞本`, btn(tr`移除`, async () => {
        try {
          await api('DELETE', `/api/words/${got.id}`);
          note(tr`已移除`, btn(tr`加回來`, () => this.addWord(row, save, got)));
        } catch (e) { note(e.message, btn(tr`重試`, () => this.addWord(row, save, got))); }
      }));
    } catch (e) {
      console.error('[gr] 沒有加入單詞本', e);
      note(tr`沒有存到單詞本`, btn(tr`重試`, () => this.addWord(row, save, again)));
    }
  }

  // ---- 問模型 ----
  wait(line, text) { line.textContent = text; line.dataset.wait = ''; }
  async ask(mine, line, waiting, url, body) {
    this.wait(line, waiting);
    this.unready = false;
    try {
      const r = await api('POST', url, { ...body, book_id: this.flow.bookId, lang: this.flow.lang });
      if (this.now !== mine) return null;
      if (r.zh) { line.textContent = homeText(r.zh); delete line.dataset.wait; } else this.wait(line, tr`模型沒有回答`);
      this.zhText = r.zh;
      this.place();
      return r;
    } catch (e) {
      if (this.now !== mine || e.code === 'superseded') return null;
      this.unready = this.engine?.state !== 'ready';
      this.wait(line, this.unready ? NOT_READY : e.message);
      this.place();
      return null;
    }
  }
  /** 模型的狀態變了：卡片還開著、剛才沒問到的，再問一次。 */
  setEngine(engine) {
    const was = this.engine?.state;
    this.engine = engine;
    if (this.open && this.unready && engine.state === 'ready' && was !== 'ready') this.askZh?.();
  }

  report(acts, where) {
    const mine = this.now, note = el('input', 'gr-input');
    note.placeholder = tr`哪裡不對（可以不寫）`;
    note.setAttribute('aria-label', tr`哪裡不對`);
    note.maxLength = 500;
    const send = async () => {
      try {
        await api('POST', '/api/feedback', { kind: 'report', level: where.code || where.level || this.flow.level, key: where.zh || where.level ? where.key : '', sentence: where.hit?.n, book_id: this.flow.bookId,
          note: note.value.trim(), text: where.text, zh: this.zhText ?? '' });
        if (this.now === mine) acts.replaceChildren(el('span', 'gr-sm', tr`已經記下來了`));
      } catch (e) {
        console.error('[gr] 回報沒有存到', e);
        if (this.now === mine) acts.append(el('span', 'gr-sm gr-is-bad', tr`沒有存到`));
      }
    };
    note.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); send(); } });
    acts.replaceChildren(note, btn(tr`送出`, send));
    this.place();
    note.focus();
  }

  // ---- 放在哪裡 ----
  show(anchor, where, label, wide = false) {
    this.close();
    this.node.replaceChildren(icon('close', tr`關閉`, () => this.close()));
    this.node.setAttribute('aria-label', label);
    this.node.classList.toggle('read-source', wide);
    this.node.hidden = false;
    this.zhText = '';
    this.unready = false;
    this.spot = { anchor, keep: where?.range ?? anchor, wide };
    this.now = {};
    return this.now;
  }
  rects(range) {
    const f = range.startContainer.ownerDocument.defaultView.frameElement?.getBoundingClientRect() ?? { left: 0, top: 0 }; // 短文就在這一頁上，沒有框
    return [...range.getClientRects()].filter((r) => r.width).map((r) => ({ left: r.left + f.left, right: r.right + f.left, top: r.top + f.top, bottom: r.bottom + f.top }));
  }
  /** 對照時那個字在哪一欄。 */
  column(range) {
    const n = range.startContainer, c = (n.nodeType === 1 ? n : n.parentElement)?.closest('gr-cell');
    if (!c) return null;
    const f = c.ownerDocument.defaultView.frameElement.getBoundingClientRect(), r = c.getBoundingClientRect();
    return { left: r.left + f.left, right: r.right + f.left };
  }
  /** 字的下方，放不下就上方，不蓋住那一句。位置一開始就定好，內容變多只往外長。 */
  place() {
    this.put(this.node, this.spot);
    if (!this.peek.hidden) this.put(this.peek, this.peekSpot);
  }
  /** spot：anchor 對著哪個字、keep 不能蓋住的句子、wide 寬的那種。對照時不超出那一欄，左右兩張才不會疊在一起。 */
  put(node, spot) {
    const vw = document.documentElement.clientWidth, vh = innerHeight, on = this.rects(spot.anchor)[0], cell = this.column(spot.anchor);
    if (!on) return;
    node.style.maxHeight = 'none';
    node.style.maxWidth = spot.wide && cell ? `min(${Math.floor(cell.right - cell.left)}px, ${SOURCE_W}px)` : '';
    const w = node.offsetWidth, h = node.offsetHeight, inside = cell && cell.right - cell.left >= w ? cell : { left: EDGE_PX, right: vw - EDGE_PX };
    const left = Math.round(Math.max(inside.left, Math.min(spot.wide ? Math.min(...this.rects(spot.keep).map((r) => r.left)) : (on.left + on.right) / 2 - w / 2, inside.right - w)));
    node.style.left = `${left}px`;
    // 內容長到放不下就重新挑一邊；滑鼠已經在卡片裡時不換，按到一半會跑掉
    if (!spot.side || (spot.side.room < h && !node.matches(':hover'))) {
      // 跟卡片左右有重疊的那幾行才會被蓋到；別頁的不算
      const near = this.rects(spot.keep).filter((r) => r.right > left && r.left < left + w && r.bottom > 0 && r.top < vh);
      const lines = near.length ? near : [on], low = Math.max(...lines.map((r) => r.bottom)), high = Math.min(...lines.map((r) => r.top));
      const sides = [['below', low], ['above', high], ['below', on.bottom], ['above', on.top]]
        .map(([way, y]) => ({ way, y, room: (way === 'below' ? vh - y : y) - GAP_PX - EDGE_PX }));
      const clear = sides.slice(0, 2), first = !spot.side && !spot.wide; // 前兩個不蓋住那一句
      spot.side = ((first && (clear.find((s) => s.room >= Math.max(h, ROOM_H)) ?? clear.sort((a, b) => b.room - a.room).find((s) => s.room >= h))) || sides.find((s) => s.room >= h)) ?? sides.reduce((a, b) => (b.room > a.room ? b : a));
    }
    const { way, y, room } = spot.side;
    node.style.maxHeight = `${Math.floor(room)}px`;
    node.style.top = way === 'below' ? `${Math.round(y + GAP_PX)}px` : 'auto';
    node.style.bottom = way === 'above' ? `${Math.round(vh - y + GAP_PX)}px` : 'auto';
  }
}
