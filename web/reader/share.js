// 設定檔裡「閱讀的樣子」那幾格：直接看閱讀器存的那一包（設定 reader），所以書架上沒有載入閱讀器也能匯出匯入。畫面在 web/setfile.js。
// 對象是「現在用的設定檔」：在書裡是這本書用的，在書架是新書用的。內建的沒有存值，匯入時另外新增一份。
// 檔案可能是別人給的、手改過的：每一個值都照 cells() 核對，不對的那一個跳過。閱讀器新增設定時要加進 cells() 或 LEFT，tests/test_share.py 會對。
import { tr } from '/ui/text.js';
import { firstLook } from '../letters.js';
import { langName } from '../two.js';
import { KEYS, NUMBERS, keyName } from './labels.js';
import { MODE, titleOf } from './panel.js';
import { DENSE_SCRIPT, FIRST_SETS, KEYS as TEXT_KEYS, Type } from './type.js';

/** 設定檔裡有、但不匯出的：這裡用不到的雲端進度；themeName 固定是自訂。 */
export const LEFT = ['themeName', 'autoSyncEnabled', 'cloudFirst'];
const COLORS = { auto: tr`跟著系統`, light: tr`亮色`, dark: tr`暗色`, sepia: tr`復古黃`, old_gold: tr`墨金` };
const FONTS = ['ttf', 'otf', 'woff', 'woff2'], MANY = 100;

