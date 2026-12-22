// 沒有閱讀器的頁面（單詞本、選書頁）用淺色還是深色：跟上次閱讀時一樣，沒讀過就照系統。
const KEY = 'gr-scheme';
export function rememberScheme(dark) { try { localStorage.setItem(KEY, dark ? 'dark' : 'light'); } catch { /* 記不住就照系統 */ } }
export function followScheme(node) {
  const system = matchMedia('(prefers-color-scheme: dark)');
  const set = () => {
    let last = null;
    try { last = localStorage.getItem(KEY); } catch { /* 照系統 */ }
    node.classList.toggle('gr-dark', last ? last === 'dark' : system.matches);
  };
  system.addEventListener('change', set);
  addEventListener('pageshow', set);
  set();
}
