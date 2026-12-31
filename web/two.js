// 一本書看哪兩份：一份＝語言＋難度（代碼 B1＝改寫、ZH／T-ja＝翻譯自動、T-ja@N3＝翻譯成那一級，看 packs.py 的 aim）。
// 畫面上照舊叫 simple（第 1 份）、zh（第 2 份），兩個都可以放任何一份；左頁、右頁放哪一個看 sides.js。
import { el } from '/ui/gr-ui.js';
import { locale, native, tongues, tr } from '/ui/text.js';
import { homeTag } from './hanzi.js';
import { putSide, sidesOf, untranslated } from './sides.js';
import { api } from './reader/store.js';

const SLOTS = ['simple', 'zh'], CODE = /^(ZH|T-[A-Za-z0-9-]+)(?:@(.+))?$/;
/** 練單字：`~en@B2` 換在書上、`ZH~en@B2` 換在翻譯上 → { base, lang, level }；不是練單字是 null。 */
export const mixed = (code) => { const m = /^(ZH|T-[A-Za-z0-9-]+)?~([A-Za-z0-9-]+)@(.+)$/.exec(code ?? ''); return m && { base: m[1] ?? '', lang: m[2], level: m[3] }; };
/** 一份的代碼 → [翻譯的代碼, 指定的難度]；改寫是 ['', '']，難度自動的第二個是空的。練單字看它換在哪一份上。 */
export const aim = (code) => { const x = mixed(code), m = x ? null : CODE.exec(code ?? ''); return m ? [m[1], m[2] ?? ''] : [x?.base ?? '', '']; };
export const translated = (code) => !!aim(code)[0];
/** 改寫的某一級（不是翻譯、不是練單字）。 */
export const rewritten = (code) => !!code && code !== 'original' && !translated(code) && !mixed(code);
/** 同一種（只差難度）的兩份，這個一樣：選單一列就是一種。 */
export const kinOf = (code) => { const x = mixed(code); return x ? `${x.base}~${x.lang}` : aim(code)[0]; };

const names = new Map(Object.entries(tongues)); // 語言包自己寫的（pack.json 的 self）
/** 沒有語言包的：問瀏覽器那種語言自己怎麼寫；瀏覽器沒有那種語言才用介面的語言寫。 */
function guessed(code) {
  try {
    const say = (where) => new Intl.DisplayNames([where], { type: 'language', fallback: 'none' }), own = say(code), base = (c) => c.split('-')[0];
    const it = base(own.resolvedOptions().locale) === base(code) && own.of(code);
    return it ? it[0].toLocaleUpperCase(code) + it.slice(1) : say(locale).of(code) || code;
  } catch { return code; }
}
/** 語言的名稱一律用那種語言自己的寫法（English、日本語），不管介面是哪一種。own＝手上就有語言包寫的（剛裝的包，頁面載入時還沒有）。 */
export function langName(code, own) {
  if (own) names.set(code, own);
  if (!names.has(code)) names.set(code, guessed(code));
  return names.get(code);
}

const into = (pack, tag) => (pack.into ?? []).find((x) => x.tag === tag);
/** 這一份是哪種語言：自己的母語寫「中文」這種短的。 */
export function tongueOf(pack, code) {
  const [tag] = aim(code), it = into(pack, tag);
  return !tag ? tr`改寫` : tag === pack.tag ? native : langName(it?.code ?? tag.slice(2), it?.own);
}
/** 「改寫 B1」「中文」「日文 N3」。 */
export const nameOf = (pack, code) => (mixed(code) ? tr`練單字 ${mixed(code).level}` : translated(code) ? [tongueOf(pack, code), aim(code)[1]].filter(Boolean).join(' ') : tr`改寫 ${code}`);
/** 斷行、字型、句子之間要不要空格照它；改寫是空的，跟書一樣。 */
export const localeOf = (pack, code) => { const [tag] = aim(code); return !tag ? '' : tag === pack.tag ? homeTag() : into(pack, tag)?.code ?? tag.slice(2); };
/** 同一種語言由簡單到難的每一份。難度自動的旁邊沒有別級。 */
export const stepsOf = (pack, code) => { const [tag, level] = aim(code), x = mixed(code); return x ? (pack.mix ?? []).find((m) => m.code === x.lang)?.levels.map((l) => `${kinOf(code)}@${l}`) ?? [] : !tag ? pack.levels : level ? (into(pack, tag)?.levels ?? []).map((l) => `${tag}@${l}`) : []; };
/** 可以選的語言：[翻譯的代碼（書自己的語言是空的）, 名稱, 每一級的 [代碼, 名稱]]。書自己的語言第一格是原文，跟翻譯的〔自動〕同一個位置。 */
export const choices = (pack) => [['', langName(pack.code, pack.own), [['original', tr`原文`], ...pack.levels.map((l) => [l, l])]],
  ...(pack.into ?? []).map((x) => [x.tag, tongueOf(pack, x.tag), [[x.tag, tr`自動`], ...x.levels.map((l) => [`${x.tag}@${l}`, l])]]),
  ...(pack.mix ?? []).map((m) => { const kin = `${pack.same ? '' : pack.tag}~${m.code}`; return [kin, tr`${langName(m.code, m.own)} 單字練習`, m.levels.map((l) => [`${kin}@${l}`, l])]; })];
