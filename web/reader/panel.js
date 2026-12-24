// 閱讀頁的設定面板：分類、單頁／對照與英文／中文的切換、搜尋。
// 閱讀器先照它原本的分組做好全部控制項，arrange() 把它們搬進這裡的分類；我們自己的設定由 setup.js 填進同一批分類。
// 分類照「使用者想改什麼」分，不照程式分。怎麼決定的、每個想法該去哪一類，寫在 docs/設定分類.md，tests/test_panel.py 照那份檢查。
import { btn, el, seg } from '/ui/gr-ui.js';
import { type } from './type.js';

const NAMES = {
  gr_text: '文字', gr_layout: '版面', gr_color: '顏色',
  gr_turn: '翻頁', gr_show: '顯示與隱藏', gr_keys: '快速鍵',
  gr_simple: '改寫與翻譯', gr_words: '查字',
  gr_profile: '設定檔', gr_more: '其他',
};
export const LINES = ['gr_color', 'gr_keys', 'gr_words'];
const MODE = { single: '單頁', compare: '對照' }, LANG = { en: '英文', zh: '中文' };
/** 閱讀器原本的名稱把說明也塞在裡面、又偏術語：改成短的名稱，說明放在下面。 */
const RENAME = {
  fontSize: ['大小(%)'], letterSpacing: ['字距(em)'], lineSpacing: ['行距(倍)'], justify: ['左右對齊'], hyphenate: ['長單字換行時斷開'],
  disableLigatures: ['關掉連字', '字型會自動換掉整個詞（簡轉繁字型）的，不要關。'],
  convertS2T: ['簡體書轉成繁體', '只轉書原本的字，單頁和對照都算。'],
  horizontalSizeMode: ['左右'], verticalSizeMode: ['上下'], columns: ['分欄'], maxColumnCount: ['最多幾欄'], columnGapPx: ['欄與欄的間距(px)'],
  leftRightPadding: ['左右留白(px)'], topBottomPadding: ['上下留白(px)'], targetContentWidthPx: ['文字區寬度(px)'], targetContentHeightPx: ['文字區高度(px)'],
  customTextColor: ['文字顏色'], customBackgroundColor: ['背景顏色', '開關關掉，就用書自己的顏色。'],
  flow: ['一頁一頁翻，還是往下捲', '往下捲的時候只有一欄。'], preferBookDirection: ['書有標示方向時照書的'], reverseTapZones: ['左右翻頁對調'],
  preciseAnchorAlign: ['停在原本的字', '切換全螢幕、縮放視窗、改排版之後，頁首還是同一個字。'],
  tapZoneEnabled: ['點左右兩側翻頁'], tapZoneWidthPx: ['點擊區多寬(px)'], tapZoneVisible: ['顯示左右點擊區', '半透明的色塊。關掉就看不到，點了一樣會翻頁。'],
  pageFlipAnimColor: ['翻頁時閃一下箭頭', '讓你知道往哪邊翻了。'], pageFlipDebounceMs: ['防止連翻兩頁(ms)', '翻頁後這段時間內再翻不算。'],
  autoHideToolbar: ['工具列自動收起來', '3 秒沒動就收起來；滑鼠移到上下邊緣，或點一下那裡就出現。'],
  cursorAutoHideEnabled: ['滑鼠不動時藏起游標'], cursorAutoHideDelaySeconds: ['幾秒沒動才藏(秒)'], showBookmarkHighlights: ['在書裡標出書籤的摘錄'],
  uiLanguage: ['閱讀器的介面語言', '換了要重新整理才生效。'],
};
/** 使用者可能會打的別的說法。左邊是設定的代號，我們自己的設定用畫面上的名稱。 */
const ALSO = {
  font: '字體 上傳字型 楷體 明體', fontSize: '字級 字太小 字太大 放大 縮小', letterSpacing: '間距 太擠 太開', lineSpacing: '間距 太擠 太開 行高', justify: '兩端對齊 靠左 切齊', hyphenate: '連字號 斷字',
  disableLigatures: '詞彙替換', convertS2T: '簡轉繁 繁體 簡體', horizontalSizeMode: '寬度 太寬 邊距 每行幾個字 留白', verticalSizeMode: '高度 邊距 留白', maxColumnCount: '兩欄 雙欄', leftRightPadding: '邊距', topBottomPadding: '邊距',
  flow: '捲動 滾動 分頁', preferBookDirection: '直書', reverseTapZones: '反了 左右相反 反轉', tapZoneEnabled: '點擊區', tapZoneWidthPx: '兩側 太寬 蓋到字 擋住', tapZoneVisible: '提示 隱藏 藏起來 色塊 半透明 翻頁區', pageFlipAnimColor: '動畫 特效', pageFlipDebounceMs: '滾輪 翻太多頁 翻太快',
  autoHideToolbar: '擋住 上面那一排 隱藏', cursorAutoHideEnabled: '擋住 隱藏', customTextColor: '字色 太黑', customBackgroundColor: '底色 太亮 太白 護眼 夜間 深色', scheme: '主題 深色 暗色 夜間 護眼 太亮', uiLanguage: '英文介面 language',
  翻頁方向: '反了 右翻 左翻 直書', 左邊: '左頁 交換 原文 中文 改寫', 右邊: '右頁 交換 原文 中文 改寫', 左右對調: '交換 反了', 原文調淡: '太搶眼 變淡 顏色', 中間空隙: '欄距 間距 太擠', 左右邊距: '留白', 上下邊距: '留白', 左邊佔: '比例 寬度 一樣寬',
  難度: '太難 太簡單 級數 英檢', 空閒時: '背景 整本 先做好', 點單字: '生字', 句子標記: '藍底 底色', 換模型: '顯示卡 下載 記憶體 金鑰 多少錢 價格 token openai gemini', 模型: '顯示卡 下載 calibre 費用', 加入書籤: '快捷鍵', 往左: '快捷鍵 方向鍵', 往右: '快捷鍵 方向鍵', 更簡單: '快捷鍵', 更難: '快捷鍵', 開關對照: '快捷鍵', 換成改寫: '快捷鍵', 文字書: '備份 整套', 閱讀頁怎麼操作: '操作說明 教學',
};

