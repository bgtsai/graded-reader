// 複習用的文字：單字卡、短文的內容與翻譯照閱讀的字型、大小、行距顯示；按鈕、說明不變。
// 使用者在複習頁〔文字〕改過的只記在設定 review_type（{en: {fontSize…}, zh: {…}}，沒改的那幾項繼續跟著閱讀），不寫回閱讀的設定。
// 樣子在 gr-ui.css 的 gr-text，這裡只給它數值。
import { btn, el, seg, setOff, stepper } from '/ui/gr-ui.js';
import { locale, tr } from '/ui/text.js';
import { MIN_WIDTH } from './reader/compare.js';
import { BUILTIN, DENSE_SCRIPT, KEYS, Type } from './reader/type.js';

const FONTS_MS = 1500; // 字型最多等多久才畫：太久就先用一般的字
const SIZE = { min: 70, max: 300, step: 5 }, LINE = { min: 100, max: 500, step: 10, unit: 100 }; // 範圍跟閱讀的設定面板一樣
const KIND = { ttf: 'truetype', otf: 'opentype', woff: 'woff', woff2: 'woff2' };
const SAMPLE = { en: 'Nobody opened the green door.', zh: '沒有人打開那扇綠色的門。' };
const groupOf = (lang) => (DENSE_SCRIPT.test(lang ?? '') ? 'zh' : 'en');
const copy = (x) => JSON.parse(JSON.stringify(x));

/** 這個元素裡是要讀的內容（不是介面）：照那種文字的排版。big＝單字、標題，大一階。 */
export function worded(node, lang = locale, big = false) {
  node.lang = lang;
  node.classList.add('gr-text');
  node.classList.toggle('gr-text-zh', groupOf(lang) === 'zh');
  node.classList.toggle('gr-text-big', big);
  return node;
}

/** 沒調過排版的裝置：跟閱讀器第一次打開時算的一樣（mod 的 cwfmFirstRunDefaults 與 DEFAULT_SETTINGS，make_reader.py 改過平板的字級）。
    閱讀器整包才拿得到它自己的那一份，所以在這裡再算一次；tests/test_story.py 會跟真的閱讀器比。 */
export function firstLook() {
  const short = Math.min(screen.width, screen.height) || Math.min(innerWidth, innerHeight), touch = matchMedia('(pointer: coarse)').matches;
  const sized = (width, chars) => Math.max(SIZE.min, Math.min(SIZE.max, Math.round(width / (chars * 1.2) / 16 * 10) * 10));
  const fontSize = !touch ? sized(Math.min(short - 240, 760), 23) : short >= 600 ? 180 : sized(short - 32, 16);
  return { fontFamily: '', fontSize, letterSpacing: 0, lineSpacing: 1.5, justify: true, hyphenate: true, disableLigatures: true };
}

/** 閱讀時西文、中日韓各是什麼樣子：最近讀的那一本用的設定檔；平常用對照就拿對照那兩組。 */
export function readingLook({ reader = {}, mode }, last, type = new Type()) {
  const all = copy(reader ?? {}), themes = Array.isArray(all.savedThemes) ? all.savedThemes : [];
  type.migrate({ savedThemes: themes });
  const find = (ref) => (ref === 'builtin:text' ? {} : themes.find((t) => `theme:${t.id}` === ref)?.values);
  const got = find(all.bookSettings?.[last]?.profile) ?? find(all.newBookProfile?.text) ?? {}, fresh = {};
  type.fresh(Object.assign(fresh, firstLook()));
  const view = mode === 'compare' && innerWidth >= MIN_WIDTH ? 'compare' : 'single';
  return Object.fromEntries(['en', 'zh'].map((g) => [g, { ...fresh.grType[`${view}_${g}`], ...got.grType?.[`${view}_${g}`] }]));
}

/** 上傳的字型存在這個瀏覽器裡（閱讀器的 cwfm-fonts）。還沒有那個資料庫時要建成跟它一樣的，不然閱讀器之後會打不開。 */
const uploaded = (id) => new Promise((done) => {
  const open = indexedDB.open('cwfm-fonts', 1);
  open.onupgradeneeded = () => open.result.createObjectStore('fonts', { keyPath: 'id' });
  open.onerror = () => done(null);
  open.onsuccess = () => {
    const ask = open.result.transaction('fonts', 'readonly').objectStore('fonts').get(id);
    ask.onsuccess = () => { open.result.close(); done(ask.result ?? null); };
    ask.onerror = () => { open.result.close(); done(null); };
  };
});

