// 書頁上的點擊與快速鍵。書在 iframe 裡，外層與書的文件都要掛。
import { Hover } from './hover.js';
import { wordAt } from './words.js';

const BUSY = '.cwfm-panel.cwfm-open,.cwfm-confirm-overlay,.cwfm-cp'; // 閱讀器自己的面板開著
const typing = (n) => !!n?.closest?.('input,textarea,select,[contenteditable]:not([contenteditable="false"])');

const DOUBLE_MS = 300, DOUBLE_PX = 10; // 這麼快、這麼近的第二下＝查整句
const DRAG_PX = 5;

export function attachInput(flow, bar, view, card) {
  const { settings } = flow;
  let last = null; // 上一下點擊；used＝那一下已經拿去換改寫了
  let down = null;
  let by = 'mouse'; // 最後一下是用什麼按的。iOS Safari 的 click 不可靠：舊的沒有 pointerType，新的把手指說成 mouse（WebKit 239810、282988）

  /** 閱讀器的左右點擊區會翻頁，那一下不能又拿來換改寫。 */
  function inTurnZone(e) {
    const s = window.__cwfm.settings, zone = Math.min(s.tapZoneWidthPx ?? 80, innerWidth / 2), mine = flow.inCompare(e.target);
    if (!s.tapZoneEnabled || (s.flow === 'scrolled' && !mine) || by === 'mouse') return false;
    const f = e.target.ownerDocument.defaultView.frameElement, x = e.clientX + (f ? f.getBoundingClientRect().left : 0);
    const left = x <= zone;
    if (!left && x < innerWidth - zone) return false;
    // 觸控：閱讀器只認書上的點擊，對照的頁面要自己翻
    if (mine) { if (left) flow.mod.turnLeft(); else flow.mod.turnRight(); } // 走閱讀器的入口，才有翻頁時的箭頭；左右對調也在那裡面
    return true;
  }

  function onClick(e) {
    const doc = e.target.ownerDocument;
    if (doc === document && !e.target.closest('foliate-view')) return;
    const before = last, sel = doc.getSelection(), first = last = { t: performance.now(), x: e.clientX, y: e.clientY, doc, used: false };
    if (before?.doc === doc && first.t - before.t < DOUBLE_MS && Math.hypot(first.x - before.x, first.y - before.y) < DOUBLE_PX) {
      last = null;
      sel?.removeAllRanges(); // 瀏覽器自己會把連點兩下的字選起來
      if (!before.used) { bar.closePops(); card.sentence(e); }
      return;
    }
    if (bar.open || (doc === document && bar.wasOpen)) { // 面板開著時點書頁，只關面板
      bar.closePops();
      if (e.detail > 1) sel?.removeAllRanges();
      return;
    }
    if (e.button || e.target.closest('a[href]') || inTurnZone(e)) { first.used = true; return; }
    if (sel && !sel.isCollapsed) return;
    if (onNote(e)) return;
    if (flow.press(e)) { first.used = true; return; }
    const gap = e.target.closest('gr-s.gr-gap');
    if (gap) {
      const f = doc.defaultView.frameElement.getBoundingClientRect();
      const c = [...gap.getClientRects()].find((r) => e.clientY >= r.top - 2 && e.clientY <= r.bottom + 2 && e.clientX >= r.left - 2 && e.clientX <= r.right + 2) ?? gap.getClientRects()[0];
      bar.openGap(flow.keyOf(gap), flow.inCompare(gap) ? flow.cmp.hit(gap).side : flow.mode === 'zh' ? 'zh' : 'simple', { left: c.left + f.left, width: c.width, top: c.top + f.top, bottom: c.bottom + f.top });
      return;
    }
    card.word(e);
  }

  /** 點到自己畫的書籤標示：閱讀器會開書籤。 */
  const onNote = (e) => !!view.renderer.getContents().find((c) => c.doc === e.target.ownerDocument)?.overlayer?.hitTest(e)[0];

  /** 拖曳選了一段。放開之後選取才算定下來。 */
  function onUp(e) {
    const from = down, doc = e.target.ownerDocument ?? e.target;
    down = null;
    if (doc === document || !from || (e.pointerType === 'mouse' && Math.hypot(e.clientX - from.x, e.clientY - from.y) < DRAG_PX)) return;
    setTimeout(() => {
      const sel = doc.getSelection();
      if (sel?.rangeCount && !sel.isCollapsed && !bar.open) card.selection(sel);
    });
  }

  function onKey(e) {
    if (e.key === 'Escape' && (bar.open || card.lit)) { bar.closePops(); return; }
    if (e.ctrlKey || e.altKey || e.metaKey || e.isComposing || typing(e.target) || document.querySelector(BUSY)) return;
    const act = { [settings.key_easier]: () => flow.step(-1), [settings.key_harder]: () => flow.step(1), [settings.key_swap]: () => flow.press(), [settings.key_compare]: () => flow.toggleCompare() }[e.key];
    // 焦點在按鈕或連結上時，Enter 是按那顆按鈕
    if (!act || (e.key === 'Enter' && e.target.closest?.('button,a[href],[role="button"]'))) return;
    if (act() !== false) e.preventDefault();
  }

  /** 左右翻頁區是蓋在書上面的透明層，視窗窄時會蓋到字。滑鼠移到字上就讓開，移到空白再放回來：點字查字、點空白翻頁。 */
  function onHover(e) {
    if (e.pointerType !== 'mouse' || by !== 'mouse' || e.buttons) return; // iOS 點一下之後會補一個假的滑鼠移動
    const zones = [...document.querySelectorAll('.cwfm-tap-zone')], book = flow.cmp.on ? flow.cmp.doc : view.renderer.getContents()[0]?.doc, f = book?.defaultView?.frameElement?.getBoundingClientRect();
    if (!f) return;
    const inBook = e.target.ownerDocument === book, x = inBook ? e.clientX : e.clientX - f.left, y = inBook ? e.clientY : e.clientY - f.top;
    const over = inBook || e.target.closest?.('.cwfm-tap-zone')
      ? zones.find((z) => { const r = z.getBoundingClientRect(); return x + f.left >= r.left && x + f.left < r.right && y + f.top >= r.top && y + f.top < r.bottom; }) : null;
    const word = over && (wordAt({ target: book.body, clientX: x, clientY: y }) || (flow.cmp.on && flow.cmp.onChinese(x, y)));
    for (const z of zones) z.style.pointerEvents = z === over && word ? 'none' : '';
  }

  /** 滑鼠移到的那一句標起來。外層的文件＝移到工具列、卡片上了，不標。 */
  const hover = new Hover(flow);
  function onOver(e) {
    if (e.pointerType !== 'mouse' || by !== 'mouse' || e.buttons || bar.open || e.target.ownerDocument === document || document.querySelector(BUSY)) { hover.off(); return; }
    hover.move(e);
  }
  view.addEventListener('relocate', () => hover.off());

  const attach = (doc) => {
    doc.addEventListener('pointermove', onOver, { passive: true });
    doc.documentElement.addEventListener('pointerleave', () => hover.off(), { passive: true });
    doc.addEventListener('pointerdown', (e) => { by = e.pointerType; }, { capture: true, passive: true });
    doc.addEventListener('pointermove', onHover, { passive: true });
    doc.addEventListener('click', onClick);
    if (doc !== flow.cmp.doc) doc.addEventListener('keydown', onKey); // 對照的框會把按鍵轉給外層
    if (doc === document) return;
    doc.addEventListener('pointerdown', (e) => { down = { x: e.clientX, y: e.clientY }; });
    doc.addEventListener('pointerup', onUp);
    doc.addEventListener('wheel', () => bar.closePops(), { passive: true });
  };
  attach(document);
  attach(flow.cmp.doc);
  view.addEventListener('load', ({ detail: { doc } }) => attach(doc));
  for (const { doc } of view.renderer.getContents()) attach(doc);
}
