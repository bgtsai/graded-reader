// 書頁上的點擊與快速鍵。書在 iframe 裡，外層與書的文件都要掛。
const BUSY = '.cwfm-panel.cwfm-open,.cwfm-confirm-overlay,.cwfm-cp'; // 閱讀器自己的面板開著
const typing = (n) => !!n?.closest?.('input,textarea,select,[contenteditable]:not([contenteditable="false"])');

export function attachInput(flow, bar, view) {
  const { settings } = flow;

  /** 閱讀器的左右點擊區會翻頁，那一下不能又拿來換改寫。 */
  function inTurnZone(e) {
    const s = window.__cwfm.settings, zone = Math.min(s.tapZoneWidthPx ?? 80, innerWidth / 2);
    if (!s.tapZoneEnabled || s.flow === 'scrolled' || e.pointerType === 'mouse') return false;
    const f = e.target.ownerDocument.defaultView.frameElement, x = e.clientX + (f ? f.getBoundingClientRect().left : 0);
    return x <= zone || x >= innerWidth - zone;
  }

  function onClick(e) {
    const doc = e.target.ownerDocument;
    if (doc === document && !e.target.closest('foliate-view')) return;
    if (bar.open || (doc === document && bar.wasOpen)) { bar.closePops(); return; } // 面板開著時點書頁，只關面板
    if (e.button || e.target.closest('a[href]') || inTurnZone(e)) return;
    const sel = doc.getSelection();
    if (sel && !sel.isCollapsed) return;
    if (flow.press(e)) return;
    const gap = e.target.closest('gr-s.gr-gap');
    if (gap) {
      const f = doc.defaultView.frameElement.getBoundingClientRect();
      const c = [...gap.getClientRects()].find((r) => e.clientY >= r.top - 2 && e.clientY <= r.bottom + 2 && e.clientX >= r.left - 2 && e.clientX <= r.right + 2) ?? gap.getClientRects()[0];
      bar.openGap(flow.keyOf(gap), { left: c.left + f.left, width: c.width, top: c.top + f.top, bottom: c.bottom + f.top });
    }
  }

  function onKey(e) {
    if (e.key === 'Escape' && bar.open) { bar.closePops(); return; }
    if (e.ctrlKey || e.altKey || e.metaKey || e.isComposing || typing(e.target) || document.querySelector(BUSY)) return;
    const act = { [settings.key_easier]: () => flow.step(-1), [settings.key_harder]: () => flow.step(1), [settings.key_swap]: () => flow.press() }[e.key];
    // 焦點在按鈕或連結上時，Enter 是按那顆按鈕
    if (!act || (e.key === 'Enter' && e.target.closest?.('button,a[href],[role="button"]'))) return;
    if (act() !== false) e.preventDefault();
  }

  const attach = (doc) => { doc.addEventListener('click', onClick); doc.addEventListener('keydown', onKey); };
  attach(document);
  view.addEventListener('load', ({ detail: { doc } }) => attach(doc));
  for (const { doc } of view.renderer.getContents()) attach(doc);
}
