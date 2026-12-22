// 量目前頁與後面幾頁各有哪些段落。單位是「頁」，捲動模式是一個畫面的高度。

/** 內容往右（捲動模式往下）離這一頁的開頭幾頁。 */
function ruler(renderer, doc) {
  const f = doc.defaultView.frameElement.getBoundingClientRect(), o = renderer.getBoundingClientRect(), { size } = renderer;
  // 分頁時每個框只在一欄裡，用左緣就知道在哪一頁；捲動時一段可能跨好幾個畫面
  if (renderer.scrolled) return (c) => [Math.floor((c.top + f.top - o.top + 1) / size), Math.floor((c.bottom + f.top - o.top - 1) / size)];
  const left = f.left - size + renderer.start;
  return (c) => { const k = Math.floor((c.left + f.left - left + 1) / size); return [k, k]; };
}

/** [[段落編號…]…]，第 0 個是目前頁，最多 count 頁。 */
export function pagesFrom(renderer, doc, els, count) {
  const at = ruler(renderer, doc), pages = [[]];
  for (let i = 0; i < els.length; i++) {
    let first = Infinity;
    for (const c of els[i].getClientRects()) {
      if (!c.width || !c.height) continue;
      const [a, z] = at(c);
      first = Math.min(first, a);
      for (let k = Math.max(0, a); k <= Math.min(z, count - 1); k++) {
        while (pages.length <= k) pages.push([]);
        if (pages[k].at(-1) !== i) pages[k].push(i);
      }
    }
    if (first !== Infinity && first >= count) break;
  }
  return pages;
}
