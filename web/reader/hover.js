// 滑鼠移到哪一句就標起來，離開就取消（設定 hover_sentence）。只看是不是滑鼠，不看是什麼裝置：平板接滑鼠也有。
// 只標底色，不是真的選取：真的選取會讓下一次點擊變成「取消選取」，不能查字。
const SIDE_PX = 4, LINE = 0.5; // 行跟行中間的空白也算在這一句裡，移過去才不會閃

export class Hover {
  #key = '';
  #clear = null;
  #rects = () => [];
  #frame = 0;
  constructor(flow) { this.flow = flow; }

  off() {
    cancelAnimationFrame(this.#frame);
    this.#frame = 0;
    this.#clear?.();
    this.#clear = null;
    this.#key = '';
  }
  move({ target, clientX, clientY }) {
    cancelAnimationFrame(this.#frame);
    this.#frame = requestAnimationFrame(() => { this.#frame = 0; this.#over({ target, clientX, clientY }); });
  }
  #near(x, y) { return this.#rects().some((r) => r.width && x >= r.left - SIDE_PX && x <= r.right + SIDE_PX && y >= r.top - r.height * LINE && y <= r.bottom + r.height * LINE); }

  #over(e) {
    const { flow } = this;
    if (!flow.settings.hover_sentence || !flow.ch?.paras || !e.target.isConnected) { this.off(); return; }
    const hit = flow.sentenceUnder(e), all = hit && flow.cmp.on ? flow.cmp.find2(hit) : [], one = all.find((s) => s.side === hit.side);
    const key = hit && (!flow.cmp.on || one) ? `${flow.cmp.on ? one.side : flow.shown.get(flow.ch.els[hit.i]) ?? ''} ${flow.ch.index} ${hit.i} ${hit.n}` : '';
    if (this.#key && (!key || (key === this.#key && !this.#stale)) && this.#near(e.clientX, e.clientY)) return;
    this.off();
    if (!key) return;
    if (one) {
      const els = all.map((s) => s.el);
      this.#rects = () => [one.el, ...one.el.querySelectorAll('gr-big')].flatMap((x) => [...x.getClientRects()]); // 放大的首字是浮動的，不算在句子的範圍裡
      if (!this.#near(e.clientX, e.clientY)) return;
      for (const s of els) s.classList.add('gr-over');
      this.#clear = () => { for (const s of els) s.classList.remove('gr-over'); };
      this.#gone = () => !one.el.isConnected;
    } else {
      const range = flow.rangeOf(hit), win = range.startContainer.ownerDocument.defaultView, names = win.CSS.highlights;
      this.#rects = () => [...range.getClientRects()];
      if (!names || !this.#near(e.clientX, e.clientY)) return;
      const light = new win.Highlight(range);
      light.priority = -1; // 查的字、剛讀到的句子蓋在上面
      names.set('gr-over', light);
      this.#clear = () => names.delete('gr-over');
      this.#gone = () => false;
    }
    this.#key = key;
  }
  #gone = () => false;
  get #stale() { return this.#gone(); } // 對照重新排過，原本那幾句已經不在畫面上
}