export const nameOf = (key) => NAMES[key];

const textOf = (e) => e.textContent.replace(/\s+/g, ' ').trim();

export class Panel {
  LINES = LINES;
  nameOf = nameOf;
  boxes = {};     // 分類 → 給 setup.js 放東西的地方
  nodes = [];     // 要跟著深淺色的
  flow = null;    // 改寫接上之後才有
  onOpen = [];

  arrange(ctx) {
    Object.assign(this, ctx);
    const { sections, nav, wrap, begin } = ctx, old = sections.splice(0);
    const from = Object.fromEntries(old.map(({ key, group }) => [key, group.querySelector('.cwfm-group-body')]));
    nav.replaceChildren();
    for (const { group } of old) group.remove();
    const to = {};
    for (const key of Object.keys(NAMES)) to[key] = begin(key);
    const own = (key, where = 'append') => { const n = el('div', 'gr read-set'); to[key][where](n); this.nodes.push(n); return n; };
    const move = (key, ...what) => { for (const x of what) to[key].append(...(typeof x === 'string' ? [...from[x].childNodes] : [x])); };
    const field = (name) => { const f = wrapOf(from, name); if (!f) throw new Error(`設定面板找不到 ${name}`); return f; };

    // ---- 文字 ----
    ctx.panel.classList.add('gr-dress');
    this.nodes.push(ctx.panel);
    this.rename(from);
    // 左右點擊區蓋到字的提醒：調寬度的地方、調單頁留白的地方各一個（對照的在 boxes.compare），內容由 setup.js 填
    this.wide = ['tapZoneWidthPx', 'horizontalSizeMode'].map((name) => { const n = el('div', 'gr read-set'); field(name).after(n); this.nodes.push(n); return n; });
    const top = own('gr_text');
    move('gr_text', 'group_font', 'group_typography');
    this.convert = el('div', 'read-convert');
    this.convert.append(...from.group_convert.childNodes);
    to.gr_text.append(this.convert);
    this.boxes.textEnd = own('gr_text');

    // ---- 版面 ----
    const flowField = field('flow'), sheet = own('gr_layout');
    this.single = el('div');
    this.single.append(...[...from.group_layout.childNodes].filter((n) => n !== flowField));
    const blank = el('div', 'gr read-set');
    this.nodes.push(blank);
    blank.append(this.link('改成往下捲', '翻頁', 'gr_turn', 'flow'), el('h4', 'gr-t-sec read-part', '補空白頁'));
    this.single.append(blank, ...from.group_page_insert.childNodes);
    this.boxes.compare = el('div', 'gr read-set');
    this.nodes.push(this.boxes.compare);
    to.gr_layout.append(this.single, this.boxes.compare);

    // ---- 其他分類 ----
    move('gr_color', 'group_color');
    this.boxes.colorEnd = own('gr_color');
    move('gr_turn', flowField, 'group_page_turn', field('pageFlipDebounceMs'));
    own('gr_show').append(this.link('左右點擊區', '翻頁', 'gr_turn', 'tapZoneVisible'));
    move('gr_show', field('autoHideToolbar'), field('cursorAutoHideEnabled'), field('cursorAutoHideDelaySeconds'), field('showBookmarkHighlights'));
    move('gr_keys', 'group_keybindings');
    this.boxes.keys = own('gr_keys');
    this.boxes.simple = own('gr_simple');
    this.boxes.words = own('gr_words');
    move('gr_profile', 'group_theme');
    this.boxes.moreTop = own('gr_more');
    move('gr_more', 'group_reading_behavior', 'group_language', 'group_about');
    const left = Object.entries(from).filter(([, b]) => [...b.children].length);
    if (left.length) console.error('[gr] 這些設定沒有搬到新的分類', left.map(([k]) => k));

    this.heads(top, sheet);
    this.searchBox();
    const { onSettingsPanelOpen: open } = window.__cwfm;
    window.__cwfm.onSettingsPanelOpen = () => { open(); this.opened(); };
    this.pick(this.seen());
  }

