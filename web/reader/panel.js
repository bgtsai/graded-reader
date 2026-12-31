// 閱讀頁的設定面板：分類、單頁／對照與語言的切換、搜尋，以及閱讀器的設定（字型、版面、顏色、翻頁、快速鍵、設定檔）。
// 控制項全部是設計系統的元件，不用閱讀器自己畫的；閱讀器只給 mod（make_reader.py 的 buildSettingsPanel）：設定的物件、存、套用。改寫、查字這些由 setup.js 填進同一批分類。
// 分類照「使用者想改什麼」分，不照程式分。怎麼決定的、每個想法該去哪一類，寫在 docs/設定分類.md，tests/test_panel.py 照那份檢查。
import { btn, el, seg, setOff, sides, stepper, toggle } from '/ui/gr-ui.js';
import { askName, finder, ink, kits, pointOut, settingsIn, side, slider, sure, tags } from '/ui/gr-form.js';
import { tr } from '/ui/text.js';
import { HOME } from '../hanzi.js';
import { langName } from '../two.js';
import { dropFont, fontOf, keepFont } from './fonts.js';
import { keyName } from './labels.js';
import { SAMPLE, WEST } from './sets.js';
import { BUILTIN, type } from './type.js';

const NAMES = {
  gr_text: tr`文字`, gr_layout: tr`版面`, gr_color: tr`顏色`,
  gr_turn: tr`翻頁`, gr_show: tr`顯示與隱藏`, gr_keys: tr`快速鍵`,
  gr_simple: tr`改寫與翻譯`, gr_words: tr`查字`,
  gr_profile: tr`設定檔`, gr_more: tr`關於`,
};
const LINES = new Set(['gr_color', 'gr_keys', 'gr_words']); // 這幾類後面有一條線
export const MODE = { single: tr`單頁`, compare: tr`對照` };
export const LANG = { en: tr`西文`, zh: tr`中日韓` }; // 字型照文字分，不照哪一種語言分
/** 閱讀器原本的名稱把說明也塞在裡面、又偏術語：改成短的名稱，說明放在下面。 */
const RENAME = {
  fontSize: [tr`大小(%)`], letterSpacing: [tr`字距(em)`], lineSpacing: [tr`行距(倍)`], justify: [tr`左右對齊`], hyphenate: [tr`長單字換行時斷開`],
  disableLigatures: [tr`關掉連字`, tr`字型會自動換掉整個詞（簡轉繁字型）的，不要關。`],
  horizontalSizeMode: [tr`左右`], verticalSizeMode: [tr`上下`], columns: [tr`分欄`], maxColumnCount: [tr`最多幾欄`], columnGapPx: [tr`欄與欄的間距(px)`],
  leftRightPadding: [tr`左右留白(px)`], topBottomPadding: [tr`上下留白(px)`], targetContentWidthPx: [tr`文字區寬度(px)`], targetContentHeightPx: [tr`文字區高度(px)`],
  customTextColor: [tr`文字顏色`], customBackgroundColor: [tr`背景顏色`, tr`開關關掉，就用書自己的顏色。`],
  flow: [tr`一頁一頁翻，還是往下捲`, tr`往下捲的時候只有一欄。`], preferBookDirection: [tr`書有標示方向時照書的`], reverseTapZones: [tr`左右翻頁對調`],
  preciseAnchorAlign: [tr`停在原本的字`, tr`切換全螢幕、縮放視窗、改排版之後，頁首還是同一個字。`],
  tapZoneEnabled: [tr`點左右兩側翻頁`], tapZoneWidthPx: [tr`點擊區多寬(px)`], tapZoneVisible: [tr`顯示左右點擊區`, tr`半透明的色塊。關掉就看不到，點了一樣會翻頁。`],
  pageFlipAnimColor: [tr`翻頁時閃一下箭頭`, tr`讓你知道往哪邊翻了。`], pageFlipDebounceMs: [tr`防止連翻兩頁(ms)`, tr`翻頁後這段時間內再翻不算。`],
  autoHideToolbar: [tr`工具列自動收起來`, tr`3 秒沒動就收起來；滑鼠移到上下邊緣，或點一下那裡就出現。`],
  cursorAutoHideEnabled: [tr`滑鼠不動時藏起游標`], cursorAutoHideDelaySeconds: [tr`幾秒沒動才藏(秒)`], showBookmarkHighlights: [tr`在書裡標出書籤的摘錄`],
};
/** 使用者可能會打的別的說法。左邊是設定的代號，我們自己的設定用畫面上的名稱。 */
const ALSO = {
  font: tr`字體 上傳字型 楷體 明體`, fontSize: tr`字級 字太小 字太大 放大 縮小`, letterSpacing: tr`間距 太擠 太開`, lineSpacing: tr`間距 太擠 太開 行高`, justify: tr`兩端對齊 靠左 切齊`, hyphenate: tr`連字號 斷字`,
  disableLigatures: tr`詞彙替換`, horizontalSizeMode: tr`寬度 太寬 邊距 每行幾個字 留白`, verticalSizeMode: tr`高度 邊距 留白`, maxColumnCount: tr`兩欄 雙欄`, leftRightPadding: tr`邊距`, topBottomPadding: tr`邊距`,
  flow: tr`捲動 滾動 分頁`, preferBookDirection: tr`直書`, reverseTapZones: tr`反了 左右相反 反轉`, tapZoneEnabled: tr`點擊區`, tapZoneWidthPx: tr`兩側 太寬 蓋到字 擋住`, tapZoneVisible: tr`提示 隱藏 藏起來 色塊 半透明 翻頁區`, pageFlipAnimColor: tr`動畫 特效`, pageFlipDebounceMs: tr`滾輪 翻太多頁 翻太快`,
  autoHideToolbar: tr`擋住 上面那一排 隱藏`, cursorAutoHideEnabled: tr`擋住 隱藏`, customTextColor: tr`字色 太黑`, customBackgroundColor: tr`底色 太亮 太白 護眼 夜間 深色`, scheme: tr`主題 深色 暗色 夜間 護眼 太亮`, [tr`簡體或繁體`]: tr`簡轉繁 繁轉簡 轉換 簡中 繁中`,
  [tr`翻頁方向`]: tr`反了 右翻 左翻 直書`, [tr`左邊`]: tr`左頁 交換 原文 中文 改寫`, [tr`右邊`]: tr`右頁 交換 原文 中文 改寫`, [tr`左右對調`]: tr`交換 反了`, [tr`原文調淡`]: tr`太搶眼 變淡 顏色`, [tr`中間空隙`]: tr`欄距 間距 太擠`, [tr`左右邊距`]: tr`留白`, [tr`上下邊距`]: tr`留白`, [tr`左邊佔`]: tr`比例 寬度 一樣寬`,
  [tr`難度`]: tr`太難 太簡單 級數 英檢`, [tr`空閒時`]: tr`背景 整本 先做好`, [tr`點單字`]: tr`生字`, [tr`句子標記`]: tr`藍底 底色`, [tr`人名`]: tr`譯名 名字 怎麼翻 翻得不一樣`, [tr`換模型`]: tr`顯示卡 下載 記憶體 金鑰 多少錢 價格 token openai gemini`, [tr`模型`]: tr`顯示卡 下載 calibre 費用`, [tr`加入書籤`]: tr`快捷鍵`, [tr`往左`]: tr`快捷鍵 方向鍵`, [tr`往右`]: tr`快捷鍵 方向鍵`, [tr`更簡單`]: tr`快捷鍵`, [tr`更難`]: tr`快捷鍵`, [tr`開關對照`]: tr`快捷鍵`, [tr`換成改寫`]: tr`快捷鍵`, [tr`匯出設定`]: tr`備份 整套 帶到另一台 分享`, [tr`匯入設定`]: tr`還原備份 從另一台 搬過來`, [tr`閱讀頁怎麼操作`]: tr`操作說明 教學`, 'graded-reader': tr`版本 檢查更新 升級`,
};

