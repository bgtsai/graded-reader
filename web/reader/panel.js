// 閱讀頁的設定面板：分類、單頁／對照與西文／中日韓的切換、搜尋。
// 閱讀器先照它原本的分組做好全部控制項，arrange() 把它們搬進這裡的分類；我們自己的設定由 setup.js 填進同一批分類。
// 分類照「使用者想改什麼」分，不照程式分。怎麼決定的、每個想法該去哪一類，寫在 docs/設定分類.md，tests/test_panel.py 照那份檢查。
import { btn, el, seg } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { HOME } from '../hanzi.js';
import { langName } from '../two.js';
import { type } from './type.js';

const NAMES = {
  gr_text: tr`文字`, gr_layout: tr`版面`, gr_color: tr`顏色`,
  gr_turn: tr`翻頁`, gr_show: tr`顯示與隱藏`, gr_keys: tr`快速鍵`,
  gr_simple: tr`改寫與翻譯`, gr_words: tr`查字`,
  gr_profile: tr`設定檔`, gr_more: tr`關於`,
};
export const LINES = ['gr_color', 'gr_keys', 'gr_words'];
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

const textOf = (e) => e.textContent.replace(/\s+/g, ' ').trim();

export class Panel {
  LINES = LINES;
  nameOf = nameOf;
  LANG = LANG;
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
    this.boxes.sets = own('gr_text');
    move('gr_text', 'group_font', 'group_typography');
    this.convert = el('div', 'read-convert');
    this.convert.append(this.boxes.convert = el('div', 'gr read-set'));
    this.nodes.push(this.boxes.convert);
    for (const gone of ['group_convert', 'group_language']) from[gone].replaceChildren(); // 簡繁是我們自己的設定；介面語言跟著母語，不另外選
    to.gr_text.append(this.convert);
    this.boxes.textEnd = own('gr_text');

    // ---- 版面 ----
    const flowField = field('flow'), sheet = own('gr_layout');
    this.single = el('div');
    this.single.append(...[...from.group_layout.childNodes].filter((n) => n !== flowField));
    const blank = el('div', 'gr read-set');
    this.nodes.push(blank);
    blank.append(this.link(tr`改成往下捲`, tr`翻頁`, 'gr_turn', 'flow'), el('h4', 'gr-t-sec read-part', tr`補空白頁`));
    this.single.append(blank, ...from.group_page_insert.childNodes);
    this.boxes.compare = el('div', 'gr read-set');
    this.nodes.push(this.boxes.compare);
    to.gr_layout.append(this.single, this.boxes.compare);

    // ---- 其他分類 ----
    move('gr_color', 'group_color');
    this.boxes.colorEnd = own('gr_color');
    move('gr_turn', flowField, 'group_page_turn', field('pageFlipDebounceMs'));
    own('gr_show').append(this.link(tr`左右點擊區`, tr`翻頁`, 'gr_turn', 'tapZoneVisible'));
    move('gr_show', field('autoHideToolbar'), field('cursorAutoHideEnabled'), field('cursorAutoHideDelaySeconds'), field('showBookmarkHighlights'));
    move('gr_keys', 'group_keybindings');
    this.boxes.keys = own('gr_keys');
    this.boxes.simple = own('gr_simple');
    this.boxes.words = own('gr_words');
    move('gr_profile', 'group_theme');
    this.boxes.profile = own('gr_profile');
    this.boxes.about = own('gr_more');
    move('gr_more', 'group_reading_behavior', 'group_about');
    this.boxes.moreTop = own('gr_more');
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

  // ---- 單頁／對照、西文／中日韓 ----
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
    this.find.value = '';
    this.search();
    this.pick(this.seen());
    this.select('gr_text');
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
    input.placeholder = tr`找設定`;
    input.setAttribute('aria-label', tr`找設定`);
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
      for (const row of group.querySelectorAll('.cwfm-field,.gr-row,.gr-which')) {
        if (row.closest('.read-head') || row.querySelector('button.gr-link') || row.parentElement.closest('.gr-row') || (this.convert.contains(row) && !this.chinese)) continue;
        const own = row.matches('.gr-row,.gr-which') ? row.firstElementChild : row.querySelector('label,.cwfm-keychip');
        const name = own && textOf(own).replace(/\(.*\)$/, '');
        if (!name || seen.has(name)) continue;
        seen.add(name);
        if (row.matches('.gr-row,.gr-which') && row.firstElementChild.matches('.gr-sm')) continue; // 還原、套用
        const code = row.dataset.setting, first = { font: tr`字型`, scheme: tr`配色` }[code] ?? (key === 'gr_profile' && row.matches('.cwfm-field') ? tr`設定檔` : '');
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
    }), ...(got.length ? [] : [el('div', 'gr-sm gr-pad', tr`找不到，換個說法試試。`)]));
  }
}
const wrapOf = (from, name) => Object.values(from).map((b) => b.querySelector(`[data-setting="${name}"]`)).find(Boolean);
