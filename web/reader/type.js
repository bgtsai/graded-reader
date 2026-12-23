// 字的排版：單頁／對照 × 英文／中文，四組各記各的（字型、大小、字距、行距、對齊、斷字、連字）。
// 存在閱讀器設定的 grType，跟著設定檔走。閱讀器自己的 settings.fontSize 這些只是「設定面板正在改的那一組」的工作區：
// 它的滑桿、字型標籤都讀寫那裡，要套用或存檔時才抄回 grType（sync），所以控制項不用重寫。
export const KEYS = ['fontFamily', 'fontSize', 'letterSpacing', 'lineSpacing', 'justify', 'hyphenate', 'disableLigatures'];
export const GROUPS = ['single_en', 'single_zh', 'compare_en', 'compare_zh'];
const CHINESE = { letterSpacing: 0.2, lineSpacing: 1.8, hyphenate: false }; // 中文要疏一點才好讀，英文加字距反而會散開
const SANS = '"Microsoft JhengHei","PingFang TC","Noto Sans CJK TC",sans-serif';
const pick = (from) => Object.fromEntries(KEYS.filter((k) => from[k] !== undefined).map((k) => [k, from[k]]));

export class Type {
  view = 'single';   // 畫面上是單頁還是對照
  chinese = false;   // 書本來就是中文：原文也照中文那一組排
  editing = 'single_en';
  #live = null;      // 工作區現在對應到哪一份 grType；換成另一份（切換設定檔、還原）就要重新讀出來
  #fonts = null;

  /** 舊設定只有一組值：四組都先照它，更新後看起來跟原本一樣。 */
  migrate(settings) {
    for (const { values } of settings.savedThemes ?? []) if (values && !values.grType) values.grType = Object.fromEntries(GROUPS.map((g) => [g, pick(values)]));
  }
  /** 閱讀器照這台裝置算出來的預設（英文）→ 四組預設。 */
  fresh(base) { base.grType = Object.fromEntries(GROUPS.map((g) => [g, { ...pick(base), ...(g.endsWith('zh') ? CHINESE : {}) }])); }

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
  base(settings) { return this.of(settings, this.chinese ? 'zh' : 'en'); }

  /** make(設定)＝閱讀器原本產生樣式的函式。中文段落另外加一份，字級是相對於書原本那一段的比例。 */
  css(settings, make) {
    this.sync(settings);
    const base = this.base(settings), zh = this.of(settings, 'zh');
    const font = zh.fontFamily ? JSON.stringify(zh.fontFamily) : base.fontFamily ? SANS : '';
    const text = `letter-spacing:${zh.letterSpacing}em!important;text-align:${zh.justify ? 'justify' : 'start'}!important;font-variant-ligatures:${zh.disableLigatures ? 'none' : 'normal'}!important;font-feature-settings:${zh.disableLigatures ? '"liga" 0,"dlig" 0,"clig" 0,"ccmp" 0' : 'normal'}!important`;
    // 裡面那一層要是區塊：排在外層的行裡的話，外層那個字級也佔行高，行距會忽大忽小（外層行高改成 0，WebKit 偶爾會整段疊在一起）。標題的行高照書的
    return `${make({ ...settings, ...base })}
.gr-zh{${text}}
.gr-zh gr-p{display:block;font-size:${zh.fontSize / base.fontSize}em!important;${text}}
.gr-zh:not(h1,h2,h3,h4,h5,h6) gr-p{line-height:${zh.lineSpacing}!important}
${font ? `.gr-zh gr-p,.gr-zh gr-p *,.gr-zh::first-letter{font-family:${font}!important}` : ''}`;
  }
  /** 畫面上用到的上傳字型。load(編號)＝從瀏覽器裡拿出檔案。 */
  async faces(settings, load, formats) {
    const names = new Set([this.base(settings), this.of(settings, 'zh')].map((t) => t.fontFamily)), out = [];
    for (const f of (settings.uploadedFonts ?? []).filter((x) => names.has(x.name))) out.push(await this.#face(f, load, formats));
    return out.join('\n');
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