  rename(from) {
    const colors = [...from.group_color.querySelectorAll('.cwfm-field')].slice(-2), sizes = [...from.group_layout.querySelectorAll('.cwfm-field-boxed')];
    from.group_font.querySelector('.cwfm-field').dataset.setting = 'font';
    from.group_color.querySelector('.cwfm-field').dataset.setting = 'scheme';
    [colors[0].dataset.setting, colors[1].dataset.setting] = ['customTextColor', 'customBackgroundColor'];
    [sizes[0].dataset.setting, sizes[1].dataset.setting, sizes[2].dataset.setting] = ['horizontalSizeMode', 'verticalSizeMode', 'columns'];
    from.group_page_turn.querySelector('.cwfm-color-control-wrap').closest('.cwfm-field').dataset.setting = 'pageFlipAnimColor';
    for (const [name, [title, hint]] of Object.entries(RENAME)) {
      const f = wrapOf(from, name), label = f?.querySelector('label');
      if (!label) { console.error('[gr] 設定面板找不到', name); continue; }
      label.textContent = title;
      if (!hint) continue;
      f.querySelector('.cwfm-field-hint')?.remove();
      f.append(el('div', 'cwfm-field-hint read-hint', hint));
    }
  }

  // ---- 單頁／對照、英文／中文 ----
  heads(top, sheet) {
    const mode = (v) => this.pick([v, this.now[1]]), lang = (v) => this.pick([this.now[0], v]);
    const make = (options, label, on) => { const s = seg(Object.entries(options), Object.keys(options)[0], on); s.node.setAttribute('aria-label', label); return s; };
    this.modes = [make(MODE, '單頁還是對照', mode), make(MODE, '單頁還是對照', mode)];
    this.langs = make(LANG, '內容的語言', lang);
    this.notes = [top, sheet].map((box, k) => {
      const row = el('div', 'gr-row read-which'), note = el('div', 'gr-row read-here'), said = el('div', 'gr-sm');
      const go = btn('切過去', () => this.goThere());
      row.append(this.modes[k].node, ...(k ? [] : [this.langs.node]));
      note.append(said, go);
      box.classList.add('read-head');
      box.append(row, note);
      return { said, go };
    });
  }
  /** 畫面上現在是哪一種：[單頁還是對照, 語言]。 */
  seen() {
    const { flow } = this, view = flow ? (flow.mode === 'compare' ? 'compare' : 'single') : type.view;
    if (!flow || type.chinese) return [view, type.chinese ? 'zh' : 'en'];
    if (view === 'single') return [view, flow.mode === 'zh' ? 'zh' : 'en'];
    return [view, this.langsIn(view).includes(this.now?.[1]) ? this.now[1] : this.langsIn(view)[0]];
  }
  /** 畫面上那一種看得到哪些語言。 */
  langsIn(view) {
    const { flow } = this;
    if (!flow || type.chinese) return [this.seen()[1]];
    if (view === 'single') return [flow.mode === 'zh' ? 'zh' : 'en'];
    const { compare_left: a, compare_right: b } = flow.settings;
    return ['en', 'zh'].filter((l) => [a, b].some((x) => (x === 'zh') === (l === 'zh')));
  }
  pick([view, lang]) {
    this.now = [view, lang];
    const group = `${view}_${lang}`;
    if (type.editing !== group) { type.edit(this.settings, group); this.reread(); }
    for (const m of this.modes) m.set(view);
    this.langs.set(lang);
    this.single.hidden = view !== 'single';
    this.boxes.compare.hidden = view !== 'compare';
    this.convert.hidden = lang !== 'zh';
    this.show();
    this.wrap.dispatchEvent(new CustomEvent('gr:pick'));
  }
  /** 說明現在改的看不看得到。 */
  show() {
    const [view, lang] = this.now, there = view === this.seen()[0];
    const tell = ({ said, go }, ok, what) => {
      const small = view === 'compare' && this.flow?.narrow, stuck = view === 'compare' && this.flow?.blocked;
      said.textContent = ok ? '正在看的就是這一種，改了馬上看得到。' : small ? '視窗要更寬才能對照，可以先在這裡改好。' : stuck ? '這本書不能對照，可以先改好給別本用。' : `現在畫面上沒有${what}，切過去才看得到。`;
      go.hidden = ok || !!small || !!stuck || !this.flow;
    };
    tell(this.notes[0], there && this.langsIn(view).includes(lang), `${MODE[view]}的${LANG[lang]}`);
    tell(this.notes[1], there, MODE[view]);
  }
  goThere() {
    const { flow } = this, [view, lang] = this.now;
    if (view === 'single') flow.setMode(lang === 'zh' ? 'zh' : flow.other === 'zh' ? 'rewrite' : flow.other);
    else {
      flow.setMode('compare');
      if (!this.langsIn('compare').includes(lang)) flow.setSide('right', lang === 'zh' ? 'zh' : 'original');
    }
    this.show();
  }
  opened() {
    this.find.value = '';
    this.search();
    this.pick(this.seen());
    this.select('gr_text');
    for (const fn of this.onOpen) fn();
  }