export const nameOf = (key) => NAMES[key];
/** 一個設定在畫面上的名稱，不帶單位。 */
export const titleOf = (key) => RENAME[key][0].replace(/\s*\([^)]*\)$/, '');

const FONT_KINDS = ['ttf', 'otf', 'woff'], FONT_MAX = 200 * 1024 * 1024;

/** 閱讀器替它自己的控制項寫的樣子（輸入框加框線、名稱變小字）會蓋到我們的元件，整條拿掉。 */
const OLD = /\.cwfm-(?:panel (?:input|select|label|textarea|button|\.)|settings-panel|panel-body|panel-header|sec-|group|field|keychip|keylist|stepper|slider|color-|switch|checkbox|row|value-input|mag|cp-|newbook|prof|subhead|about|errlog|tut|toc|bm-|card|search|hit|hide|empty|chip|confirm|prompt|toast|preview|toolbar(?:-top)? button|nav-(?:group|btn|float))|^\s*\.cwfm-ok/;
export function dropOld() {
  for (const sheet of document.styleSheets) {
    if (sheet.href) continue;
    const clean = (list, owner) => { for (let i = list.length - 1; i >= 0; i--) { const r = list[i]; if (r.selectorText ? r.selectorText.split(',').every((x) => OLD.test(x)) : false) owner.deleteRule(i); else if (r.cssRules?.length && r.media) clean(r.cssRules, r); } };
    clean(sheet.cssRules, sheet);
  }
}

export class Panel {
  LANG = LANG;
  boxes = {};     // 分類 → 給 setup.js 放東西的地方
  nodes = [];     // 要跟著深淺色的
  rows = {};      // 設定的代號 → 控制項 { set, off }
  redraw = [];    // 設定從別處變了要重畫的
  flow = null;    // 改寫接上之後才有
  onOpen = [];

