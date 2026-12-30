// 練單字：把一段文字裡的幾個詞換成要學的字。小程式只存「哪個詞可以換成哪個字」（mix.py），換多少、先換哪幾個在這裡決定，拉比例不用再問模型。
// 換好的一句裡，換進去的字用三個書裡不會有的字元包著：開頭、要學的字、中間、原本的詞、結尾；marks.js 的 fill() 畫成 <gr-mix>。
import { tr } from '/ui/text.js';

/** 閱讀設定與級數那顆的面板共用；範圍跟 settings.py 的 mix_ratio 一樣。 */
export const MIX = { min: 1, max: 20, name: tr`練單字換多少（%）`, line: tr`換進去的字加底線`, note: tr`先換該複習的，再換沒學過的。` };

export const OPEN = '\ue000', MID = '\ue001', SHUT = '\ue002';
const MARK = new RegExp(`${OPEN}([^${MID}]*)${MID}([^${SHUT}]*)${SHUT}`, 'g');
/** 換回原本的詞。 */
export const plain = (s) => s.replace(MARK, '$2');
/** 看到的樣子（換進去的字，沒有記號）。 */
export const shown = (s) => s.replace(MARK, '$1');
/** 一句拆成 [字, 原本的詞]；沒有換的那幾段第二個是空的。 */
export function parts(s) {
  const out = [];
  let at = 0;
  for (const m of s.matchAll(MARK)) { if (m.index > at) out.push([s.slice(at, m.index), '']); out.push([m[1], m[2]]); at = m.index + m[0].length; }
  if (at < s.length) out.push([s.slice(at), '']);
  return out;
}

/** 固定的「亂數」0～1：同一段每次都一樣，翻回來才不會換了別的字。 */
function chance(text) {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  h = Math.imul(h ^ (h >>> 15), 2246822507);
  return ((h ^ (h >>> 13)) >>> 0) / 4294967296;
}
const letters = (s) => s.replace(/[^\p{L}\p{N}]/gu, '').length;

/** base＝每句原本的文字（沒翻好的是 null）、picks＝每句的「詞=字|詞=字」。ratio＝每一百個字換幾個字；words＝{ first 先換的, known 已經會的 }。
    一段換幾個照長度算，除不盡的用固定的亂數決定進不進位：短的段落不會永遠一個都沒有，整本平均剛好是那個比例。 */
export function compose(base, picks, { ratio, key, words }) {
  const all = [];
  base.forEach((s, n) => {
    const taken = [];
    for (const x of s ? (picks[n] ?? '').split('|') : []) {
      const [from, to] = x.split('='), at = to ? s.indexOf(from) : -1;
      if (at < 0 || taken.some(([a, b]) => at < b && at + from.length > a)) continue; // 翻譯重做過、改了譯名：找不到的就不換
      taken.push([at, at + from.length]);
      all.push({ n, at, from, to, rank: (words?.first.has(to) ? 0 : words?.known.has(to) ? 2 : 1) + chance(`${key} ${n} ${from}`) * 0.99 });
    }
  });
  if (!all.length) return base;
  const size = all.reduce((sum, x) => sum + letters(x.from), 0) / all.length, whole = base.reduce((sum, s) => sum + letters(s ?? ''), 0);
  const use = all.sort((a, b) => a.rank - b.rank).slice(0, Math.floor(whole * ratio / 100 / size + chance(key)));
  return base.map((s, n) => {
    let out = s;
    for (const x of use.filter((y) => y.n === n).sort((a, b) => b.at - a.at)) out = out.slice(0, x.at) + OPEN + x.to + MID + x.from + SHUT + out.slice(x.at + x.from.length);
    return out;
  });
}
