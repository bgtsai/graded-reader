// 同一本書在別的地方（別台裝置、別的分頁）也讀過：問要不要跳過去。
// 沒回答之前，這一頁不存自己的舊位置，不然一回來就把另一邊讀到的地方蓋掉。
import { btn, toaster } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { api } from './store.js';

const same = (a, b) => (a?.cfi ?? null) === (b?.cfi ?? null) && (a?.by ?? null) === (b?.by ?? null);

export class Together {
  /** saved＝開書時的位置；save(位置)＝真的存 */
  constructor({ id, saved, save, stage }) {
    Object.assign(this, { id, seen: saved, save, client: '', other: null, checking: false, held: null, view: null });
    this.toast = toaster();
    this.toast.node.classList.add('gr', 'read-other');
    stage(this.toast.node);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) this.check(); });
    addEventListener('pageshow', (e) => { if (e.persisted) this.check(); });
  }

  /** 閱讀器要存位置。 */
  keep(position) {
    if (this.checking || this.other) { this.held = position; return; }
    this.seen = { ...position, by: this.client };
    this.save(this.seen);
  }
  /** 使用者自己翻頁了＝要留在這裡。 */
  moved() {
    if (!this.other) return;
    this.other = null;
    this.toast.hide();
    this.flush(); // 翻頁時，閱讀器先來存位置，才輪到這裡
  }
  flush() {
    const { held } = this;
    this.held = null;
    if (held) this.keep(held);
  }
  event(e) {
    if (e.type === 'hello') { if (this.met) this.check(); this.met = true; } // 斷線重連：中間可能漏掉了
    if (e.type === 'place' && e.book_id === this.id) this.look(e.position);
  }
  /** 睡醒、切回這一頁：先問清楚，問到之前不存。 */
  async check() {
    if (this.checking) return;
    this.checking = true;
    let state = null;
    try { ({ state } = await api('GET', `/api/books/${this.id}`)); } catch (e) { console.error('[gr] 問不到最新的位置', e); }
    this.checking = false;
    if (state) this.look(state.position);
    this.flush();
  }
  look(position) {
    if (!position?.cfi || position.by === this.client || same(position, this.seen)) return;
    this.seen = position;
    if (position.cfi === this.view?.lastLocation?.cfi) { this.moved(); return; }
    this.other = position;
    const at = position.fraction >= 0 ? tr`，讀到 ${Math.floor(position.fraction * 100)}%` : '';
    this.toast.say(tr`這本書在別的地方也讀過${at}`, { ms: 0, button: btn(tr`跳過去`, async () => {
      const to = this.other;
      this.toast.hide();
      if (!to) return;
      this.held = null;
      try { await this.view.goTo(to.cfi); } catch (e) { console.error('[gr]', e); }
      this.other = this.held = null; // 現在就在那裡，不用再存一次
    }) });
  }
}