  /** 閱讀器叫這個拿面板。mod 是閱讀器那邊要用的東西，見 make_reader.py。 */
  build(mod) {
    const { settings: s } = mod;
    dropOld();
    Object.assign(this, { mod, settings: s, apply: mod.apply, profile: { values: mod.values }, fresh: mod.fresh });
    const { node, head } = side(tr`閱讀設定`, 'right', mod.close);
    this.panel = this.wrap = node;
    node.classList.add('cwfm-panel', 'cwfm-settings-panel'); // 閱讀器用這兩個名稱開關面板
    node.dataset.cwfmOwned = 'true';
    this.nodes.push(node);
    this.again = btn(tr`還原這次`, () => { mod.profiles.back(); }, { wide: true });
    this.again.title = tr`回到打開面板時的樣子`;
    head.lastChild.before(this.again);
    this.sides = sides({ node }, Object.entries(NAMES).flatMap(([k, name]) => (LINES.has(k) ? [[k, name], null] : [[k, name]])), 'gr_text');
    this.find = finder(this.sides.nav, tr`找設定`, () => this.items());
    const to = Object.fromEntries(Object.keys(NAMES).map((k) => [k, this.sides.pane(k)]));
    const box = (key, title) => { const b = el('div', to[key].children.length ? 'gr-sec' : ''); if (title) b.append(el('h4', 'gr-t-sec', title)); to[key].append(b); return b; };
    const own = (key) => { const b = el('div', to[key].children.length ? 'gr-sec' : ''); to[key].append(b); return b; };
    const wide = () => { const n = el('div'); (this.wide ??= []).push(n); return n; };

    // ---- 文字 ----
    const top = own('gr_text');
    this.boxes.sets = own('gr_text');
    this.fonts(box('gr_text', tr`字型`));
    const look = box('gr_text', tr`大小與間距`);
    this.slide(look, 'fontSize', { min: 70, max: 300, step: 5, usual: 100 });
    this.slide(look, 'letterSpacing', { min: -0.05, max: 0.5, step: 0.01, usual: 0 });
    this.slide(look, 'lineSpacing', { min: 1, max: 5, step: 0.1, usual: 1.5 });
    for (const k of ['justify', 'hyphenate', 'disableLigatures']) this.onOff(look, k);
    this.convert = this.boxes.convert = box('gr_text');
    this.boxes.textEnd = own('gr_text');

    // ---- 版面 ----
    const sheet = own('gr_layout');
    this.single = el('div');
    to.gr_layout.append(this.single);
    const part = (title) => { const b = el('div', this.single.children.length ? 'gr-sec' : ''); b.append(el('h4', 'gr-t-sec', title)); this.single.append(b); return b; };
    const { width, height } = mod.room, half = (n) => Math.max(20, Math.floor(n / 2)), whole = (n) => Math.max(50, Math.floor(n));
    const across = part(tr`左右`), down = part(tr`上下`), cols = part(tr`分欄`);
    this.sized(across, 'horizontalSizeMode', ['leftRightPadding', { min: 0, max: half(width) }], ['targetContentWidthPx', { min: 50, max: whole(width) }]);
    across.append(wide());
    this.sized(down, 'verticalSizeMode', ['topBottomPadding', { min: 0, max: half(height) }], ['targetContentHeightPx', { min: 50, max: whole(height) }]);
    this.count(cols, 'maxColumnCount', { min: 1, max: 4 });
    this.slide(cols, 'columnGapPx', { min: 0, max: 200, usual: 48 });
    cols.append(this.link(tr`改成往下捲`, tr`翻頁`, 'gr_turn', 'flow'));
    this.blank(part(tr`補空白頁`));
    this.boxes.compare = el('div');
    to.gr_layout.append(this.boxes.compare);

    // ---- 顏色 ----
    this.schemes(box('gr_color', tr`配色`));
    const paint = box('gr_color', tr`自己選`);
    for (const k of ['customTextColor', 'customBackgroundColor']) this.colour(paint, k, `${k}Enabled`);
    this.boxes.colorEnd = own('gr_color');

    // ---- 翻頁 ----
    const turn = box('gr_turn'), zone = box('gr_turn', tr`左右點擊區`);
    this.choose(turn, 'flow', [['paginated', tr`翻頁`], ['scrolled', tr`捲動`]]);
    this.choose(turn, 'pageDirection', [['ltr', tr`往左翻`], ['rtl', tr`往右翻`]], tr`翻頁方向`);
    this.dirNote = el('div', 'gr-sm');
    turn.append(this.dirNote);
    for (const k of ['preferBookDirection', 'reverseTapZones', 'preciseAnchorAlign']) this.onOff(turn, k);
    this.count(turn, 'pageFlipDebounceMs', { min: 0, max: 3000, step: 50 });
    this.onOff(zone, 'tapZoneEnabled');
    this.slide(zone, 'tapZoneWidthPx', { min: mod.narrowest, max: Math.floor(innerWidth / 2), step: 5 });
    zone.append(wide());
    this.onOff(zone, 'tapZoneVisible');
    this.colour(zone, 'pageFlipAnimColor', 'pageFlipAnimEnabled', mod.colors.auto);

    // ---- 顯示與隱藏 ----
    const show = box('gr_show');
    show.append(this.link(tr`左右點擊區`, tr`翻頁`, 'gr_turn', 'tapZoneVisible'));
    this.onOff(show, 'autoHideToolbar');
    this.onOff(show, 'cursorAutoHideEnabled');
    this.count(show, 'cursorAutoHideDelaySeconds', { min: 1, max: 30 });
    this.onOff(show, 'showBookmarkHighlights');

    // ---- 快速鍵、改寫、查字、設定檔、關於 ----
    this.keys(box('gr_keys', tr`翻頁與書籤`));
    for (const [name, key] of [['keys', 'gr_keys'], ['simple', 'gr_simple'], ['words', 'gr_words']]) this.boxes[name] = own(key);
    this.profiles(box('gr_profile', tr`用哪一個設定檔`));
    this.boxes.profile = own('gr_profile');
    this.boxes.about = own('gr_more');
    const more = box('gr_more', tr`閱讀器`), clear = btn(tr`清除`, async () => { if (await sure(tr`清除跳轉紀錄`, tr`這本書的〔上一個位置〕〔下一個位置〕會清空，不能復原。閱讀位置和書籤不受影響。`, tr`清除`)) window.__cwfm.clearNavHistory?.(); });
    this.row(more, tr`這本書的跳轉紀錄`, clear);
    this.row(more, tr`閱讀器版本`, el('span', 'gr-sm', `v${mod.version}`));
    this.boxes.moreTop = own('gr_more');

    this.heads(top, sheet);
    Object.assign(window.__cwfm, {
      onSettingsPanelOpen: () => { mod.profiles.begin(); this.opened(); },
      onSettingsPanelClose: () => { mod.profiles.end(); this.changed(); },
      refreshSettingsPanel: () => this.reread(),
      refreshProfileUI: () => this.changed(),
      pageFlipAnimRefresh: () => this.rows.pageFlipAnimColor.set(s.pageFlipAnimColor),
    });
    window.__cwfmRefreshColorUI = () => this.reread();
    node.addEventListener('gr:pick', () => this.changed());
    this.pick(this.seen());
    this.reread();
    return node;
  }

