// 這本書的語言怎麼找字：有空格的照空格與撇號，沒有空格的（日文、中文、泰文）問瀏覽器。資料來自書的語言包（packs.py 的 public）。
/** 字跟字之間沒有空格的文字。 */
export const SPACELESS = /[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]/;
/** 這種語言的句子之間要不要空一格。 */
export const gapOf = (lang) => (/^(zh|yue|ja|th|lo|km|my)\b/i.test(lang) ? '' : ' ');

// 連字號連著的算一個字；撇號在字中間（don't、o'clock），或是 'tis 這種開頭省略的（前面是字母時，那個撇號已經被前一個字吃掉，不用另外排除）
const WORD = /['’](?:tis|twas|twill|em|cause)(?![\p{L}\p{M}])|[\p{L}\p{M}\d]+(?:['’‐‑\u00ad-][\p{L}\p{M}\d]+)*/giu;
let spaced = true, elide = new Set(), cutter = null, gap = ' ';

export function use(pack) {
  spaced = pack.spaced;
  gap = gapOf(pack.code);
  elide = new Set(pack.elide ?? []);
  cutter = spaced || !Intl.Segmenter ? null : new Intl.Segmenter(pack.code, { granularity: 'word' });
}
/** 改寫的句子之間放什麼。 */
export const between = () => gap;
/** 一段文字裡的每個字：[從第幾個字開始, 字]。 */
export function wordsIn(text) {
  if (!spaced) return cutter ? [...cutter.segment(text)].filter((s) => s.isWordLike).map((s) => [s.index, s.segment]) : [...text.matchAll(/\p{L}/gu)].map((m) => [m.index, m[0]]); // 太舊的瀏覽器：一個字一個字，要更長的用拖的選
  return [...text.matchAll(WORD)].map((m) => {
    const cut = elide.size ? /['’]/.exec(m[0]) : null; // 法文的 l’homme：查的是 homme
    return cut && elide.has(m[0].slice(0, cut.index).toLowerCase()) ? [m.index + cut.index + 1, m[0].slice(cut.index + 1)] : [m.index, m[0]];
  });
}
/** 是這本書的字嗎。有空格的語言，點到旁邊的中文、數字不算。 */
export const readable = (text) => /\p{L}/u.test(text) && !(spaced && SPACELESS.test(text) && !/\p{Script=Latin}/u.test(text));
/** 大約幾個字：沒有空格的兩個字元算一個。 */
export const countWords = (s) => (spaced || !SPACELESS.test(s) ? s.match(/\S+/g)?.length ?? 0 : Math.ceil(s.replace(/\s+/g, '').length / 2));