/** 選了一種還沒選難度：練單字從這本書平常的難度開始，沒有那一級就從中間。 */
export const startOf = (pack, kin, level) => { const all = kin.includes('~') ? choices(pack).find(([t]) => t === kin)[2] : null; return all ? (all.find(([, l]) => l === level) ?? all[all.length >> 1])[0] : kin; };
const can = (pack, code) => choices(pack).some(([, , all]) => all.some(([v]) => v === code));

/** 現在是哪兩份。level＝這本的難度，own＝這本單獨選的（book_state 的 versions，'*'＝要改寫）。小程式那邊是 books.py 的 versions()，兩邊要一樣。 */
export function twoOf(pack, level, own) {
  const none = own?.[1] === '-'; // 這本沒有第 2 份（母語寫的書）
  const pick = (i) => { const x = [own?.[i], pack.usual?.[i]].find((c) => c && (i === 0 && c === '*' || can(pack, c))); return x === '*' ? level : x; };
  return [pick(0) || level, none ? '' : pick(1) || (pack.same ? '' : pack.tag)];
}
/** 單頁時看哪一份的代碼（'original'＝原文）。values＝設定；own＝這本單獨選的；view＝在書架上選過看原文或改寫的。小程式那邊是 books.py 的 alone()，兩邊要一樣。 */
export function aloneOf(pack, two, level, values, own, view) {
  const real = (code) => (code === '*' ? level : code === 'original' || can(pack, code) ? code : ''), mine = real(own);
  if (mine) return mine;
  if (view) return view === 'original' ? view : two[0];
  const kind = values.mode === 'compare' ? values.single : values.mode;
  return real(values.alone?.[pack.code]) || (kind === 'original' ? kind : (kind === 'zh' && two[1]) || two[0]);
}
/** 單頁、左頁、右頁現在各是哪一份：{ level 改寫的難度, two, sides, alone }。book＝書架上那一本（level、versions、sides、alone、view），沒有給＝通用設定。 */
export function threeOf(pack, values, book) {
  const level = pack.levels.includes(book?.level) ? book.level : pack.level, two = twoOf(pack, level, book?.versions);
  let sides = book?.sides ?? sidesOf(values, pack.code);
  if (!two[1]) { const old = { compare_left: sides[0], compare_right: sides[1] }; untranslated(old); sides = [old.compare_left, old.compare_right]; }
  return { level, two, sides, alone: aloneOf(pack, two, level, values, book?.alone, book?.view) };
}
/** 單頁看的那一份放哪一格（0、1）：對照也有的就用同一格，沒有的，改寫與練單字放第 1 格、翻譯放第 2 格。打開書時選模式與閱讀頁共用，兩邊不一樣就會去看空的那一格。 */
export function slotOf(two, code) { const at = two.indexOf(code), kin = two.findIndex((x) => x && kinOf(x) === kinOf(code)); return at >= 0 ? at : kin >= 0 ? kin : translated(code) ? 1 : 0; }
/** 三列各是哪一份。 */
export const codesOf = (now) => [now.alone, ...seen(now)];
/** 第 i 列（0 單頁、1 左頁、2 右頁）改成 code，別列不動。改寫的難度（level）跟著單頁的，單頁不是改寫才看左右兩頁；沒有在看的那一格跟著 level。
    together＝同一種、同一級的別列一起換（書架上圈一級、在書裡換難度）：只是想換難度，不會因此多做一份。 */