export class Letters {
  /** page：數值放在哪個元素上；save(改過的)：存起來。 */
  constructor(page, save) {
    Object.assign(this, { page, save, at: 'en', own: {}, faces: el('style') });
    this.type = new Type();
    Object.assign(this.type, { book: 'en', home: 'zh' }); // 兩組都要
    document.head.append(this.faces);
    this.panel();
  }
  /** 讀到設定（第一次、從別的分頁切回來）。 */
  use(values, last) {
    this.reading = readingLook(values, last, this.type);
    this.fonts = Array.isArray(values.reader?.uploadedFonts) ? values.reader.uploadedFonts : [];
    this.own = copy(values.review_type ?? {});
    this.button.hidden = false;
    this.fill();
    return this.apply();
  }
  get changed() { return Object.values(this.own).some((g) => g && Object.keys(g).length); }
  look(group) {
    const own = this.own[group] ?? {};
    return { ...this.reading[group], ...Object.fromEntries(KEYS.filter((k) => typeof own[k] === typeof this.reading[group][k]).map((k) => [k, own[k]])) };
  }
  /** 換上去。回傳字型拿到了沒（最多等 FONTS_MS）。 */
  apply() {
    const looks = { en: this.look('en'), zh: this.look('zh') }, { style } = this.page;
    for (const [g, t] of Object.entries(looks)) {
      const set = { font: t.fontFamily && `${JSON.stringify(t.fontFamily)},var(--gr-face)`, size: `${16 * t.fontSize / 100}px`, line: t.lineSpacing, space: `${t.letterSpacing}em`, align: t.justify ? 'justify' : 'start',
        break: t.hyphenate ? 'auto' : 'manual', liga: t.disableLigatures ? 'none' : 'normal', feat: t.disableLigatures ? '"liga" 0,"dlig" 0,"clig" 0,"ccmp" 0' : 'normal' };
      for (const [k, v] of Object.entries(set)) if (v === '') style.removeProperty(`--gr-${g}-${k}`); else style.setProperty(`--gr-${g}-${k}`, v);
    }
    const mine = this.turn = (this.turn ?? 0) + 1;
    const got = this.type.faces({ grType: { single_en: looks.en, single_zh: looks.zh }, uploadedFonts: this.fonts }, uploaded, KIND)
      .then((css) => { if (mine === this.turn && this.faces.textContent !== css) this.faces.textContent = css; })
      .catch((e) => console.error('[gr] 字型拿不到', e));
    return Promise.race([got, new Promise((r) => setTimeout(r, FONTS_MS))]);
  }

  // ---- 〔文字〕 ----
  panel() {
    this.node = el('section', 'gr-box v-letters');
    this.node.hidden = true;
    this.node.setAttribute('aria-label', tr`複習用的文字`);
    this.button = btn(tr`文字`, () => { this.node.hidden = !this.node.hidden; this.button.setAttribute('aria-expanded', String(!this.node.hidden)); });
    this.button.setAttribute('aria-expanded', 'false');
    this.button.hidden = true; // 設定讀到才有東西可以調
    const which = seg([['en', tr`西文`], ['zh', tr`中日韓`]], this.at, (v) => { this.at = v; this.fill(); });
    which.node.setAttribute('aria-label', tr`哪一種文字`);
    this.sample = el('div', 'v-sample');
    this.sample.dataset.user = ''; // 範例是那種文字本身，不跟著母語換
    this.font = el('select', 'gr-input gr-w3');
    this.font.setAttribute('aria-label', tr`字型`);
    this.font.addEventListener('change', () => this.set('fontFamily', this.font.value));
    this.size = stepper(SIZE, 100, (v) => this.set('fontSize', v), tr`大小(%)`);
    this.line = stepper(LINE, 150, (v) => this.set('lineSpacing', v / LINE.unit), tr`行距(倍)`);
    this.said = el('div', 'gr-sm');
    this.said.setAttribute('role', 'status');
    this.back = btn(tr`跟閱讀一樣`, () => { this.own = {}; this.fill(); this.apply(); this.save(this.own); }, { wide: true });
    const row = (...x) => { const r = el('div', 'gr-row'); r.append(...x); return r; };
    this.node.append(row(el('h2', 'gr-t-sec', tr`複習用的文字`), which.node), this.sample, row(el('span', '', tr`字型`), this.font), row(el('span', '', tr`大小(%)`), this.size.node), row(el('span', '', tr`行距(倍)`), this.line.node), row(this.said, this.back));
  }
  fill() {
    const t = this.look(this.at), names = [...new Set([...BUILTIN, ...this.fonts].map((f) => f.name).concat(t.fontFamily || []))];
    this.font.replaceChildren(new Option(tr`不指定`, ''), ...names.map((n) => new Option(n, n)));
    this.font.value = t.fontFamily;
    this.size.set(t.fontSize);
    this.line.set(Math.round(t.lineSpacing * LINE.unit));
    this.sample.textContent = SAMPLE[this.at];
    worded(this.sample, this.at);
    this.told();
  }
  told() {
    this.said.textContent = this.changed ? tr`只用在複習，閱讀的設定不變。` : tr`現在跟閱讀一樣。`;
    setOff(this.back, !this.changed, tr`現在就跟閱讀一樣`);
  }
  set(key, value) {
    const own = { ...this.own[this.at], [key]: value };
    if (value === this.reading[this.at][key]) delete own[key]; // 調回一樣的＝繼續跟著閱讀
    this.own = { ...this.own, [this.at]: own };
    if (!Object.keys(own).length) delete this.own[this.at];
    this.told();
    this.apply();
    this.save(this.own);
  }
}
