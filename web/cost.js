// 外部 API 要花多少：估一本書、把 token 與錢寫成一句話。
import { locale, tr } from '/ui/text.js';
import { translated } from './two.js';

const BOOK_WORDS = 100000;
/** 每個原文字大約用幾個 token：[輸入, 輸出]。用字元數推的；真的做過夠多字之後，改用那一家實際的比例（source.rates）。 */
const GUESS = { simple: [2.6, 1.6], ZH: [2.3, 2.0] };
const SIGN = { USD: 'US$', TWD: 'NT$', CNY: 'CN¥', EUR: '€', JPY: 'JP¥' };

export const money = (n, currency) => `${SIGN[currency]}${n >= 100 ? Math.round(n).toLocaleString() : n >= 1 || !n ? n.toFixed(2) : n.toPrecision(2)}`;
const EAST = /^(zh|ja|ko)/.test(locale); // 用萬、億數的語言；其他的用 K、M
const short = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e4 ? `${Math.round(n / 1e3).toLocaleString()}K` : n.toLocaleString());
export const tokens = (n) => (!EAST ? short(n) : n >= 1e8 ? tr`${(n / 1e8).toFixed(1)} 億` : n >= 1e5 ? tr`${Math.round(n / 1e4).toLocaleString()} 萬` : n >= 1e4 ? tr`${(n / 1e4).toFixed(1)} 萬` : n.toLocaleString());

/** 這一級（A2…C1、ZH）每個字用幾個 token；known＝是實際量到的。 */
export function rate(source, kind) {
  const got = source.rates?.[kind];
  return { per: got ?? GUESS[translated(kind) ? 'ZH' : 'simple'], known: !!got };
}
/** 試一次大約多少 token。原文很短，固定要送的提示詞占大部分，所以從字元數算：英文約 4 個字元一個 token，中文約一個字一個。 */
export function tryCost(source, sent, words, times) {
  const wide = (sent.match(/[^\x00-\u024f]/g) ?? []).length, a = times * Math.round((sent.length - wide) / 4 + wide), b = times * Math.round(words * 2 + 10), { price_in: x, price_out: y, currency } = source;
  return tr`約 ${tokens(a + b)} token${x == null || y == null ? '' : tr`，${money((a * x + b * y) / 1e6, currency)}`}`;
}
/** 做這麼多字要多少 token 與錢；沒填價格時 cost 是 null。 */
export function cost(source, kind, words) {
  const { per: [a, b], known } = rate(source, kind), { price_in: x, price_out: y } = source, tokIn = a * words, tokOut = b * words;
  return { tokens: tokIn + tokOut, cost: x == null || y == null ? null : (tokIn * x + tokOut * y) / 1e6, known };
}
/** 一本 10 萬字的書：改寫一級多少、中文多少、一塊錢可以用多少。 */
export function bookText(source, level) {
  const one = cost(source, level, BOOK_WORDS), zh = cost(source, 'ZH', BOOK_WORDS), how = one.known || zh.known ? tr`照你實際用過的算` : tr`粗估，用過之後會照實際的算`;
  if (one.cost === null) return tr`一本 10 萬字的書：改寫 ${level} 約 ${tokens(one.tokens)} token，中文約 ${tokens(zh.tokens)}（${how}）。填了價格就會換算成錢。`;
  const c = source.currency, per = one.cost ? tr`${SIGN[c]}1 約可以用 ${tokens(Math.round(one.tokens / one.cost))} token。` : '';
  return tr`一本 10 萬字的書：改寫 ${level} 約 ${money(one.cost, c)}，中文約 ${money(zh.cost, c)}（${how}）。${per}`;
}
