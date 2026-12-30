// 字的排版：單頁／對照 × 西文／中日韓，四組各記各的（字型、大小、字距、行距、對齊、斷字、連字）。
// 存在閱讀器設定的 grType，跟著設定檔走。閱讀器自己的 settings.fontSize 這些只是「設定面板正在改的那一組」的工作區：
// 它的滑桿、字型標籤都讀寫那裡，要套用或存檔時才抄回 grType（sync），所以控制項不用重寫。
import { locale } from '/ui/text.js';
import { homeTag } from '../hanzi.js';

export const KEYS = ['fontFamily', 'fontSize', 'letterSpacing', 'lineSpacing', 'justify', 'hyphenate', 'disableLigatures'];
/** 內建的字型（build/make_fonts.py）。畫面用到才去拿，瀏覽器會自己存著：中文一個檔 5 MB 上下，英文四個檔一共不到 0.5 MB。
    斜體、粗體有自己的檔：沒有的話瀏覽器會把正的字硬拉斜。 */
const four = (name, file) => ({ name, files: [['Regular', 400, 'normal'], ['Italic', 400, 'italic'], ['Bold', 700, 'normal'], ['BoldItalic', 700, 'italic']].map(([k, weight, style]) => ({ file: `${file}-${k}.woff2`, look: `font-weight:${weight};font-style:${style};` })) });
// 中英文都有的等寬字型。斜體只有西文，斜體裡的中文用正的那一檔
const WEST = 'unicode-range:U+0-2E7F;', EAST = 'unicode-range:U+2E80-10FFFF;';
const MAPLE = [['Regular', 400], ['Bold', 700]].flatMap(([k, w]) => [
  { file: `JetBrainsMapleMono-${k}.woff2`, look: `font-weight:${w};font-style:normal;` },
  { file: `JetBrainsMapleMono-${k}.woff2`, look: `font-weight:${w};font-style:italic;${EAST}` },
  { file: `JetBrainsMapleMono-${k === 'Bold' ? 'BoldItalic' : 'Italic'}-Latin.woff2`, look: `font-weight:${w};font-style:italic;${WEST}` }]);
export const BUILTIN = [{ name: '霞鶩文楷', files: [{ file: 'LXGWWenKaiTC-Regular.woff2', look: '' }] }, four('TeX Gyre Schola', 'TeXGyreSchola'), four('Source Serif 4', 'SourceSerif4'), { name: 'JetBrains Maple Mono', files: MAPLE }];
// 沒有自己選過字型時用的。grType.font 記做到第幾次，每一種只幫他換一次：n＝第幾次開始有預設，was＝第 n 次給的、後來換掉的那一種
/** 中日韓的語言用 zh 那一組，其他用 en 那一組（存的名稱是以前只有英文書、中文翻譯時取的）。 */
export const DENSE_SCRIPT = /^(zh|yue|ja|ko)\b/i;
const FIRST = { zh: { font: '霞鶩文楷', n: 1 }, en: { font: 'Source Serif 4', n: 2, was: 'TeX Gyre Schola' } };
const LAST = 3;
export const GROUPS = ['single_en', 'single_zh', 'compare_en', 'compare_zh'];
const DENSE = { letterSpacing: 0.2, lineSpacing: 1.8, hyphenate: false }; // 中日韓文要疏一點才好讀，英文加字距反而會散開
const SANS = () => (homeTag() === 'zh-Hans' ? '"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif' : '"Microsoft JhengHei","PingFang TC","Noto Sans CJK TC",sans-serif');
const pick = (from) => Object.fromEntries(KEYS.filter((k) => from[k] !== undefined).map((k) => [k, from[k]]));

export class Type {
  builtin = BUILTIN;
  view = 'single';   // 畫面上是單頁還是對照
  book = 'en';       // 書的文字用哪一組
  home = DENSE_SCRIPT.test(locale) ? 'zh' : 'en'; // 翻譯用哪一組
  editing = 'single_en';
  more = [];         // 畫面上的翻譯還有哪幾組（翻成別種語言時）
  /** 這種語言的字用哪一組；沒寫＝跟書一樣。 */
  groupOf(lang) { return lang ? (DENSE_SCRIPT.test(lang) ? 'zh' : 'en') : this.book; }
  #live = null;      // 工作區現在對應到哪一份 grType；換成另一份（切換設定檔、還原）就要重新讀出來
  #fonts = null;