  // ---- 到另一個分類 ----
  /** 一列字，點了就到那一項。 */
  link(text, where, key, name) {
    const row = el('div', 'gr-row'), b = el('button', 'gr-link', `在「${where}」`);
    b.type = 'button';
    b.addEventListener('click', () => this.go(key, () => this.wrap.querySelector(`[data-setting="${name}"]`)));
    row.append(el('span', '', text), b);
    return row;
  }
  go(key, find, view) {
    if (view) this.pick([view, this.now[1]]);
    this.select(key);
    const e = find?.();
    if (!e) return;
    e.scrollIntoView({ block: 'center' });
    e.classList.remove('read-found');
    void e.offsetWidth; // 連點兩次也要再閃一次
    e.classList.add('read-found');
    e.addEventListener('animationend', () => e.classList.remove('read-found'), { once: true });
  }

  // ---- 搜尋 ----
  searchBox() {
    const box = el('div', 'gr read-search'), input = this.find = el('input', 'gr-input');
    this.nodes.push(box);
    input.type = 'search';
    input.placeholder = '找設定';
    input.setAttribute('aria-label', '找設定');
    this.found = el('div', 'read-results');
    this.found.setAttribute('role', 'status');
    this.found.hidden = true;
    box.append(input, this.found);
    this.nav.prepend(box);
    input.addEventListener('input', () => this.search());
    box.addEventListener('keydown', (e) => {
      const all = [input, ...this.found.querySelectorAll('button')], at = all.indexOf(document.activeElement);
      if (e.key === 'Escape' && input.value) { input.value = ''; this.search(); input.focus(); } else if (e.key === 'Escape') return;
      else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') all[Math.min(all.length - 1, Math.max(0, at + (e.key === 'ArrowDown' ? 1 : -1)))].focus();
      else if (e.key === 'Enter' && document.activeElement === input) all[1]?.click();
      else { e.stopPropagation(); return; }
      e.preventDefault();
      e.stopPropagation();
    });
  }
  /** 所有設定：{ name, key 哪一類, node, view 只有單頁或對照才有, words 找得到它的字 }。 */
  items() {
    const out = [];
    for (const { key, group } of this.sections) {
      const seen = new Set();
      for (const row of group.querySelectorAll('.cwfm-field,.gr-row')) {
        if (row.closest('.read-head') || row.querySelector('button.gr-link') || row.parentElement.closest('.gr-row')) continue;
        const own = row.matches('.gr-row') ? row.firstElementChild : row.querySelector('label,.cwfm-keychip');
        const name = own && textOf(own).replace(/\(.*\)$/, '');
        if (!name || seen.has(name)) continue;
        seen.add(name);
        if (row.matches('.gr-row') && row.firstElementChild.matches('.gr-sm')) continue; // 還原、套用
        const code = row.dataset.setting, first = { font: '字型', scheme: '配色' }[code] ?? (key === 'gr_profile' ? '設定檔' : '');
        const view = this.single.contains(row) ? 'single' : this.boxes.compare.contains(row) ? 'compare' : '';
        const also = Object.entries(ALSO).filter(([k]) => k === code || name.startsWith(k)).map(([, v]) => v).join(' ');
        out.push({ name: first || name, key, node: row, view, lang: this.convert.contains(row) ? 'zh' : '', words: `${first || name} ${also} ${NAMES[key]}`.toLowerCase() });
      }
    }
    return out;
  }
  search() {
    const want = this.find.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    for (const n of this.nav.children) if (!n.contains(this.find)) n.hidden = want.length > 0;
    this.found.hidden = !want.length;
    if (!want.length) { this.found.replaceChildren(); return; }
    const got = this.items().filter((x) => want.every((w) => x.words.includes(w)));
    got.sort((a, b) => b.name.toLowerCase().startsWith(want[0]) - a.name.toLowerCase().startsWith(want[0]));
    this.found.replaceChildren(...got.map((x) => {
      const b = el('button', 'read-hit');
      b.type = 'button';
      b.append(el('span', '', x.name), el('span', 'gr-sm', NAMES[x.key] + (x.view ? `・${MODE[x.view]}` : '')));
      b.addEventListener('click', () => { if (x.lang) this.pick([this.now[0], x.lang]); this.go(x.key, () => x.node, x.view); });
      return b;
    }), ...(got.length ? [] : [el('div', 'gr-sm gr-pad', '找不到，換個說法試試。')]));
  }
}
const wrapOf = (from, name) => Object.values(from).map((b) => b.querySelector(`[data-setting="${name}"]`)).find(Boolean);
