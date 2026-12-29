// 閱讀設定的匯出與匯入：一張清單，勾要帶走的、要寫進來的。匯入前先列出每一樣會從什麼變成什麼，按了才寫；寫完可以〔復原〕。
// 匯入的檔案可能是別人給的、手改過的：每一個值都照 fields() 核對，不對的那一個跳過，不會寫進設定。
// 閱讀器（mod）新增設定時要加進 fields() 或 LEFT，tests/test_share.py 會對。
import { btn, dialog, el, setOff, ticks } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { LANG, MODE, nameOf, titleOf } from './panel.js';
import { BUILTIN, GROUPS } from './type.js';

const FORMAT = 1, KIND = 'reading-settings', FILE_MAX = 1e6;
/** 設定檔裡有、但不匯出的：這裡用不到的雲端進度；themeName 固定是自訂。 */
export const LEFT = ['themeName', 'autoSyncEnabled', 'cloudFirst'];
const COLORS = { auto: tr`跟著系統`, light: tr`亮色`, dark: tr`暗色`, sepia: tr`復古黃`, old_gold: tr`墨金` };

const say = (n) => String(Math.round(n * 1000) / 1000);
const num = (min, max, whole = false) => ({ ok: (v) => typeof v === 'number' && v >= min && v <= max && (!whole || Number.isInteger(v)), say });
const flip = { ok: (v) => typeof v === 'boolean', say: (v) => (v ? tr`開` : tr`關`) };
const one = (names) => ({ ok: (v) => Object.keys(names).includes(v), say: (v) => names[v] });
const hex = { ok: (v) => /^#[0-9a-f]{6}$/i.test(v), say: (v) => v };
const line = (v, max) => typeof v === 'string' && v.length <= max && !/[\u0000-\u001f]/.test(v); // eslint-disable-line no-control-regex
const font = { ok: (v) => line(v, 200), say: (v) => v || tr`不指定` };

/** 每一格有哪些值：{ 格: { 設定: [名稱, 核對與說法] } }。spec＝小程式設定的範圍；names＝對照與快速鍵的名稱；keyName＝一個鍵怎麼寫。 */
function fields(spec, names, keyName) {
  const combo = (s) => s.split('+').map((k) => keyName(k) || '+').join('+');
  const list = (v) => Array.isArray(v) && v.length <= 20 && v.every((k) => k && line(k, 40));
  const keys = { ok: list, say: (v) => v.map(combo).join(' / ') || tr`沒有` };
  const put = (all) => Object.fromEntries(Object.entries(all).map(([k, v]) => [k, Array.isArray(v) ? v : [titleOf(k), v]]));
  const text = put({ fontFamily: [tr`字型`, font], fontSize: num(70, 300), letterSpacing: num(-0.05, 0.5), lineSpacing: num(1, 5), justify: flip, hyphenate: flip, disableLigatures: flip });
  const size = one({ margin: tr`照留白`, content: tr`照文字區大小` });
  const ours = (start, check) => Object.fromEntries(Object.entries(names).filter(([k]) => k.startsWith(start)).map(([k, name]) => [k, [name, check(k)]]));
  return {
    ...Object.fromEntries(GROUPS.map((g) => [g, text])),
    single: put({ horizontalSizeMode: size, leftRightPadding: num(0, 5000), targetContentWidthPx: num(50, 10000), verticalSizeMode: size, topBottomPadding: num(0, 5000), targetContentHeightPx: num(50, 10000), maxColumnCount: num(1, 6, true), columnGapPx: num(0, 200) }),
    compare: ours('compare_', (k) => num(spec[k].min, spec[k].max, true)),
    color: put({ activeColorTheme: [tr`配色`, { ok: (v) => v === null || Object.keys(COLORS).includes(v), say: (v) => COLORS[v] ?? tr`自訂` }], customTextColor: hex, customTextColorEnabled: [tr`套用文字顏色`, flip], customBackgroundColor: hex, customBackgroundColorEnabled: [tr`套用背景顏色`, flip] }),
    turn: put({ flow: [tr`翻頁方式`, one({ paginated: tr`一頁一頁翻`, scrolled: tr`往下捲` })], pageDirection: [tr`翻頁方向`, one({ ltr: tr`左翻`, rtl: tr`右翻` })], preferBookDirection: flip, reverseTapZones: flip, preciseAnchorAlign: flip, tapZoneEnabled: flip, tapZoneWidthPx: num(1, 5000), tapZoneVisible: flip, pageFlipAnimEnabled: [titleOf('pageFlipAnimColor'), flip], pageFlipAnimColor: [tr`箭頭顏色`, { ok: (v) => v === 'AUTO' || hex.ok(v), say: (v) => (v === 'AUTO' ? tr`自動` : v) }], pageFlipDebounceMs: num(0, 3000) }),
    show: put({ autoHideToolbar: flip, cursorAutoHideEnabled: flip, cursorAutoHideDelaySeconds: num(1, 30), showBookmarkHighlights: flip }),
    keys: {
      pagingKeys: [tr`翻頁的按鍵`, { ok: (v) => !!v && list(v.prev) && list(v.next), parts: (v) => [[tr`往前翻頁`, keys.say(v.prev)], [tr`往後翻頁`, keys.say(v.next)]] }],
      bookmarkKeys: [tr`加入書籤`, keys],
      ...ours('key_', () => ({ ok: (v) => !!v && line(v, 20), say: keyName })),
    },
  };
}
/** 清單怎麼分：[大項, [格, 名稱]…]。 */
const TREE = () => [
  [nameOf('gr_text'), ...GROUPS.map((g) => { const [view, lang] = g.split('_'); return [g, `${MODE[view]}・${LANG[lang]}`]; })],
  [nameOf('gr_layout'), ['single', MODE.single], ['compare', MODE.compare]],
  [nameOf('gr_color'), ['color', nameOf('gr_color')]],
  [tr`操作`, ['turn', nameOf('gr_turn')], ['show', nameOf('gr_show')], ['keys', nameOf('gr_keys')]],
];
const ours = (key) => /^(compare|key)_/.test(key); // 小程式管的，其他是閱讀器設定檔裡的
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export class Share {
  /** opts：{ spec, names, keyName, save(要改的)存進小程式, show() 照現在的重畫 }。 */
  constructor(panel, flow, opts) {
    Object.assign(this, { panel, flow, ...opts });
    this.fields = fields(opts.spec, opts.names, opts.keyName);
  }

  /** 現在每一格的值。 */
  now() {
    const reader = this.panel.profile.values(), out = {};
    for (const [cell, all] of Object.entries(this.fields)) {
      const from = GROUPS.includes(cell) ? reader.grType[cell] : { ...reader, ...this.flow.settings };
      out[cell] = Object.fromEntries(Object.entries(all).map(([k]) => [k, from[k]]));
    }
    const { color } = out; // 自己存的配色只有這台認得，帶走的是顏色本身
    if (!Object.keys(COLORS).includes(color.activeColorTheme)) color.activeColorTheme = null;
    return out;
  }
  pack(cells) {
    const now = this.now(), items = {}, mine = (this.panel.settings.uploadedFonts ?? []).map((f) => f.name);
    for (const cell of cells) items[cell] = Object.fromEntries(Object.entries(now[cell]).filter(([k, v]) => this.fields[cell][k][1].ok(v)));
    const uploaded = [...new Set(cells.filter((c) => GROUPS.includes(c)).map((c) => now[c].fontFamily).filter((f) => mine.includes(f)))];
    return { app: 'graded-reader', kind: KIND, format: FORMAT, profile: this.panel.profile.name(), uploaded, items };
  }
  /** 檔案的內容 → { profile, items 看得懂的, wrong 看不懂的那幾個的名稱, fonts 要另外上傳的字型 }。 */
  read(text) {
    let d;
    try { d = JSON.parse(text); } catch { d = null; }
    if (d?.app !== 'graded-reader' || d.kind !== KIND || !d.items || typeof d.items !== 'object') throw new Error(tr`這不是從這裡匯出的設定。`);
    if (!(d.format <= FORMAT)) throw new Error(tr`這是比較新的版本匯出的，先更新這裡的程式。`);
    const items = {}, wrong = new Set(), have = (this.panel.settings.uploadedFonts ?? []).map((f) => f.name);
    for (const [cell, all] of Object.entries(this.fields)) {
      const got = d.items[cell];
      if (!got || typeof got !== 'object') continue;
      const good = {};
      for (const [k, [name, check]] of Object.entries(all)) if (k in got) { if (check.ok(got[k])) good[k] = got[k]; else wrong.add(name); }
      if (Object.keys(good).length) items[cell] = good;
    }
    if (!Object.keys(items).length) throw new Error(tr`檔案裡沒有可以匯入的設定。`);
    const fonts = (Array.isArray(d.uploaded) ? d.uploaded : []).filter((f) => f && font.ok(f) && !have.includes(f) && !BUILTIN.some((b) => b.name === f));
    return { profile: line(d.profile, 200) ? d.profile : '', items, wrong: [...wrong], fonts };
  }
  /** 這一格會改什麼：一項一句「大小 120 → 150」。 */
  changes(cell, got, now) {
    const auto = cell === 'color' && got.activeColorTheme === 'auto' && now.activeColorTheme === 'auto'; // 顏色是跟著系統算的，不用比
    return Object.entries(got).filter(([k, v]) => !same(v, now[k]) && !(auto && hex.ok(v))).flatMap(([k, v]) => {
      const [name, { say, parts = (x) => [[name, x === undefined ? tr`沒有` : say(x)]] }] = this.fields[cell][k], was = parts(now[k]);
      // 按鍵裡就有左右箭頭，中間不能再用箭頭
      return parts(v).map(([part, next], i) => [part, was[i][1], next]).filter(([, a, b]) => a !== b).map(([part, a, b]) => (cell === 'keys' ? tr`${part} ${a} 改成 ${b}` : `${part} ${a} → ${b}`));
    });
  }
  /** 寫進來。回傳復原用的：同樣那幾格原本的值。 */
  put(items) {
    const was = this.panel.profile.values(), reader = {}, app = {}, back = { reader: {}, app: {} };
    for (const [cell, got] of Object.entries(items)) {
      if (GROUPS.includes(cell)) { (reader.grType ??= { ...was.grType })[cell] = { ...was.grType[cell], ...got }; continue; }
      for (const [k, v] of Object.entries(got)) if (ours(k)) { app[k] = v; back.app[k] = this.flow.settings[k]; } else { reader[k] = v; back.reader[k] = was[k]; }
    }
    const texts = Object.keys(items).filter((c) => GROUPS.includes(c));
    this.#write(reader, app);
    return () => {
      if (texts.length) back.reader.grType = { ...this.panel.profile.values().grType, ...Object.fromEntries(texts.map((g) => [g, was.grType[g]])) };
      this.#write(back.reader, back.app);
    };
  }
  #write(reader, app) {
    if (Object.keys(reader).length) this.panel.profile.put(reader);
    if (Object.keys(app).length) this.save(app);
    this.show();
  }

  // ---- 畫面 ----
  /** 放進「設定檔」那一類。 */
  section(box) {
    const row = (name, b) => { const r = el('div', 'gr-row'); r.append(el('span', '', name), b); return r; };
    const undo = this.undo = el('div', 'gr-row'), said = this.said = el('div', 'gr-sm'), file = el('input');
    file.type = 'file';
    file.accept = '.json,application/json';
    file.id = 'read-bring';
    file.hidden = true;
    file.addEventListener('change', async () => {
      const f = file.files[0];
      file.value = '';
      if (!f) return;
      this.tell('');
      try {
        if (f.size > FILE_MAX) throw new Error(tr`這不是從這裡匯出的設定。`);
        this.bring(this.read(await f.text()), f.name);
      } catch (e) { this.tell(e.message, true); }
    });
    said.setAttribute('role', 'status');
    said.hidden = undo.hidden = true;
    box.append(el('div', 'gr-sm', tr`存成一個檔案，可以備份，或拿到另一台裝置匯入。要哪幾樣都能自己勾。`), row(tr`匯出設定`, btn(tr`匯出`, () => this.take())), row(tr`匯入設定`, btn(tr`匯入`, () => file.click())), file, said, undo);
  }
  tell(text, bad = false) {
    this.said.textContent = text;
    this.said.hidden = !text;
    this.said.classList.toggle('gr-is-bad', bad);
    this.undo.hidden = true;
  }
  take() {
    const d = dialog(tr`匯出設定`), all = Object.keys(this.fields), acts = el('div', 'gr-acts');
    let chosen = all;
    const list = ticks(TREE().map(([name, ...cells]) => ({ name, items: cells.map(([key, text]) => ({ key, name: text })) })), all, (v) => { chosen = v; setOff(go, !v.length, tr`先勾要匯出的`); }, tr`要匯出哪幾樣`);
    const go = btn(tr`匯出`, () => {
      const a = el('a'), day = new Date(), two = (n) => String(n).padStart(2, '0'), name = this.panel.profile.name().replace(/[\\/:*?"<>|.\u0000-\u001f]+/g, '_').slice(0, 60); // eslint-disable-line no-control-regex
      a.href = URL.createObjectURL(new Blob([JSON.stringify(this.pack(chosen), null, 1)], { type: 'application/json' }));
      a.download = `graded-reader_${name}_${day.getFullYear()}${two(day.getMonth() + 1)}${two(day.getDate())}.json`;
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 60000);
      d.close();
      this.tell(tr`已匯出 ${chosen.length} 項。`);
    });
    acts.append(go, btn(tr`取消`, () => d.close()));
    d.node.append(el('div', 'gr-sm', tr`現在用的設定檔「${this.panel.profile.name()}」。上傳的字型只記名稱，字型檔要另外帶。`), list.node, acts);
    d.open();
  }
  bring({ items, wrong, fonts, profile }, file) {
    const d = dialog(tr`匯入設定`), now = this.now(), acts = el('div', 'gr-acts'), { name, builtin } = this.panel.profile;
    const what = Object.fromEntries(Object.entries(items).map(([cell, got]) => [cell, this.changes(cell, got, now[cell])]));
    let chosen = Object.keys(what).filter((c) => what[c].length);
    const none = chosen.length ? tr`先勾要匯入的` : tr`全部都跟現在一樣`;
    const groups = TREE().map(([title, ...cells]) => ({ name: title, items: cells.filter(([key]) => what[key]).map(([key, text]) => ({ key, name: text, notes: what[key], off: what[key].length ? '' : tr`跟現在一樣` })) }));
    const go = btn(tr`匯入`, () => {
      const back = this.put(Object.fromEntries(chosen.map((c) => [c, items[c]])));
      d.close();
      this.tell(tr`已匯入 ${chosen.length} 項。`);
      this.undo.replaceChildren(el('span', 'gr-sm', tr`換回匯入之前的`), btn(tr`復原`, () => { back(); this.tell(tr`已換回匯入之前的。`); }));
      this.undo.hidden = false;
    });
    const list = ticks(groups.filter((g) => g.items.length), chosen, (v) => { chosen = v; setOff(go, !v.length, none); }, tr`要匯入哪幾樣`);
    setOff(go, !chosen.length, none);
    acts.append(go, btn(tr`取消`, () => d.close()));
    const from = el('div', 'gr-sm', profile ? tr`${file}，匯出時叫「${profile}」。` : file);
    from.dataset.user = '';
    const into = builtin() ? tr`現在用的是內建的「${name()}」，會另外存成一份再改，內建的不變。` : tr`勾起來的會蓋掉現在的設定檔「${name()}」，用這個設定檔的書都會變；沒勾的不動。`;
    d.node.append(from, el('div', 'gr-sm', into), list.node);
    if (wrong.length) d.node.append(el('div', 'gr-sm gr-is-warn', tr`看不懂、不會匯入的：${wrong.join(tr`、`)}`));
    if (fonts.length) d.node.append(el('div', 'gr-sm gr-is-warn', tr`這台沒有這些字型，要自己上傳同名的：${fonts.join(tr`、`)}`));
    d.node.append(acts);
    d.open();
  }
}