export function changeOf(now, i, code, together = false) {
  if (together) {
    const all = codesOf(now), old = all[i];
    if (old !== 'original' && code !== 'original' && kinOf(old) === kinOf(code)) return all.reduce((x, c, k) => (c === old ? changeOf(x, k, code) : x), now);
  }
  const next = i ? { ...now, ...put(now, i - 1, code) } : { ...now, alone: code }, { alone, sides } = next, two = [...next.two];
  const level = [alone, ...seen(next)].find(rewritten) ?? now.level;
  if (rewritten(two[0]) && !sides.includes('simple')) two[0] = level;
  return { level, two, sides, alone };
}
/** 通用設定要存的。pack 跟著改成新的。 */
export function saveUsual(pack, values, { level, two, sides, alone }) {
  const { code } = pack, short = (x) => (x === level ? '*' : x);
  pack.level = level;
  pack.usual = [two[0] === level ? '' : two[0], two[1] === (pack.same ? '' : pack.tag) ? '' : two[1]];
  const d = { levels: { [code]: level }, versions: { [code]: pack.usual }, sides: { [code]: sides }, alone: { [code]: short(alone) } };
  Object.assign(values, { sides: { ...values.sides, ...d.sides }, alone: { ...values.alone, ...d.alone } });
  return d;
}
/** 一本書要存的：每一項都寫清楚，之後通用設定怎麼改都不影響它。小程式那邊加入書架時抄的是 books.py 的 _seed()。 */
export const keepOf = ({ level, two, sides, alone }) => ({ level, versions: [two[0] === level ? '*' : two[0], two[1] || '-'], sides, alone: alone === level ? '*' : alone });
/** 三列都一樣嗎。 */
export const alike = (a, b) => codesOf(a).join() === codesOf(b).join();
/** 打開一種還沒勾選的語言，回傳 pack 換成有它的（同一個物件）。 */
export async function openLang(pack, code) {
  const chosen = (await api('GET', '/api/packs')).languages.filter((l) => l.chosen).map((l) => l.code);
  await api('PUT', '/api/settings', { languages: [...chosen, code] });
  const { into, more, mix } = (await api('GET', '/api/packs')).languages.find((l) => l.code === pack.code).book;
  return Object.assign(pack, { into, more, mix });
}

/** 第 i 頁（0 左、1 右）改放 code（'original'＝原文），回傳新的 { two, sides }。
    另一頁正在看的不動：已經有的就拿那一份（兩頁一樣就對調），沒有的放進另一頁沒在用的那一格，改寫優先放第 1 格、翻譯放第 2 格。 */
export function put({ two, sides }, i, code) {
  const side = i ? 'right' : 'left', k = code === 'original' ? -1 : two.indexOf(code);
  if (code === 'original' || k >= 0) return { two, sides: putSide(sides, side, k >= 0 ? SLOTS[k] : 'original') };
  const usual = translated(code) ? 1 : 0, at = usual === SLOTS.indexOf(sides[1 - i]) ? 1 - usual : usual;
  return { two: two.map((x, n) => (n === at ? code : x)), sides: sides.map((x, n) => (n === i ? SLOTS[at] : x)) };
}
/** 每一頁現在是哪一份（'original'＝原文）。 */
export const seen = ({ two, sides }) => sides.map((s) => (s === 'original' ? s : two[SLOTS.indexOf(s)]));

const MORE = 'more:';
let working = Promise.resolve();
/** 正在打開一種語言的話，等它連選的那一項都處理完；要重畫的先等這個，才不會畫到一半的樣子。 */
export const settled = () => working;
/** 一頁的兩個選單排成一列：語言、難度。onPick(代碼)。set(代碼) 照現在的畫。原文是書自己的語言的第一格。
    語言的最後一項〔其他語言〕列出還沒打開的（只有能改設定的電腦上有；打開面板時還不知道的給函式），選了就打開它。original＝要不要有原文；first(改寫的難度)＝選了書自己的語言從哪一格開始；onFail(錯誤)。 */
