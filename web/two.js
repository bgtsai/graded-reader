// 一本書看哪兩份：一份＝語言＋難度（代碼 B1＝改寫、ZH／T-ja＝翻譯自動、T-ja@N3＝翻譯成那一級，看 packs.py 的 aim）。
// 畫面上照舊叫 simple（第 1 份）、zh（第 2 份），兩個都可以放任何一份；左頁、右頁放哪一個看 sides.js。
import { el } from '/ui/gr-ui.js';
import { locale, native, tongues, tr } from '/ui/text.js';
import { homeTag } from './hanzi.js';
import { putSide } from './sides.js';

const SLOTS = ['simple', 'zh'], CODE = /^(ZH|T-[A-Za-z0-9-]+)(?:@(.+))?$/;
/** 練單字：`~en@B2` 換在書上、`ZH~en@B2` 換在翻譯上 → { base, lang, level }；不是練單字是 null。 */
export const mixed = (code) => { const m = /^(ZH|T-[A-Za-z0-9-]+)?~([A-Za-z0-9-]+)@(.+)$/.exec(code ?? ''); return m && { base: m[1] ?? '', lang: m[2], level: m[3] }; };
/** 一份的代碼 → [翻譯的代碼, 指定的難度]；改寫是 ['', '']，難度自動的第二個是空的。練單字看它換在哪一份上。 */
export const aim = (code) => { const x = mixed(code), m = x ? null : CODE.exec(code ?? ''); return m ? [m[1], m[2] ?? ''] : [x?.base ?? '', '']; };
export const translated = (code) => !!aim(code)[0];
/** 改寫的某一級（不是翻譯、不是練單字）。 */
export const rewritten = (code) => !!code && !translated(code) && !mixed(code);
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
/** 可以選的語言：[翻譯的代碼（改寫是空的）, 名稱, 每一級的 [代碼, 名稱]]。 */
export const choices = (pack) => [['', tr`改寫`, pack.levels.map((l) => [l, l])],
  ...(pack.into ?? []).map((x) => [x.tag, tongueOf(pack, x.tag), [[x.tag, tr`自動`], ...x.levels.map((l) => [`${x.tag}@${l}`, l])]]),
  ...(pack.mix ?? []).map((m) => { const kin = `${pack.same ? '' : pack.tag}~${m.code}`; return [kin, tr`練單字 ${langName(m.code, m.own)}`, m.levels.map((l) => [`${kin}@${l}`, l])]; })];
/** 選了一種還沒選難度：練單字從這本書平常的難度開始，沒有那一級就從中間。 */
export const startOf = (pack, kin, level) => { const all = kin.includes('~') ? choices(pack).find(([t]) => t === kin)[2] : null; return all ? (all.find(([, l]) => l === level) ?? all[all.length >> 1])[0] : kin; };
const can = (pack, code) => choices(pack).some(([, , all]) => all.some(([v]) => v === code));

/** 現在是哪兩份。level＝這本的難度，own＝這本單獨選的（book_state 的 versions，'*'＝要改寫）。小程式那邊是 books.py 的 versions()，兩邊要一樣。 */
export function twoOf(pack, level, own) {
  const pick = (i) => { const x = [own?.[i], pack.usual?.[i]].find((c) => c && (i === 0 && c === '*' || can(pack, c))); return x === '*' ? level : x; };
  return [pick(0) || level, pick(1) || (pack.same ? '' : pack.tag)];
}
/** 換了之後要存什麼：改寫的難度另外存（level），這裡只記跟平常不一樣的。 */
export const keepOf = (pack, two) => { const usual = pack.usual ?? ['', '']; return [!rewritten(two[0]) ? two[0] === usual[0] ? '' : two[0] : usual[0] ? '*' : '', two[1] === (usual[1] || (pack.same ? '' : pack.tag)) ? '' : two[1]]; };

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

/** 一頁的兩個選單排成一列：語言、難度。onPick(代碼)。set(代碼) 照現在的畫。難度沒有得選的（原文）停用。 */
export function twoPick(pack, name, id, onPick) {
  const node = el('div', 'gr-which'), all = choices(pack), say = el('label', '', name), one = (tail) => { const x = el('select', 'gr-input'); x.id = `${id}-${tail}`; return x; };
  const lang = one('lang'), level = one('level');
  say.htmlFor = lang.id;
  level.setAttribute('aria-label', tr`${name}的難度`);
  node.append(say, lang, level);
  lang.append(new Option(tr`原文`, 'original'), ...all.map(([tag, text]) => new Option(text, tag || 'own')));
  let now = '', last = pack.level;
  const levelsOf = (tag) => all.find(([t]) => t === tag)[2];
  lang.addEventListener('change', () => onPick(lang.value === 'original' ? 'original' : lang.value === 'own' ? last : startOf(pack, lang.value, last)));
  level.addEventListener('change', () => onPick(level.value));
  /** rewrite＝換成改寫時從哪一級開始。 */
  return { node, set(code, rewrite) {
    if (rewrite) last = rewrite;
    if (code === now) return;
    now = code;
    const tag = kinOf(code), none = code === 'original';
    lang.value = none ? 'original' : tag || 'own';
    level.replaceChildren(...(none ? [new Option('—', '')] : levelsOf(tag).map(([v, text]) => new Option(text, v))));
    level.value = none ? '' : code;
    level.disabled = none;
  } };
}
