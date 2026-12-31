// 閱讀設定的名稱。設定面板（setup.js）與設定檔（share.js）寫的是同一個。
import { tr } from '/ui/text.js';
import { MIX } from './mix.js';

export const NUMBERS = { // 設定名稱 → [說明, 每按一下加多少, 畫面上的 1 等於多少, 滑桿一格多少]
  pages_first: [tr`先備好幾頁`, 1], pages_stock: [tr`最多備幾頁`, 1], near_levels: [tr`上下各備幾級`, 1], near_pages: [tr`相鄰難度多備幾頁`, 1],
  dwell_ms: [tr`停留幾秒才開始`, 500, 1000], batch_words: [tr`一批約幾個字`, 50], retries: [tr`漏句重送幾次`, 1], mark_seconds: [tr`句子標記留幾秒`, 1], mix_ratio: [MIX.name, 1, 1, 1],
  compare_ratio: [tr`左邊佔幾 %`, 5, 1, 1], compare_gap: [tr`中間空隙`, 8, 1, 4], compare_margin: [tr`左右邊距`, 8, 1, 4], compare_edge: [tr`上下邊距`, 8, 1, 4], compare_dim: [tr`原文調淡幾 %`, 10, 1, 5],
};
export const KEYS = { key_easier: tr`更簡單`, key_harder: tr`更難`, key_compare: tr`開關對照`, key_swap: tr`換成改寫` };
export const keyName = (k) => ({ ' ': tr`空白鍵`, ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→', PageUp: 'PgUp', PageDown: 'PgDn' })[k] ?? k;
