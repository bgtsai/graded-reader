// 簡繁：〔原樣｜繁體｜簡體〕只改看到的字，存的、送給小程式的都是原本的字。
// 三種來源各自看該不該轉：書的內文（中文書才轉，本來就是那一種就不動）、母語的翻譯與解釋、詞典（一律是繁體）。
import { locale } from '/ui/text.js';

const CHINESE = /^(zh|yue)\b/i, HAN = /[\u3400-\u9fff\uf900-\ufaff]/, KANA = /[\u3040-\u30ff]/;
const PIECE = /[\p{P}\p{S}\s]+|[^\p{P}\p{S}\s]+/gu; // 詞不會跨標點，所以一小塊一小塊轉，位置才對得回去
const LONG_WAYS = { hant: { from: 'cn', to: 'twp' }, hans: { from: 'twp', to: 'cn' } };
const ALREADY = 0.05;  // 轉了只差這麼少的字，書本來就是那一種（剩下的是兩種都有的字，轉了反而錯）
const MOSTLY = 1 / 3;  // 沒標語言的書：漢字超過這麼多才算中文
/** 母語是哪一種中文：hant／hans；不是中文就是空的。 */
export const HOME = !CHINESE.test(locale) ? '' : /hans/i.test(locale) ? 'hans' : 'hant';

const same = (s) => s;
let want = 'as', to = same, plain = same, book = false, turned = false;

/** choice＝設定 script；tag＝書的語言（沒標是空的）。要用到轉換表才去拿。 */
export async function useScript(choice, tag = null) {
  want = choice;
  book = tag === null ? false : !tag ? null : CHINESE.test(tag);
  to = plain = same;
  const needed = want !== 'as' && (HOME || book !== false) ? want : HOME === 'hans' ? 'hans' : '';
  if (!needed) return;
  try {
    const { Converter } = await import('./vendor/opencc.js'), turn = Converter(LONG_WAYS[needed]);
    if (needed === want) to = turn;
    if (needed === 'hans' && HOME) plain = turn;
  } catch (e) { console.error('[gr] 簡繁的轉換表載不進來，照原本的字顯示', e); }
}
/** 書的內文會不會轉（沒標語言的要看到內文才知道）。 */
export const convertsBook = () => want !== 'as' && to !== same && book !== false;
/** 這本書已經知道不是中文：換一種時不用重新打開。 */
export const foreign = () => book === false;
/** 母語寫的：翻譯、模型的解釋。 */
export const homeText = (s) => (s && HOME && want !== 'as' && want !== HOME ? to(s) : s);
/** 翻成這種語言的內容要過哪一個：自己母語的才換簡繁。 */
export const foreignText = (lang) => (lang === homeTag() ? homeText : same);
/** 詞典的解釋：檔案裡是繁體。 */
export const dictText = (s) => (s ? plain(s) : s);
/** 書的文字（補原文的句子、卡片上的原文）。 */
export const bookText = (s) => (s && turned ? to(s) : s);
/** 翻譯的字型與斷行照這個。 */
export const homeTag = () => { const kind = HOME && (want === 'as' ? HOME : want); return kind ? { hant: 'zh-Hant-TW', hans: 'zh-Hans' }[kind] : locale; };

// ---- 書的內文 ----
const was = new WeakMap(); // 轉過的文字節點 → { text 原本的字, cuts 每一小塊的開頭 [原本第幾個字, 現在第幾個字]，字數沒變就沒有 }

/** 段落的文字一律用原本的：身分是內文雜湊，換一種看也要是同一段。 */
export const rawOf = (n) => was.get(n)?.text ?? n.data;
const move = (n, at, a, b, max) => {
  const cuts = was.get(n)?.cuts;
  if (!cuts) return at;
  const k = Math.max(0, cuts.findLastIndex((c) => c[a] <= at));
  return Math.min(cuts[k][b] + at - cuts[k][a], cuts[k + 1]?.[b] ?? max);
};
/** 原本第 at 個字在畫面上是這個節點的第幾個；rawAt 反過來。 */
export const shownAt = (n, at) => move(n, at, 0, 1, n.data.length);
export const rawAt = (n, at) => move(n, at, 1, 0, rawOf(n).length);

const isChinese = (text) => !KANA.test(text) && (text.match(/\p{Script=Han}/gu)?.length ?? 0) > (text.match(/\p{L}/gu)?.length ?? 0) * MOSTLY;

/** 一章的內文換成要看的那一種。閱讀器在章節載入、排版之前叫它，搜尋讀的那一份也是。 */
export function convertDoc(doc) {
  const root = doc?.body ?? doc?.documentElement;
  if (!root || !convertsBook()) return 0;
  const walk = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT), found = [];
  let all = '', han = 0, differ = 0;
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    if (/^(script|style)$/i.test(n.parentElement?.localName ?? '')) continue;
    all += n.data;
    const other = n.parentElement?.closest('[lang]')?.lang; // 中文書裡夾的日文不轉
    if (!HAN.test(n.data) || (other && /^(ja|ko)\b/i.test(other)) || KANA.test(n.data)) continue;
    const made = [], cuts = [];
    let from = 0, at = 0;
    for (const one of n.data.match(PIECE)) {
      const now = HAN.test(one) ? to(one) : one;
      cuts.push([from, at]);
      made.push(now);
      from += one.length;
      at += now.length;
      if (now.length === one.length) for (let i = 0; i < one.length; i++) { if (HAN.test(one[i])) { han++; differ += one[i] !== now[i]; } }
    }
    const text = made.join('');
    if (text !== n.data) found.push([n, text, cuts.every(([a, b]) => a === b) && text.length === n.data.length ? null : cuts]);
  }
  if (book === null && !isChinese(all)) return 0;
  if (differ <= han * ALREADY) return 0;
  for (const [n, text, cuts] of found) { was.set(n, { text: n.data, cuts }); n.data = text; }
  turned = true;
  return found.length;
}