const copy = (x) => JSON.parse(JSON.stringify(x));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const say = (n) => String(Math.round(n * 1000) / 1000);
const num = (min, max, whole = false) => ({ ok: (v) => typeof v === 'number' && v >= min && v <= max && (!whole || Number.isInteger(v)), say });
const flip = { ok: (v) => typeof v === 'boolean', say: (v) => (v ? tr`開` : tr`關`) };
const one = (names) => ({ ok: (v) => Object.keys(names).includes(v), say: (v) => names[v] });
const hex = { ok: (v) => /^#[0-9a-f]{6}$/i.test(v), say: (v) => v };
export const line = (v, max) => typeof v === 'string' && v.length <= max && !/[\u0000-\u001f]/.test(v); // eslint-disable-line no-control-regex
const font = { ok: (v) => line(v, 200), say: (v) => v || tr`不指定` };
const named = (all) => Object.fromEntries(Object.entries(all).map(([k, v]) => [k, Array.isArray(v) ? v : [titleOf(k), v]]));
const TEXT = named({ fontFamily: [tr`字型`, font], fontSize: num(70, 300), letterSpacing: num(-0.05, 0.5), lineSpacing: num(1, 5), justify: flip, hyphenate: flip, disableLigatures: flip });
/** 小程式存的，其他是閱讀器設定檔裡的。 */
export const ours = (key) => /^(compare|key)_/.test(key);

/** 文字、字型以外的每一格有哪些值：{ 格: { 設定: [名稱, 核對與說法] } }。spec＝小程式設定的範圍。 */
export function cells(spec) {
  const combo = (s) => s.split('+').map((k) => keyName(k) || '+').join('+');
  const list = (v) => Array.isArray(v) && v.length <= 20 && v.every((k) => k && line(k, 40));
  const keys = { ok: list, say: (v) => v.map(combo).join(' / ') || tr`沒有` };
  const size = one({ margin: tr`照留白`, content: tr`照文字區大小` });
  return {
    layout: {
      ...named({ horizontalSizeMode: size, leftRightPadding: num(0, 5000), targetContentWidthPx: num(50, 10000), verticalSizeMode: size, topBottomPadding: num(0, 5000), targetContentHeightPx: num(50, 10000), maxColumnCount: num(1, 6, true), columnGapPx: num(0, 200) }),
      ...Object.fromEntries(Object.entries(NUMBERS).filter(([k]) => k.startsWith('compare_')).map(([k, [name]]) => [k, [`${MODE.compare}・${name}`, num(spec[k].min, spec[k].max, true)]])),
    },
    color: named({ activeColorTheme: [tr`配色`, { ok: (v) => v === null || Object.keys(COLORS).includes(v), say: (v) => COLORS[v] ?? tr`自訂` }], customTextColor: hex, customTextColorEnabled: [tr`套用文字顏色`, flip], customBackgroundColor: hex, customBackgroundColorEnabled: [tr`套用背景顏色`, flip] }),
    turn: named({ flow: [tr`翻頁方式`, one({ paginated: tr`一頁一頁翻`, scrolled: tr`往下捲` })], pageDirection: [tr`翻頁方向`, one({ ltr: tr`左翻`, rtl: tr`右翻` })], preferBookDirection: flip, reverseTapZones: flip, preciseAnchorAlign: flip, tapZoneEnabled: flip, tapZoneWidthPx: num(1, 5000), tapZoneVisible: flip, pageFlipAnimEnabled: [titleOf('pageFlipAnimColor'), flip], pageFlipAnimColor: [tr`箭頭顏色`, { ok: (v) => v === 'AUTO' || hex.ok(v), say: (v) => (v === 'AUTO' ? tr`自動` : v) }], pageFlipDebounceMs: num(0, 3000) }),
    show: named({ autoHideToolbar: flip, cursorAutoHideEnabled: flip, cursorAutoHideDelaySeconds: num(1, 30), showBookmarkHighlights: flip }),
    keys: {
      pagingKeys: [tr`翻頁的按鍵`, { ok: (v) => !!v && list(v.prev) && list(v.next), parts: (v) => [[tr`往左翻頁`, keys.say(v.prev)], [tr`往右翻頁`, keys.say(v.next)]] }],
      bookmarkKeys: [tr`加入書籤`, keys],
      ...Object.fromEntries(Object.entries(KEYS).map(([k, name]) => [k, [name, { ok: (v) => !!v && line(v, 20), say: keyName }]])),
    },
  };
}
const CELLS = ['layout', 'color', 'turn', 'show', 'keys'];
export const LEAVES = ['text', ...CELLS, 'fonts', 'profiles'];

const setName = (id, set) => set?.name || { single: tr`平常`, compare: tr`對照` }[id] || tr`另一套`;
/** 一份設定檔的文字：{ sets: { 語言: { 編號: { name, values } } }, use: { single_en: 編號 } }。以前存的沒有分套，讀的時候補上。 */
function linked(values) {
  const v = copy(values), t = new Type();
  t.migrate({ savedThemes: [{ values: v }] });
  t.load(v);
  return v.grType;
}
const textOf = (values) => { const { sets, use } = linked(values); return copy({ sets, use }); };
/** 沒調過的那台裝置第一次打開時的樣子。 */
const plain = () => { const v = {}; new Type().fresh(Object.assign(v, firstLook())); return v; };

/** 別人給的文字那一格，只留看得懂的。 */
function readText(d, wrong) {
  const sets = {}, use = {};
  for (const [lang, all] of Object.entries(d?.sets ?? {}).slice(0, MANY)) {
    if (!/^[a-z]{2,8}$/.test(lang) || !all || typeof all !== 'object') continue;
    for (const [id, set] of Object.entries(all).slice(0, MANY)) {
      if (!/^[a-z0-9]{1,12}$/.test(id) || !line(set?.name, 100)) continue;
      const values = checked(TEXT, set.values, wrong);
      if (Object.keys(values).length) (sets[lang] ??= {})[id] = { name: set.name, values };
    }
  }
  for (const [group, id] of Object.entries(d?.use ?? {})) { const [view, lang] = group.split('_'); if (MODE[view] && Object.hasOwn(sets[lang] ?? {}, id)) use[group] = id; }
  return Object.keys(sets).length ? { sets, use } : null;
}
function checked(all, got, wrong) {
  const good = {};
  for (const [k, [name, check]] of Object.entries(all)) if (got && typeof got === 'object' && k in got) { if (check.ok(got[k])) good[k] = got[k]; else wrong.add(name); }
  return good;
}
/** 這台的哪一套是檔案裡的那一套：取過名字的看名字，沒取名字的看編號。 */
const twin = (mine = {}, id, { name }) => (name ? Object.keys(mine).find((k) => mine[k].name === name) : mine[id] && !mine[id].name ? id : undefined);

export class Look {
  /** reader＝閱讀器存的那一包；book＝現在這本書的編號（在書架是空的）；values、spec＝小程式的設定。 */
  constructor(reader, book, values, spec) {
    Object.assign(this, { reader: reader ?? {}, book: book && String(book), values, cells: cells(spec), spec });
    const themes = this.themes = this.reader.savedThemes ?? [], find = (ref) => themes.find((t) => `theme:${t.id}` === ref);
    const own = this.book && this.reader.bookSettings?.[this.book]?.profile;
    this.own = !!own && (own.startsWith('builtin:') || !!find(own));
    this.theme = find(this.own ? own : this.reader.newBookProfile?.text) ?? null;
    this.fonts = this.reader.uploadedFonts ?? [];
  }
  get others() { return this.themes.filter((t) => t !== this.theme); }
  /** 這一格現在的值；沒有可以帶的是 null。 */
  now(leaf) {
    if (leaf === 'text') return this.theme && textOf(this.theme.values);
    if (leaf === 'profiles') return this.others.length ? this.others.map((t) => ({ name: t.name, text: textOf(t.values), ...Object.fromEntries(CELLS.map((c) => [c, this.#cell(c, t.values, false)])) })) : null;
    if (leaf === 'fonts') return this.fonts.length ? this.fonts : null;
    const got = this.#cell(leaf, this.theme?.values);
    return Object.keys(got).length ? got : null;
  }
  #cell(leaf, from, app = true) {
    const out = {};
    for (const [k, [, check]] of Object.entries(this.cells[leaf])) {
      const v = !ours(k) ? from?.[k] : app ? this.values[k] : undefined;
      if (v !== undefined && check.ok(v)) out[k] = v;
    }
    // 自己存的配色只有這台認得，帶走的是顏色本身
    if (leaf === 'color' && from?.activeColorTheme !== undefined && !('activeColorTheme' in out)) out.activeColorTheme = null;
    return out;
  }

  /** 檔案裡的這一格 → 看得懂的；都看不懂是 null。 */
  read(leaf, d, wrong) {
    if (leaf === 'text') return readText(d, wrong);
    if (leaf === 'fonts') return (Array.isArray(d) ? d.slice(0, MANY) : []).filter((f) => f && f.name && font.ok(f.name) && line(f.fileName, 300) && FONTS.includes(f.format) && typeof f.data === 'string');
    if (leaf === 'profiles') {
      return (Array.isArray(d) ? d.slice(0, MANY) : []).filter((p) => p && p.name && line(p.name, 200)).map((p) => ({ name: p.name, text: readText(p.text, wrong), ...Object.fromEntries(CELLS.map((c) => [c, this.#mod(checked(this.cells[c], p[c], wrong))])) })).filter((p) => p.text);
    }
    const good = checked(this.cells[leaf], d, wrong);
    return Object.keys(good).length ? good : null;
  }
  #mod(got) { return Object.fromEntries(Object.entries(got).filter(([k]) => !ours(k))); }

  /** 跟這台比：{ state: c 不同／a 這台沒有／s 一樣, say: [一行一件] }。 */
  compare(leaf, got) {
    if (leaf === 'fonts') { const lack = got.filter((f) => !this.fonts.some((x) => x.name === f.name)); return { state: lack.length ? 'a' : 's', say: lack.length ? [tr`這台沒有：${lack.map((f) => f.name).join(tr`、`)}`] : [] }; }
    if (leaf === 'profiles') {
      const out = got.map((p) => [p, this.others.find((t) => t.name === p.name)]).filter(([p, t]) => !t || this.#lines(p, t.values).length), lack = out.filter(([, t]) => !t), diff = out.filter(([, t]) => t);
      const names = (some) => some.map(([p]) => p.name).join(tr`、`);
      return { state: diff.length ? 'c' : lack.length ? 'a' : 's', say: [...(diff.length ? [tr`同名、內容不同：${names(diff)}`] : []), ...(lack.length ? [tr`這台沒有：${names(lack)}`] : [])] };
    }
    if (leaf === 'text') return this.theme ? this.#text(got, textOf(this.theme.values)) : { state: 'a', say: [this.fresh] };
    const lines = this.#diff(leaf, got, { ...this.theme?.values, ...this.values });
    const untouched = Object.entries(got).filter(([k, v]) => !same(v, this.#at(k))).every(([k]) => (ours(k) ? same(this.values[k], this.spec[k].default) : !this.theme));
    return { state: !lines.length ? 's' : untouched ? 'a' : 'c', say: lines };
  }
  #at(k) { return ours(k) ? this.values[k] : this.theme?.values[k]; }
  get fresh() { return tr`這台沒改過，用檔案裡的。`; }
  #lines(p, values) { return [...this.#text(p.text, textOf(values)).say, ...CELLS.flatMap((c) => this.#diff(c, p[c], values))]; }
  /** 這一格會改什麼：一項一句「大小 120 → 150」。 */
  #diff(leaf, got, now) {
    const auto = leaf === 'color' && got.activeColorTheme === 'auto' && now.activeColorTheme === 'auto'; // 顏色是跟著系統算的，不用比
    const was = leaf === 'color' && now.activeColorTheme !== undefined && !Object.keys(COLORS).includes(now.activeColorTheme) ? { ...now, activeColorTheme: null } : now;
    return Object.entries(got).filter(([k, v]) => !same(v, was[k]) && !(auto && hex.ok(v))).flatMap(([k, v]) => {
      const [name, { say: tell, parts = (x) => [[name, tell(x)]] }] = this.cells[leaf][k], old = was[k] === undefined ? null : parts(was[k]);
      // 按鍵裡就有左右箭頭，中間不能再用箭頭
      return parts(v).map(([part, next], i) => [part, old?.[i][1], next]).filter(([, a, b]) => a !== b)
        .map(([part, a, b]) => (a === undefined ? `${part} ${b}` : leaf === 'keys' ? tr`${part} ${a} 改成 ${b}` : `${part} ${a} → ${b}`));
    });
  }
  #text({ sets, use }, mine) {
    const lack = [], lines = [], to = {};
    for (const [lang, all] of Object.entries(sets)) for (const [id, set] of Object.entries(all)) {
      const at = twin(mine.sets[lang], id, set), title = `${langName(lang)}・${setName(id, set)}`;
      to[`${lang}/${id}`] = at;
      if (!at) { lack.push(title); continue; }
      const now = mine.sets[lang][at].values;
      lines.push(...Object.entries(set.values).filter(([k, v]) => !same(v, now[k])).map(([k, v]) => { const [name, { say: tell }] = TEXT[k]; return `${title} ${name} ${tell(now[k])} → ${tell(v)}`; }));
    }
    for (const [group, id] of Object.entries(use)) {
      const [view, lang] = group.split('_'), at = to[`${lang}/${id}`], now = mine.use[group];
      if (now && at !== now) lines.push(tr`${MODE[view]}的 ${langName(lang)} 改用「${setName(id, sets[lang][id])}」`);
    }
    return { state: lines.length ? 'c' : lack.length ? 'a' : 's', say: [...lines, ...(lack.length ? [tr`這台沒有：${lack.join(tr`、`)}`] : [])] };
  }

  /** 把選的幾格放進去：{ reader 新的一整包, back 復原要用的（setfile.py 的 reader_back）}。fonts＝已經存好的字型 [{ id, fileName, format, name }]。 */
  put(items, name, fonts = []) {
    const r = copy(this.reader), back = { themes: {}, gone: [], fonts: fonts.map((f) => f.id) }, themes = r.savedThemes ??= [];
    // 復原只記真的變了的：本來就一樣的，匯入之後另外改過，復原時不能蓋掉
    const change = (theme, all) => { const patch = Object.fromEntries(Object.entries(all).filter(([k, v]) => !same(v, theme.values[k]))); back.themes[theme.id] = Object.fromEntries(Object.keys(patch).map((k) => [k, theme.values[k] ?? null])); Object.assign(theme.values, patch); };
    const add = (title, patch) => {
      const id = `cwfm-theme-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`, taken = new Set(themes.map((t) => t.name));
      let free = title;
      for (let n = 2; taken.has(free); n += 1) free = `${title} ${n}`;
      themes.push({ id, name: free, values: { ...plain(), ...patch }, fontWasUpload: false });
      back.gone.push(id);
      return `theme:${id}`;
    };
    const patch = Object.assign({}, ...CELLS.filter((c) => items[c]).map((c) => this.#mod(items[c])));
    if (items.text) patch.grType = this.#merge(items.text, this.theme?.values ?? plain());
    if (Object.keys(patch).length) {
      const theme = this.theme && themes.find((t) => t.id === this.theme.id);
      if (theme) change(theme, patch);
      else {
        const ref = add(name || tr`匯入的設定`, patch);
        if (this.own) { back.book = [this.book, r.bookSettings[this.book].profile]; r.bookSettings[this.book].profile = ref; } else { back.new = this.reader.newBookProfile ?? null; r.newBookProfile = { ...r.newBookProfile, text: ref }; }
      }
    }
    for (const p of items.profiles ?? []) {
      const at = this.others.find((t) => t.name === p.name), all = Object.assign({}, ...CELLS.map((c) => p[c]), { grType: this.#merge(p.text, at?.values ?? plain()) });
      if (at) change(themes.find((t) => t.id === at.id), all); else add(p.name, all);
    }
    if (fonts.length) r.uploadedFonts = [...(r.uploadedFonts ?? []), ...fonts];
    return { reader: r, back };
  }
  #merge({ sets, use }, values) {
    const now = linked(values);
    for (const [lang, all] of Object.entries(sets)) {
      const mine = now.sets[lang] ??= {}, to = {};
      for (const [id, set] of Object.entries(all)) {
        let at = twin(mine, id, set);
        if (!at) { at = id; for (let n = 1; mine[at]; n += 1) at = `s${n}`; }
        const usual = mine[at]?.values ?? now[`single_${DENSE_SCRIPT.test(lang) ? 'zh' : 'en'}`]; // 有的值看不懂、沒收的，照平常的
        mine[at] = { name: set.name, values: { ...Object.fromEntries(TEXT_KEYS.map((k) => [k, usual[k]])), ...set.values } };
        to[id] = at;
      }
      for (const view of FIRST_SETS) { const group = `${view}_${lang}`; now.use[group] = to[use[group]] ?? (mine[now.use[group]] ? now.use[group] : Object.keys(mine)[0]); }
    }
    for (const [group, id] of Object.entries(now.use)) { const [, lang] = group.split('_'); now[group] = now.sets[lang][id].values; }
    return now;
  }
}
