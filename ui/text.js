// 畫面上的字。程式裡照樣寫繁體中文，前面加 tr：tr`做好 ${p}%`。母語是別的語言時，換成那個語言包 ui.json 裡「做好 {0}%」對到的那一句。
// 對照表由 /text.js 放進 window.grText，每一頁都比程式先載入（server.py 的 page()），所以寫在最外層的常數也換得到。母語是繁體中文時對照表是空的，直接用原本的字。
// 句子拆成 `${}` 裡外兩段的，兩段是各自的一句；整句要一起翻得通才拆。掃描與檢查：build/make_strings.py、tests/check_strings.py。
const given = globalThis.grText ?? {}, words = given.words ?? {};
/** 介面用的語言代碼：日期、排序照它。 */
export const locale = given.lang ?? 'zh-Hant';
/** 母語的短名稱：按鈕、清單上「中文」這一格寫的字。 */
export const native = given.native ?? '中文';
/** 裝了的語言包：{代碼: 那種語言自己的名稱}。 */
export const tongues = given.tongues ?? {};

/** 書庫給的作者用「、」隔開，換成這個語言的寫法。 */
export const authors = (s) => (/^(zh|ja)/.test(locale) || !s ? s : s.replaceAll('、', ' & '));

/** 幾句接在一起：中文、日文直接接，其他語言中間空一格。空的跳過。 */
export const joined = (...parts) => parts.filter(Boolean).join(/^(zh|ja)/.test(locale) ? '' : ' ');

const keys = new WeakMap(); // 同一行程式每次拿到的是同一個 parts，鑰匙只組一次
/** 「{0}」放第幾個值，可以換位置；「{0|字|字們}」看那個值是不是 1 選一個，不印數字。 */
const fill = (text, args) => text.replace(/\{(\d+)(?:\|([^{}|]*)\|([^{}|]*))?\}/g, (_, i, one, many) => (one === undefined ? args[i] : String(args[i]) === '1' ? one : many));
export function tr(parts, ...args) {
  let key = keys.get(parts);
  if (key === undefined) keys.set(parts, key = parts.reduce((all, s, i) => `${all}{${i - 1}}${s}`));
  return Object.hasOwn(words, key) ? fill(words[key], args) : parts.reduce((all, s, i) => all + args[i - 1] + s);
}