  // ---- 一列一項 ----
  row(parent, name, control, code) {
    const r = el('div', 'gr-row');
    if (code) r.dataset.setting = code;
    r.append(el('span', '', name), ...[control].flat());
    parent.append(r);
    if (code && RENAME[code]?.[1]) parent.append(el('div', 'gr-sm', RENAME[code][1]));
    return r;
  }
  /** 改了一項：存、套用、該停用的停用。 */
  put(key, v) {
    this.settings[key] = v;
    if (key === 'flow' && v === 'scrolled' && this.settings.verticalSizeMode === 'content') this.settings.verticalSizeMode = 'margin'; // 往下捲沒有「一頁多高」
    this.mod.keep();
    this.apply();
    this.locks();
  }
  keep(key, control) { this.rows[key] = control; return control; }
  slide(parent, key, how) { const c = this.keep(key, slider(how, this.settings[key], (v) => this.put(key, v), titleOf(key))); this.row(parent, RENAME[key][0], c.nodes, key).classList.add('gr-slide'); }
  count(parent, key, how) { const c = this.keep(key, stepper(how, this.settings[key], (v) => this.put(key, v), titleOf(key))); this.row(parent, RENAME[key][0], c.node, key); }
  onOff(parent, key) { const c = this.keep(key, toggle(this.settings[key] !== false && !!this.settings[key], (v) => this.put(key, v), titleOf(key))); this.row(parent, RENAME[key][0], c.node, key); }
  choose(parent, key, options, name = RENAME[key][0]) { const c = this.keep(key, seg(options, this.settings[key], (v) => this.put(key, v))); c.node.setAttribute('aria-label', name); this.row(parent, name, c.node, key); }
  /** 左右、上下各一塊：先選留白固定還是文字區固定，下面換成對應的那一支滑桿。 */
  sized(parent, key, margin, content) {
    const c = seg([['margin', tr`留白固定`], ['content', tr`文字區固定`]], this.settings[key], (v) => { this.put(key, v); show(); });
    c.node.classList.add('gr-full');
    c.node.dataset.setting = key;
    c.node.setAttribute('aria-label', titleOf(key));
    parent.append(c.node);
    for (const [k, how] of [margin, content]) this.slide(parent, k, how);
    const rows = [margin, content].map(([k]) => parent.querySelector(`[data-setting="${k}"]`)), show = () => rows.forEach((r, i) => { r.hidden = (this.settings[key] === 'content') !== !!i; });
    this.keep(key, { ...c, set: (v) => { c.set(v); show(); } });
  }
  colour(parent, key, on, auto) {
    const { settings: s } = this, sw = this.keep(on, toggle(!!s[on], (v) => { s[on] = v; this.touched(key); this.put(on, v); }, titleOf(key)));
    this.row(parent, RENAME[key][0], sw.node, key);
    const mode = { get now() { return s.colorPickerModeByKey?.[key]; }, keep: (m) => { (s.colorPickerModeByKey ??= {})[key] = m; this.mod.keep(); } };
    const c = this.keep(key, ink(s[key], (v) => { this.touched(key); this.put(key, v); }, titleOf(key), { mode, auto, onPreview: (v) => { s[key] = v; this.apply(); } }));
    parent.append(c.node);
  }
  /** 自己動過顏色，就不再是原本那一套配色。 */
  touched(key) { if (key !== 'pageFlipAnimColor') this.settings.activeColorTheme = null; }
  /** 現在沒有作用的停用，不藏起來。 */
  locks() {
    const { settings: s, rows } = this, scroll = s.flow === 'scrolled', one = tr`往下捲的時候只有一欄`, still = tr`往下捲的時候沒有作用`, noZone = scroll || !s.tapZoneEnabled, why = scroll ? still : tr`先打開「點左右兩側翻頁」`;
    rows.maxColumnCount.off(scroll, one);
    rows.columnGapPx.off(scroll || s.maxColumnCount <= 1, scroll ? one : tr`兩欄以上才有間距`);
    setOff(rows.verticalSizeMode.button('content'), scroll, still);
    rows.verticalSizeMode.set(s.verticalSizeMode);
    rows.tapZoneEnabled.off(scroll, still);
    for (const k of ['tapZoneWidthPx', 'tapZoneVisible', 'pageFlipAnimEnabled']) rows[k].off(noZone, why);
    rows.pageFlipAnimColor.off(noZone || !s.pageFlipAnimEnabled);
    for (const k of ['customTextColor', 'customBackgroundColor']) rows[k].off(!s[`${k}Enabled`]);
    rows.cursorAutoHideDelaySeconds.off(!s.cursorAutoHideEnabled, tr`先打開「滑鼠不動時藏起游標」`);
    const book = this.mod.bookDirection(), told = { ltr: tr`往左翻`, rtl: tr`往右翻` }, fixed = !!book && s.preferBookDirection !== false;
    rows.pageDirection.set(fixed ? book : s.pageDirection === 'rtl' ? 'rtl' : 'ltr');
    rows.pageDirection.off(fixed, tr`照書標示的方向`);
    this.dirNote.textContent = book ? tr`這本書標示的是${told[book]}。` : tr`這本書沒有標示翻頁方向。`;
  }
  /** 設定從別處變了（換設定檔、換排版的那一套）：全部重新畫。 */
  reread() {
    for (const [k, c] of Object.entries(this.rows)) if (this.settings[k] !== undefined) c.set(this.settings[k]);
    for (const fn of this.redraw) fn();
    this.locks();
    this.changed();
  }
  changed() { const on = this.mod.profiles.adjusted(); this.again.hidden = !on; this.kit?.draw(); }

