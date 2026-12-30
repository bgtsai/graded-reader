// 上傳的字型檔存在這個瀏覽器裡（閱讀器的 cwfm-fonts），設定裡只有名稱。

/** 還沒有那個資料庫時要建成跟閱讀器一樣的，不然閱讀器之後會打不開。 */
const store = (mode, ask) => new Promise((done, wrong) => {
  const open = indexedDB.open('cwfm-fonts', 1);
  open.onupgradeneeded = () => open.result.createObjectStore('fonts', { keyPath: 'id' });
  open.onerror = () => wrong(open.error);
  open.onsuccess = () => {
    const tx = open.result.transaction('fonts', mode), got = ask(tx.objectStore('fonts'));
    tx.oncomplete = () => { open.result.close(); done(got.result ?? null); };
    tx.onerror = tx.onabort = () => { open.result.close(); wrong(tx.error); };
  };
});
/** { id, data, format }；沒有、拿不到都是 null。 */
export const fontOf = (id) => store('readonly', (s) => s.get(id)).catch(() => null);
export const keepFont = (font) => store('readwrite', (s) => s.put(font));
export const dropFont = (id) => store('readwrite', (s) => s.delete(id)).catch(() => null);