export function twoPick(pack, name, id, onPick, { original = true, more = false, first = (level) => level, onFail = (e) => console.error('[gr]', e) } = {}) {
  let all = choices(pack);
  const node = el('div', 'gr-which'), say = el('label', '', name), one = (tail) => { const x = el('select', 'gr-input'); x.id = `${id}-${tail}`; return x; };
  const lang = one('lang'), level = one('level');
  say.htmlFor = lang.id;
  level.setAttribute('aria-label', tr`${name}的難度`);
  node.append(say, lang, level);
  let now = '', last = pack.level, others = false; // others＝正在看還沒打開的
  const fill = () => {
    all = choices(pack);
    const list = others ? pack.more.map((x) => new Option(langName(x.code, x.own), MORE + x.code)) : [...all.map(([tag, text]) => new Option(text, tag || 'own')), ...((typeof more === 'function' ? more() : more) && pack.more?.length ? [new Option(tr`其他語言`, MORE)] : [])];
    if (others) { const back = new Option(tr`選一種語言`, ''); back.hidden = true; list.unshift(back); }
    lang.replaceChildren(...list);
  };
  const valueOf = (code) => kinOf(code) || 'own'; // 原文跟改寫是同一種語言，差在右邊選哪一格
  fill();
  const levelsOf = (tag) => all.find(([t]) => t === tag)[2].filter(([v]) => original || v !== 'original');
  const plain = () => { others = false; fill(); lang.value = valueOf(now); };
  lang.addEventListener('blur', () => { if (others) setTimeout(() => { if (others && !node.contains(document.activeElement) && !document.querySelector('.gr-menu')) plain(); }); }); // 沒有選就離開：變回原本的
  lang.addEventListener('change', () => {
    const { value } = lang;
    if (value === MORE) { others = true; fill(); lang.value = ''; lang.dispatchEvent(new CustomEvent('gr:open', { bubbles: true })); return; }
    if (value.startsWith(MORE)) {
      const { tag, code } = pack.more.find((x) => MORE + x.code === value);
      lang.disabled = true;
      working = openLang(pack, code).then(() => { others = false; onPick(tag); }).catch(onFail).then(() => { lang.disabled = false; plain(); });
      return;
    }
    onPick(value === 'own' ? first(last) : startOf(pack, value, last));
  });
  level.addEventListener('change', () => onPick(level.value));
  /** rewrite＝換成改寫時從哪一級開始。 */
  return { node, set(code, rewrite) {
    if (rewrite) last = rewrite;
    const known = lang.options.length;
    if (!others) fill(); // 語言可能多了一種
    if (code === now && known === lang.options.length) { if (!others) lang.value = valueOf(now); return; }
    now = code;
    const tag = kinOf(code);
    if (!others) lang.value = valueOf(code);
    level.replaceChildren(...levelsOf(tag).map(([v, text]) => new Option(text, v)));
    level.value = code;
  } };
}
/** 單頁、左頁、右頁三列：通用設定、第一次使用、要處理什麼、閱讀設定共用。onChange(新的, 剛選的代碼)。回傳 { node, set(現在的) }。 */
export function threePick(pack, id, now, onChange, more) {
  const node = el('div', 'gr-views'), rows = [tr`單頁`, tr`左頁`, tr`右頁`].map((name, i) => twoPick(pack, name, `${id}-${i}`, (code) => { now = changeOf(now, i, code); draw(); onChange(now, code); }, { ...more, first: (level) => (i && codesOf(now)[3 - i] === level ? 'original' : level) })); // 另一頁已經是那一級：停在原文，不然選語言那一下就會把兩頁對調
  const draw = () => { const codes = codesOf(now); rows.forEach((r, i) => r.set(codes[i], now.level)); };
  node.append(...rows.map((r) => r.node));
  draw();
  return { node, set(x) { now = x; draw(); } };
}
/** 一種語言那一組的名稱：通用設定與第一次使用一樣。 */
export const bookOf = (pack) => tr`打開「${langName(pack.code, pack.own)}」的書時`;