  // ---- 字型 ----
  fonts(parent) {
    const { settings: s } = this, file = document.createElement('input');
    parent.dataset.setting = 'font';
    const use = (name) => { s.fontFamily = name; this.put('fontFamily', name); };
    const mine = () => [...(s.fontNameHistory ?? []).map((name) => ({ name, list: s.fontNameHistory })), ...(s.uploadedFonts ?? []).map((f) => ({ name: f.name, list: s.uploadedFonts, f }))];
    file.type = 'file';
    file.accept = FONT_KINDS.map((k) => `.${k}`).join();
    file.hidden = true;
    const said = el('div', 'gr-sm gr-is-bad'), tell = (t = '') => { said.textContent = t; said.hidden = !t; };
    said.setAttribute('role', 'status');
    tell();
    const kit = kits({
      label: tr`字型`, two: true,
      all: () => [{ id: '', name: tr`不指定`, fixed: true }, ...BUILTIN.map(({ name }) => ({ id: name, name, fixed: true })), ...mine().filter((x) => !BUILTIN.some((b) => b.name === x.name)).map(({ name }) => ({ id: name, name }))]
        .map((x) => ({ ...x, sample: SAMPLE[this.now?.[1]] ?? WEST, dress: (e) => e.style.setProperty('--gr-set-font', x.id ? JSON.stringify(x.id) : 'inherit') })),
      used: () => s.fontFamily || '',
      choose: use,
      rename: (was, name) => { const { list, f } = mine().find((x) => x.name === was); if (f) f.name = name; else list[list.indexOf(was)] = name; use(name); },
      remove: async (name) => {
        const { list, f } = mine().find((x) => x.name === name), at = list.indexOf(f ?? name), data = f && await fontOf(f.id);
        list.splice(at, 1);
        if (f) await dropFont(f.id);
        use('');
        return async () => { list.splice(at, 0, f ?? name); if (data) await keepFont(data); use(name); };
      },
      move: (a, b) => { const all = mine(), { list } = all[a], from = all.findIndex((x) => x.list === list); if (all[b].list === list) { list.splice(b - from, 0, ...list.splice(a - from, 1)); this.mod.keep(); } },
      more: [[tr`打字型名稱`, async () => { const name = await askName(tr`字型名稱`, tr`例如 Georgia，這台裝置要裝了才有`, tr`使用`); if (!name) return false; if (!mine().some((x) => x.name === name)) (s.fontNameHistory ??= []).push(name); use(name); return false; }],
        [tr`上傳字型`, () => { file.click(); return false; }]],
    });
    file.addEventListener('change', async () => {
      const [f] = file.files, kind = f?.name.split('.').pop().toLowerCase();
      file.value = '';
      if (!f) return;
      if (!FONT_KINDS.includes(kind)) { tell(tr`只能用 TTF、OTF、WOFF 的字型檔。`); return; }
      if (f.size > FONT_MAX) { tell(tr`字型檔太大，要在 200 MB 以內。`); return; }
      try {
        const data = await f.arrayBuffer(), name = await this.mod.fonts.read(data, f.name), id = `cwfm-font-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
        await this.mod.fonts.keep(id, data, kind);
        (s.uploadedFonts ??= []).push({ id, fileName: f.name, format: kind, name });
        this.mod.keep();
        tell();
        kit.draw();
      } catch (e) { console.error('[gr] 上傳字型', e); tell(tr`這個字型檔讀不進來。`); }
    });
    parent.append(kit.node, file, said);
    this.redraw.push(kit.draw);
    this.wrap.addEventListener('gr:pick', () => { kit.forget(); kit.draw(); });
  }

  // ---- 配色 ----
  schemes(parent) {
    const { settings: s } = this, auto = { auto: tr`跟著系統`, light: tr`淺色`, dark: tr`深色`, sepia: tr`復古黃`, old_gold: tr`墨金` };
    parent.dataset.setting = 'scheme';
    const all = () => (s.savedColorSchemes ??= []), use = (id) => { if (this.mod.colors.fill(id)) { this.mod.keep(); this.apply(); this.reread(); } };
    const kit = kits({
      label: tr`配色`,
      all: () => [...Object.entries(auto).map(([id, name]) => ({ id, name, fixed: true, ...this.mod.colors.of(id) })), ...all().map((x) => ({ id: `scheme:${x.id}`, name: x.name, text: x.textColor, background: x.backgroundColor }))]
        .map((x) => ({ ...x, sample: SAMPLE.zh[0] + WEST[0], dress: (e) => { e.classList.add('gr-set-paint'); e.style.setProperty('--gr-set-ink', x.text); e.style.setProperty('--gr-set-paper', x.background); } })),
      used: () => s.activeColorTheme ?? '',
      choose: use,
      rename: (id, name) => { all().find((x) => `scheme:${x.id}` === id).name = name; this.mod.keep(); },
      remove: (id) => { const at = all().findIndex((x) => `scheme:${x.id}` === id), [x] = all().splice(at, 1); s.activeColorTheme = null; this.mod.keep(); return () => { all().splice(at, 0, x); use(id); }; },
      move: (a, b) => { all().splice(b, 0, ...all().splice(a, 1)); this.mod.keep(); },
      more: [[tr`另存一套`, () => { const id = `cwfm-scheme-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`; all().push({ id, name: tr`第 ${all().length + 1} 套`, textColor: s.customTextColor, backgroundColor: s.customBackgroundColor }); s.activeColorTheme = `scheme:${id}`; this.mod.keep(); return true; }]],
    });
    parent.append(kit.node);
    this.redraw.push(kit.draw);
    this.wrap.addEventListener('change', () => queueMicrotask(kit.draw));
    this.onOpen.push(kit.forget);
  }

  // ---- 設定檔 ----
  profiles(parent) {
    const { settings: s, mod: { profiles: p } } = this, saved = () => (s.savedThemes ??= []), fixed = { 'builtin:text': tr`文字書`, 'builtin:image': tr`圖片書` };
    parent.dataset.setting = 'profile';
    const every = () => [...Object.entries(fixed).map(([id, name]) => ({ id, name, fixed: true })), ...saved().map((x) => ({ id: `theme:${x.id}`, name: x.name }))];
    this.kit = kits({
      label: tr`設定檔`, two: true, note: tr`字型、版面、顏色、翻頁整組存在一起。改內建的會自動另存一份；這本書用哪一個會記住。`,
      all: () => every().map((x) => ({ ...x, sample: SAMPLE.zh[0] + WEST[0], dress: (e) => { const v = p.values(x.id); e.classList.add('gr-set-paint'); e.style.setProperty('--gr-set-ink', v.customTextColor); e.style.setProperty('--gr-set-paper', v.customBackgroundColor); } })),
      used: p.ref,
      choose: (id) => { p.use(id); news(); },
      rename: (id, name) => { saved().find((x) => `theme:${x.id}` === id).name = name; this.mod.keep(); news(); },
      remove: (id) => { const at = saved().findIndex((x) => `theme:${x.id}` === id), x = saved()[at], first = { ...s.newBookProfile }; p.drop(x.id); news(); return () => { saved().splice(at, 0, x); s.newBookProfile = first; p.use(id); news(); }; },
      move: (a, b) => { saved().splice(b, 0, ...saved().splice(a, 1)); this.mod.keep(); },
      more: [[tr`另存一份`, () => { p.add(tr`第 ${saved().length + 1} 份`); news(); return true; }]],
    });
    parent.append(this.kit.node);
    this.onOpen.push(this.kit.forget);
    const fresh = el('div', 'gr-sec'), picks = Object.entries({ text: tr`文字書`, image: tr`圖片書` }).map(([kind, name]) => {
      const pick = el('select', 'gr-input gr-w2');
      pick.setAttribute('aria-label', tr`新的${name}用哪一個`);
      pick.addEventListener('change', () => { s.newBookProfile = { ...s.newBookProfile, [kind]: pick.value }; this.mod.keep(); });
      return [kind, name, pick];
    });
    fresh.append(el('h4', 'gr-t-sec', tr`新的書用哪一個`));
    for (const [, name, pick] of picks) this.row(fresh, name, pick);
    parent.after(fresh);
    const news = () => { for (const [kind, , pick] of picks) { pick.replaceChildren(...every().map((x) => new Option(x.name, x.id))); pick.value = p.fresh(kind); } };
    this.redraw.push(news);
  }

  // ---- 補空白頁 ----
  blank(parent) {
    const { mod } = this, front = toggle(mod.blank.front(), (v) => window.__cwfm.setFrontInsert?.(v).catch((e) => console.error('[gr] 補空白頁', e)), tr`最前面補一頁`);
    this.row(parent, tr`最前面補一頁`, front.node);
    parent.append(el('div', 'gr-sm', tr`兩欄時封面自己一頁，後面跨頁的圖才對得起來。`));
    const go = btn('', () => Promise.resolve(window.__cwfm.toggleInsertHere?.()).then(look).catch((e) => console.error('[gr] 補空白頁', e)));
    this.row(parent, tr`這一頁前面補一頁`, go);
    const look = () => { const x = window.__cwfm.insertState?.() ?? { can: false, has: false }; go.textContent = x.has ? tr`移除` : tr`補一頁`; setOff(go, !x.can, tr`這裡不能補`); };
    mod.onMove(() => setTimeout(look));
    look();
    this.redraw.push(() => { front.set(mod.blank.front()); look(); });
  }

  // ---- 翻頁與書籤的快速鍵：每件事可以有好幾個 ----
  keys(parent) {
    const { settings: s } = this, told = el('div', 'gr-sm gr-is-warn'), warn = (t = '') => { told.textContent = t; told.hidden = !t; };
    const lists = { prev: [tr`往左翻頁`, () => s.pagingKeys.prev], next: [tr`往右翻頁`, () => s.pagingKeys.next], mark: [tr`加入書籤`, () => (s.bookmarkKeys = Array.isArray(s.bookmarkKeys) ? s.bookmarkKeys : [])] };
    const say = (combo) => combo.split('+').map((k) => (k === '' ? '+' : keyName(k))).join('+');
    told.setAttribute('role', 'status');
    warn();
    let stop = null;
    for (const [code, [name, list]] of Object.entries(lists)) {
      const box = el('div');
      this.row(parent, name, [], `keys_${code}`);
      parent.append(box);
      const draw = () => box.replaceChildren(tags(list().map(say), (i) => { list().splice(i, 1); this.mod.keep(); draw(); }, tr`新增`, (add) => {
        stop?.();
        warn();
        add.textContent = tr`按一個鍵`;
        const onKey = (e) => {
          e.preventDefault();
          e.stopPropagation();
          if (e.key === 'Escape') { stop(); return; }
          const combo = this.mod.combo(e);
          if (!combo) return;
          const other = Object.values(lists).find(([, l]) => l().includes(combo));
          if (other) warn(tr`「${say(combo)}」已經是${other[0]}，換一個。`); else { list().push(combo); this.mod.keep(); }
          stop();
        };
        const away = (e) => { if (!add.contains(e.target)) stop(); };
        stop = () => { removeEventListener('keydown', onKey, true); removeEventListener('pointerdown', away, true); stop = null; draw(); };
        addEventListener('keydown', onKey, true);
        addEventListener('pointerdown', away, true);
      }));
      draw();
      this.redraw.push(draw);
    }
    parent.append(told);
  }

  // ---- 單頁／對照、哪一種語言 ----
  heads(top, sheet) {
    const mode = (v) => this.pick([v, this.now[1]]);
    const make = (options, label, on) => { const s = seg(Object.entries(options), Object.keys(options)[0], on); s.node.setAttribute('aria-label', label); s.node.classList.add('gr-full'); return s; };
    this.modes = [make(MODE, tr`單頁還是對照`, mode), make(MODE, tr`單頁還是對照`, mode)];
    this.langs = el('div'); // 這本書畫面上的語言，內容由 tongues() 換
    this.notes = [top, sheet].map((box, k) => {
      const row = el('div', 'gr-row read-which'), note = el('div', 'gr-row read-here'), said = el('div', 'gr-sm');
      const go = btn(tr`切過去`, () => this.goThere());
      row.append(this.modes[k].node, ...(k ? [] : [this.langs]));
      note.append(said, go);
      box.classList.add('read-head');
      box.append(row, note);
      return { said, go };
    });
  }
  /** 這本書的頁面上有哪幾種語言，先後照對照的左右，後面接母語的翻譯。只有一種就不用選。 */
  tongues(lang) {
    const all = [...new Set([...this.langsIn('compare'), ...this.langsIn('single'), ...type.here, lang])], key = all.join();
    if (this.langs.dataset.all !== key) {
      const s = this.lang = seg(all.map((l) => [l, langName(l)]), lang, (v) => this.pick([this.now[0], v]));
      s.node.setAttribute('aria-label', tr`哪一種語言`);
      s.node.classList.add('gr-full');
      this.langs.replaceChildren(s.node);
      this.langs.dataset.all = key;
      this.langs.hidden = all.length < 2;
    }
    this.lang.set(lang);
  }
  /** 畫面上現在是哪一種：[單頁還是對照, 哪一種語言]。 */
  seen() {
    const { flow } = this, view = flow ? (flow.mode === 'compare' ? 'compare' : 'single') : type.view;
    const there = this.langsIn(view);
    return [view, there.includes(this.now?.[1]) ? this.now[1] : there[0]];
  }
  /** 畫面上那一種看得到哪些文字。書是 type.book，翻譯是 type.home，兩個可能一樣。 */
  langsIn(view) {
    const { flow } = this;
    if (!flow) return [type.book];
    if (view === 'single') return [type.groupOf(flow.kinds[0] && flow.langOf(flow.kinds[0]))];
    const { compare_left: a, compare_right: b } = flow.settings;
    const there = [a, b].map((x) => type.groupOf(x === 'original' ? '' : flow.langOf(x)));
    return [...new Set(there)];
  }
  pick([view, lang]) {
    this.now = [view, lang];
    const group = `${view}_${lang}`;
    if (type.editing !== group) { type.edit(this.settings, group); this.reread(); }
    for (const m of this.modes) m.set(view);
    this.tongues(lang);
    this.single.hidden = view !== 'single';
    this.boxes.compare.hidden = view !== 'compare';
    this.convert.hidden = lang !== 'zh';
    this.show();
    this.wrap.dispatchEvent(new CustomEvent('gr:pick'));
  }
  /** 書或翻譯是中文，才有簡體繁體可以選。 */
  get chinese() { return !!HOME || type.book === 'zh'; }
  /** 說明現在改的看不看得到。 */
  show() {
    const [view, lang] = this.now, there = view === this.seen()[0];
    const tell = ({ said, go }, ok, what) => {
      const small = view === 'compare' && this.flow?.narrow, stuck = view === 'compare' && this.flow?.blocked;
      said.textContent = ok ? tr`正在看的就是這一種，改了馬上看得到。` : small ? tr`視窗要更寬才能對照，可以先在這裡改好。` : stuck ? tr`這本書不能對照，可以先改好給別本用。` : tr`現在畫面上沒有${what}，切過去才看得到。`;
      go.hidden = ok || !!small || !!stuck || !this.flow;
    };
    tell(this.notes[0], there && this.langsIn(view).includes(lang), tr`${MODE[view]}的「${langName(lang)}」`);
    tell(this.notes[1], there, MODE[view]);
  }
  goThere() {
    const { flow } = this, [view, lang] = this.now, book = lang === type.book;
    if (view === 'single') flow.setMode(!book ? 'zh' : flow.other === 'zh' ? 'rewrite' : flow.other);
    else {
      flow.setMode('compare');
      if (!this.langsIn('compare').includes(lang)) flow.setSide('right', book ? 'original' : 'zh');
    }
    this.show();
  }
  opened() {
    this.find.clear();
    this.sides.top();
    this.reread();
    this.pick(this.seen());
    this.sides.go('gr_text', false);
    for (const fn of this.onOpen) fn();
  }

  // ---- 到另一個分類 ----
  /** 一列字，點了就到那一項。 */
  link(text, where, key, name) {
    const row = el('div', 'gr-row'), b = el('button', 'gr-link', tr`在「${where}」`);
    b.type = 'button';
    b.addEventListener('click', () => this.go(key, () => this.wrap.querySelector(`[data-setting="${name}"]`)));
    row.append(el('span', '', text), b);
    return row;
  }
  go(key, find, view) {
    if (view) this.pick([view, this.now[1]]);
    this.sides.go(key);
    pointOut(find?.());
  }

  // ---- 搜尋 ----
  /** 所有設定，給搜尋用。單頁、對照各自才有的寫出來，按了會切過去。 */
  items() {
    const out = [], extra = { gr_text: [[tr`字型`, 'font']], gr_color: [[tr`配色`, 'scheme']], gr_profile: [[tr`設定檔`, 'profile']], gr_layout: ['horizontalSizeMode', 'verticalSizeMode'].map((k) => [titleOf(k), k]) };
    for (const key of Object.keys(NAMES)) {
      const pane = this.sides.pane(key), found = [...(extra[key] ?? []).map(([name, code]) => ({ name, node: pane.querySelector(`[data-setting="${code}"]`) })), ...settingsIn(pane)];
      for (const { name, node } of found) {
        if (node.closest('.read-head') || (this.convert.contains(node) && !this.chinese)) continue;
        const code = node.dataset.setting, view = this.single.contains(node) ? 'single' : this.boxes.compare.contains(node) ? 'compare' : '', lang = this.convert.contains(node) ? 'zh' : '';
        out.push({ name, where: NAMES[key] + (view ? `・${MODE[view]}` : ''), words: Object.entries(ALSO).filter(([k]) => k === code || name.startsWith(k)).map(([, v]) => v).join(' '),
          open: () => { if (lang) this.pick([this.now[0], lang]); this.go(key, () => node, view); } });
      }
    }
    return out;
  }
}
