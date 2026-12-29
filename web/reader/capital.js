// 書用標籤包住、放大的首字：大小寫死的（px、rem、x-large…）不會跟著內文的字級變，內文調大之後反而比旁邊的字小。
// 章節載入時換成相對的（內文照 16 px 算，跟閱讀器換行內 px 的做法一樣）。只加行內樣式、不動節點，位置不受影響。
const BASE_PX = 16, BIG = 1.2, MOST = 3; // MOST＝連引號最多幾個字才算「只包住首字」
const BLOCKS = 'p,li,blockquote,dd,div';

export function scaleCapitals(doc) {
  const css = doc.defaultView && ((e) => parseFloat(doc.defaultView.getComputedStyle(e).fontSize));
  if (!css || !doc.body) return;
  // 閱讀器排好之前框是 display:none，Firefox 這時量不到任何樣式：先打開，量完還原
  const frame = doc.defaultView.frameElement, shut = frame?.style.display === 'none';
  if (shut) frame.style.display = 'block';
  for (const el of doc.body.querySelectorAll(BLOCKS)) {
    const t = doc.createTreeWalker(el, NodeFilter.SHOW_TEXT, (n) => (n.data.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP)).nextNode();
    const tags = []; // 從外到內
    for (let e = t?.parentElement; e && e !== el; e = e.parentElement) tags.unshift(e);
    if (!tags.length || tags.some((e) => e.matches(BLOCKS)) || tags[0].textContent.trim().length > MOST || el.textContent.trim().length <= MOST) continue;
    // 內文換兩種大小各量一次：不跟著變的就是寫死的
    const was = [el.style.getPropertyValue('font-size'), el.style.getPropertyPriority('font-size')];
    const [one, two] = [BASE_PX, BASE_PX * 2].map((px) => { el.style.setProperty('font-size', `${px}px`, 'important'); return [el, ...tags].map(css); });
    if (was[0]) el.style.setProperty('font-size', ...was); else el.style.removeProperty('font-size');
    if (!el.getAttribute('style')) el.removeAttribute('style');
    if (Math.max(...one) <= BASE_PX * BIG) continue;
    tags.forEach((e, k) => { if (one[k + 1] === two[k + 1]) e.style.setProperty('font-size', `${+(one[k + 1] / one[k]).toFixed(4)}em`, 'important'); });
  }
  if (shut) frame.style.display = 'none';
}