  /** 舊設定只有一組值：四組都先照它，更新後看起來跟原本一樣。 */
  migrate(settings) {
    for (const { values } of settings.savedThemes ?? []) {
      if (values && !values.grType) values.grType = Object.fromEntries(GROUPS.map((g) => [g, pick(values)]));
      if (values) this.#first(values.grType);
    }
  }
  /** 內建字型出來以前的設定：沒選過的換成新的預設，只做一次，之後自己選「不指定」就照他的。 */
  #first(grType) {
    const done = grType.font ?? 0;
    for (const g of GROUPS) {
      const { font, n, was } = FIRST[g.slice(-2)], t = grType[g];
      if (done < n) t.fontFamily ||= font; else if (done < LAST && was && t.fontFamily === was) t.fontFamily = font;
    }
    grType.font = LAST;
  }
  /** 閱讀器照這台裝置算出來的預設（英文）→ 四組預設。 */
  fresh(base) { base.grType = Object.fromEntries(GROUPS.map((g) => [g, { ...pick(base), ...(g.endsWith('zh') ? DENSE : {}) }])); this.#first(base.grType); }

  sync(settings) {
    const { grType } = settings;
    if (!grType) return;
    if (this.#live !== grType) { this.load(settings); return; }
    Object.assign(grType[this.editing], pick(settings));
    this.#renamed(settings);
  }
  load(settings) {
    this.#live = settings.grType;
    this.#fonts = null;
    Object.assign(settings, settings.grType[this.editing]);
    this.#renamed(settings);
  }
  edit(settings, group) {
    this.sync(settings);
    this.editing = group;
    this.load(settings);
  }
  /** 上傳的字型改名或刪掉時，沒有正在改的那幾組也要跟著。 */
  #renamed(settings) {
    const now = new Map((settings.uploadedFonts ?? []).map((f) => [f.id, f.name]));
    for (const [id, was] of this.#fonts ?? []) {
      const name = now.get(id) ?? '';
      if (name !== was) for (const g of GROUPS) if (settings.grType[g].fontFamily === was) settings.grType[g].fontFamily = name;
    }
    this.#fonts = now;
  }

  of(settings, lang, view = this.view) { return settings.grType[`${view}_${lang}`]; }
  /** 書自己的內容用哪一組。 */
  base(settings) { return this.of(settings, this.book); }

  /** make(設定)＝閱讀器原本產生樣式的函式。翻譯的段落另外加一份，字級是相對於書原本那一段的比例。 */
  css(settings, make) {
    this.sync(settings);
    const base = this.base(settings);
    return `${make({ ...settings, ...base })}\n${['en', 'zh'].map((g) => this.#foreign(base, this.of(settings, g), g)).join('\n')}`;
  }
  /** 翻譯的段落（gr-zh）照那種語言那一組排；哪一組寫在 data-gr-set。 */
  #foreign(base, zh, group) {
    const me = `.gr-zh[data-gr-set=${group}]`, font = zh.fontFamily ? JSON.stringify(zh.fontFamily) : base.fontFamily && group === 'zh' ? SANS() : '';
    const text = `letter-spacing:${zh.letterSpacing}em!important;text-align:${zh.justify ? 'justify' : 'start'}!important;font-variant-ligatures:${zh.disableLigatures ? 'none' : 'normal'}!important;font-feature-settings:${zh.disableLigatures ? '"liga" 0,"dlig" 0,"clig" 0,"ccmp" 0' : 'normal'}!important`;
    // 裡面那一層要是區塊：排在外層的行裡的話，外層那個字級也佔行高，行距會忽大忽小（外層行高改成 0，WebKit 偶爾會整段疊在一起）。標題的行高照書的
    return `${me}{${text}}
${me} gr-p{display:block;font-size:${zh.fontSize / base.fontSize}em!important;${text}}
${me}:not(h1,h2,h3,h4,h5,h6) gr-p{line-height:${zh.lineSpacing}!important}
${font ? `${me} gr-p,${me} gr-p *,${me}::first-letter{font-family:${font}!important}` : ''}`;
  }
  /** 畫面上用到的上傳字型。load(編號)＝從瀏覽器裡拿出檔案。 */
  async faces(settings, load, formats) {
    const names = new Set([...new Set([this.book, this.home, ...this.more])].map((g) => this.of(settings, g).fontFamily)), out = [];
    for (const f of (settings.uploadedFonts ?? []).filter((x) => names.has(x.name))) out.push(await this.#face(f, load, formats));
    for (const f of BUILTIN) if (names.has(f.name) && !(settings.uploadedFonts ?? []).some((x) => x.name === f.name)) out.push(await this.#builtin(f));
    return out.join('\n');
  }
  async #builtin({ name, files }) {
    const all = await Promise.all(files.map(async ({ file, look }) => {
      // 先整個拿到再套用：直接寫網址的話，字會晚一步才換，換的時候整頁重排。同一個檔同時要兩次也只拿一次
      if (!this.#cache.has(file)) this.#cache.set(file, fetch(`/web/fonts/${file}`).then(async (r) => r.ok && `src:url(${URL.createObjectURL(await r.blob())}) format("woff2")`).catch(() => ''));
      const src = await this.#cache.get(file);
      if (!src) { this.#cache.delete(file); console.error('[gr] 拿不到內建的字型', file); return ''; }
      return `@font-face{font-family:${JSON.stringify(name)};${look}${src}}`;
    }));
    return all.join('\n');
  }
  #cache = new Map();
  async #face({ id, name }, load, formats) {
    if (!this.#cache.has(id)) {
      const got = await load(id);
      if (!got) { console.error('[gr] 找不到上傳的字型', name); return ''; }
      let s = '';
      const bytes = new Uint8Array(got.data), PART = 0x8000;
      for (let i = 0; i < bytes.length; i += PART) s += String.fromCharCode(...bytes.subarray(i, i + PART));
      const kind = formats[got.format] ?? 'truetype';
      this.#cache.set(id, `src:url(data:font/${kind};base64,${btoa(s)}) format("${kind}")`);
    }
    return `@font-face{font-family:${JSON.stringify(name)};${this.#cache.get(id)}}`;
  }
}
export const type = new Type();
