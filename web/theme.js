// 沒有閱讀器的頁面（書架、單詞本、複習、第一次使用）用淺色還是深色：預設跟上次閱讀時一樣（沒讀過就照系統），也可以在〔設定〕固定一種。
// 每個瀏覽器各記各的：書頁的深淺本來就是每台裝置自己的。
const KEY = 'gr-scheme', OWN = 'gr-shelf-scheme';
const read = (key) => { try { return localStorage.getItem(key); } catch { return null; } };
const follow = new Set();
export function rememberScheme(dark) { try { localStorage.setItem(KEY, dark ? 'dark' : 'light'); } catch { /* 記不住就照系統 */ } }
/** book（跟著書）、light、dark。 */
export const shelfScheme = () => (['light', 'dark'].includes(read(OWN)) ? read(OWN) : 'book');
export function setShelfScheme(v) {
  try { if (v === 'book') localStorage.removeItem(OWN); else localStorage.setItem(OWN, v); } catch { /* 這一頁照樣換，只是記不住 */ }
  for (const set of follow) set(v);
}
export function followScheme(node) {
  const system = matchMedia('(prefers-color-scheme: dark)');
  const set = (own = shelfScheme()) => {
    const v = own === 'book' ? read(KEY) : own, dark = v ? v === 'dark' : system.matches;
    // 開著的對話框、選單也在 body 裡，自己帶深淺的一起換
    node.classList.toggle('gr-dark', dark);
    dispatchEvent(new Event('gr:scheme')); // 自己畫的東西（選中那一格的玻璃）要照新的顏色重畫
  };
  follow.add(set);
  system.addEventListener('change', () => set());
  addEventListener('pageshow', () => set());
  addEventListener('storage', (e) => { if (!e.key || e.key === KEY || e.key === OWN) set(); }); // 別的分頁改了
  set();
}
