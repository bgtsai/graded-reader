// 閱讀頁自己的介面：工具列中間那一組、狀態面板、光圈、提示。只負責畫，事情交給 Flow。
import { btn, el, icon, pill, ring, seg, setOff, stepper, toggle, tool } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { rememberScheme } from '../theme.js';
import { aim, choices, kinOf, mixed, nameOf, startOf, stepsOf, translated, twoPick } from '../two.js';
import { api } from './store.js';
import { counter } from './counter.js';
import { MIX } from './mix.js';

const SHELF = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
  + '<path d="M4 4v16"/><path d="M9 4v16"/><path d="m14 4.5 5.5 15"/><path d="M3 20h18"/></svg>';
const WORDS = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
  + '<path d="M4 19.5V5a2 2 0 0 1 2-2h14v18H6a2 2 0 0 1-2-1.5A2 2 0 0 1 6 17h14"/><path d="m9 13 3-7 3 7"/><path d="M10 11h4"/></svg>';
const FLIP = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4"/></svg>';
/** 工具列上寫的：改寫的級數就在旁邊，不用再寫一次；放了兩份改寫才寫是哪一級。 */
const short = (s, code) => (code === 'original' ? tr`原文` : mixed(code) ? tr`練單字` : translated(code) ? nameOf(s.pack, code) : code === s.level ? tr`改寫` : nameOf(s.pack, code));
const NOTICE_MS = 6000;
const NEAR_PX = 8; // 自己的幾組之間至少隔這麼遠
const GAP_PX = 16; // 跟左右圖示至少隔這麼遠
const TOO_NARROW = tr`視窗太窄，放不下左右兩邊`;

/** 書頁底色是深是淺：透明就往外找，都沒有就是白色。 */
function paperIsDark(doc) {
  for (const e of [doc.body, doc.documentElement].filter(Boolean)) {
    const [r, g, b, a = 1] = doc.defaultView.getComputedStyle(e).backgroundColor.match(/[\d.]+/g)?.map(Number) ?? [0, 0, 0, 0];
    if (a > 0.5) return 0.2126 * r + 0.7152 * g + 0.0722 * b < 128;
  }
  return false;
}

export class Bar {
  constructor() {
    this.ring = ring();
    this.paper = document.documentElement;
    this.paper.classList.add('gr-paper');
    const go = (d) => () => this.flow?.step(d);
    this.easier = icon('minus', tr`更簡單`, go(-1));
    this.harder = icon('plus', tr`更難`, go(1));
    this.pill = pill(() => this.togglePanel());
    this.pill.node.setAttribute('aria-expanded', 'false');
    this.pill.set('idle', 'B1');
    const modes = () => seg([['single', tr`單頁`], ['compare', tr`對照`]], 'single', (m) => { this.flow?.setMode(m === 'single' ? this.flow.other : m); });
    this.seg = modes();
    this.seg.node.classList.add('gr-seg-s', 'gr-slim');
    this.segInPanel = modes();
    this.center = el('div', 'gr read-center');
    this.buildPages();
    this.level = el('div', 'read-level');
    this.level.append(this.easier, this.pill.node, this.harder);
    this.center.append(this.seg.node, this.pages, this.level);
    this.notice = el('div', 'gr read-notice');
    this.notice.setAttribute('role', 'status');
    this.notice.dataset.off = '';
    this.buildPanel();
    this.gap = el('div', 'gr gr-panel read-pop');
    this.gap.hidden = true;
    const acts = el('div', 'gr-acts');
    acts.append(btn(tr`重試`, () => { this.closePops(); this.flow.redo({ [this.gapKind]: [this.gapKey] }, 'retry'); }));
    this.gapText = el('div');
    this.gap.append(this.gapText, acts);
    // 用滑鼠按過之後不要留著焦點，不然接著按 Enter 會變成再按一次那顆按鈕
    for (const n of [this.center, this.panel, this.gap, this.menu]) n.addEventListener('click', (e) => { if (e.detail) document.activeElement?.blur(); });
    document.body.append(this.ring.node, this.notice, this.panel, this.gap, this.menu);
    this.watchTheme();
    addEventListener('resize', () => this.closePops());
    document.addEventListener('pointerdown', (e) => { this.wasOpen = this.open; if (!e.target.closest?.('.read-pop') && !this.pill.node.contains(e.target) && !this.pages.contains(e.target)) this.closePops(); }, true);
  }

  /** 正中央：現在看的是什麼。單頁一顆；對照時左邊那顆是左頁、右邊那顆是右頁，中間對調。 */
  buildPages() {
    this.pages = el('div', 'read-pages');
    this.menu = el('div', 'gr gr-panel read-pop read-menu');
    this.menu.setAttribute('role', 'menu');
    this.menu.hidden = true;
    const one = (which, name) => {
      const b = btn('', () => this.toggleMenu(which));
      b.append(el('span'), el('span', 'read-down'));
      b.setAttribute('aria-haspopup', 'menu');
      b.setAttribute('aria-expanded', 'false');
      b.dataset.side = which;
      b.classList.add('gr-btn-fit');
      return { node: b, name };
    };
    this.page = { one: one('one', ''), left: one('left', tr`左邊`), right: one('right', tr`右邊`) };
    const flip = this.flipper = el('button', 'gr-icon gr-raised');
    flip.type = 'button';
    flip.innerHTML = FLIP;
    flip.title = tr`左右對調`;
    flip.setAttribute('aria-label', tr`左右對調`);
    flip.addEventListener('click', () => { this.closePops(); this.flow.flip(); });
    this.pages.append(this.page.one.node, this.page.left.node, flip, this.page.right.node);
    this.menu.addEventListener('keydown', (e) => {
      const all = [...this.menu.querySelectorAll('.gr-menu-item')], at = all.indexOf(document.activeElement), d = { ArrowDown: 1, ArrowUp: -1 }[e.key];
      if (d) all[(at + d + all.length) % all.length].focus();
      else if (e.key === 'Escape') { const b = this.page[this.menuFor].node; this.closePops(); b.focus(); } else return;
      e.preventDefault();
      e.stopPropagation(); // 上下鍵不要翻頁
    });
  }
  toggleMenu(which) {
    const same = !this.menu.hidden && this.menuFor === which;
    this.closePops();
    if (same) return;
    this.menuFor = which;
    const { node, name } = this.page[which], { last, flow } = this, single = which === 'one', i = which === 'right' ? 1 : 0, now = last.codes[i], other = single ? '' : last.codes[1 - i], title = single ? tr`看哪一種` : tr`${name}放什麼`;
    this.menu.setAttribute('aria-label', title);
    const pick = (code) => { this.closePops(); if (code === now) return; if (single) flow.setAlone(code); else flow.setPage(i, code); };
    const kin = (a, b) => !!b && kinOf(a) === kinOf(b), { grade } = flow; // 原文跟改寫是同一種語言，同一列
    /** 一種語言一列：按名稱＝換成那種語言，按級數＝連難度一起選。 */
    const top = el('div', 'gr-sm gr-pad read-title', title);
    if (grade) top.append(el('span', 'gr-seg-key', tr`原文難度`));
    this.menu.replaceChildren(top, ...choices(last.pack).map(([tag, text, levels]) => {
      const code = last.two.find((x) => x && kin(x, levels.at(-1)[0])) ?? (tag ? startOf(last.pack, tag, last.level) : last.level), on = kin(now, code);
      const line = el('div', 'read-line'), b = el('button', 'gr-menu-item gr-w2');
      b.type = 'button';
      b.setAttribute('role', 'menuitemradio');
      b.setAttribute('aria-checked', String(on));
      b.append(el('span', '', text), el('span', 'gr-sm', !on && code === other ? tr`兩邊對調` : ''));
      b.addEventListener('click', () => (on ? this.closePops() : pick(code)));
      line.append(b);
      if (levels.length > 1) {
        const all = seg(levels, on ? now : '', pick);
        all.node.classList.add('gr-seg-s', 'gr-slim');
        all.node.setAttribute('aria-label', tr`${text}的難度`);
        if (!single && levels.some(([v]) => v === other)) all.button(other).title = tr`兩邊對調`;
        if (!tag && grade && last.pack.levels.includes(grade.level)) { // 原文大概落在哪一級：跟書架的刻度一樣用三角形
          const cell = all.button(grade.level);
          cell.classList.add('gr-seg-at');
          cell.style.setProperty('--gr-at', `${Math.round((grade.at - last.pack.levels.indexOf(grade.level)) * 100)}%`);
          cell.title = tr`原文大約是這一級`;
        }
        line.append(all.node);
      }
      return line;
    }));
    this.menu.hidden = false;
    node.setAttribute('aria-expanded', 'true');
    const r = node.getBoundingClientRect();
    this.place(this.menu, r.left + r.width / 2, r.bottom + GAP_PX);
    this.menu.querySelector('.gr-menu-item[aria-checked="true"]').focus({ preventScroll: true });
  }

  /** 練單字：換多少、要不要底線。跟閱讀設定裡的是同一個，改了馬上看得到。 */
  mixBox() {
    const box = this.mix = el('div', 'gr-sec'), ratio = el('div', 'gr-row gr-slide'), bar = el('input', 'gr-range'), line = el('div', 'gr-row');
    const keep = (k, v) => { this.flow.tune({ [k]: v }); api('PUT', '/api/settings', { [k]: v }).catch((e) => console.error('[gr] 沒有存到', e)); };
    Object.assign(bar, { type: 'range', min: MIX.min, max: MIX.max, step: 1 });
    bar.setAttribute('aria-label', MIX.name);
    const count = stepper({ ...MIX, step: 1 }, MIX.min, (v) => keep('mix_ratio', v), MIX.name), under = toggle(true, (v) => keep('mix_line', v), MIX.line);
    bar.addEventListener('input', () => keep('mix_ratio', Number(bar.value)));
    ratio.append(el('span', '', MIX.name), bar, count.node);
    line.append(el('span', '', MIX.line), under.node);
    box.append(ratio, line, el('div', 'gr-sm', MIX.note));
    this.setMix = () => { const { flow } = this, s = flow.settings; bar.value = s.mix_ratio; count.set(s.mix_ratio); under.set(s.mix_line); box.hidden = !flow.kinds.some((k) => mixed(flow.levelOf(k))); };
    return box;
  }

  buildPanel() {
    this.panel = el('div', 'gr gr-panel read-pop');
    this.panel.setAttribute('role', 'dialog');
    this.panel.setAttribute('aria-label', tr`改寫狀態`);
    this.panel.hidden = true;
    const line = () => el('div', 'gr-sm');
    this.title = el('div', 'gr-t-sec');
    this.now = el('div');
    this.engineLine = line();
    this.aheadLine = line();
    this.gapLine = line();
    this.gapLine.classList.add('gr-is-warn');
    this.timeLine = line();
    this.modeRow = el('div', 'gr-acts');
    this.modeRow.append(this.segInPanel.node);
    this.easier2 = btn(tr`更簡單`, () => this.flow.step(-1));
    this.harder2 = btn(tr`更難`, () => this.flow.step(1));
    this.again = btn(tr`重新改寫`, () => this.flow.redo());
    this.retry = btn(tr`重試`, () => this.doRetry());
    this.sides = el('div', 'gr-sec');
    this.oneRow = el('div', 'gr-sec');
    const flip = el('div', 'gr-acts');
    flip.append(btn(tr`左右對調`, () => this.flow.flip()));
    this.sides.append(flip);
    const acts = el('div', 'gr-acts');
    acts.append(this.easier2, this.harder2, this.again, this.retry);
    this.panel.append(this.title, this.now, this.engineLine, this.aheadLine, this.gapLine, this.timeLine, this.mixBox(), this.modeRow, this.oneRow, this.sides, acts);
  }

  /** 閱讀器做好工具列時呼叫。 */
  toolbar(bar, spacer) {
    this.bar = bar;
    bar.classList.add('gr');
    bar.prepend(tool(SHELF, tr`書架`, () => { location.href = '/'; }));
    // 右邊的順序：返回前進、書籤、單詞本、設定、全螢幕
    this.words = tool(WORDS, tr`單詞本`, () => { location.href = `/words?book=${this.flow?.bookId ?? ''}`; });
    bar.children[bar.children.length - 2].before(this.words);
    for (const b of bar.querySelectorAll('.gr-tool')) b.title ||= b.getAttribute('aria-label'); // 閱讀器自己的那幾顆只寫了給讀螢幕軟體的名稱
    spacer.after(this.center);
    this.spacer = spacer;
    const sized = new ResizeObserver(() => this.fit());   // 名稱換了、字型晚到，寬度會變：不重排，法文的〔Réécriture〕就壓在〔−〕上
    for (const n of [spacer, this.pages, this.level, this.seg.node]) sized.observe(n);
    addEventListener('resize', () => this.fit());
    this.fit();
  }

  /** 模式在最左邊、不會動；正中央是現在看的是什麼；難度在放改寫的那一頁上方（單頁時緊跟在旁邊）。
      放不下時依序：藏〔−〕〔＋〕、模式搬進面板、正中央那組搬進面板、藏單詞本（書架裡也有）。 */
  fit() {
    if (!this.spacer) return;
    this.words.hidden = false;
    for (const s of [[0, 0, 0], [1, 0, 0], [1, 1, 0], [1, 1, 1], null]) {
      if (s) this.hide(...s); else this.words.hidden = true;
      if (this.layOut()) break;
    }
  }
  /** 照現在有顯示的排一次。回傳放不放得下。 */
  layOut() {
    const { spacer, pages, level, seg: { node }, last } = this, r = spacer.getBoundingClientRect(), G = GAP_PX, vw = document.documentElement.clientWidth;
    const from = r.left + G, to = r.right - G, put = (n, x) => { n.style.left = `${Math.round(x)}px`; };
    let left = from, right = to;
    put(node, left);
    if (node.offsetWidth) left += node.offsetWidth + NEAR_PX;
    const w = pages.offsetWidth, lw = level.offsetWidth;
    if (!w) { put(level, Math.max(left, Math.min(vw / 2 - lw / 2, to - lw))); return left + lw <= to; }
    const at = Math.max(left, Math.min(vw / 2 - w / 2, to - w));
    put(pages, at);
    if (at + w > to) return false;
    if (!lw) return true;
    // 難度：對照時對準那一頁的中間，碰到旁邊的就讓開
    const onLeft = last?.mode === 'compare' && last.left === (last.main ?? (last.left === 'original' ? last.right : last.left));
    [left, right] = onLeft ? [left, at - NEAR_PX] : [at + w + NEAR_PX, to];
    if (left + lw > right) return false;
    put(level, last?.mode !== 'compare' ? Math.min(left + NEAR_PX, right - lw) : Math.max(left, Math.min(vw * (onLeft ? 0.25 : 0.75) - lw / 2, right - lw)));
    return true;
  }
  hide(steps, modes, what) {
    const compare = this.last?.mode === 'compare', simple = !this.last || !!this.last.main;
    this.easier.hidden = this.harder.hidden = !!steps || !simple;
    this.level.hidden = !what && !!this.last && !this.last.kinds.length && !this.last.blocked; // 只看原文時沒有東西要顯示；都搬進面板時要留著，不然面板打不開
    this.seg.node.hidden = !!modes;
    this.modeRow.hidden = !modes;
    this.pages.hidden = !!what;
    this.page.one.node.hidden = compare;
    for (const n of [this.page.left.node, this.flipper, this.page.right.node]) n.hidden = !compare;
    this.sides.hidden = !what || !compare; // 工具列放得下就不用在面板再放一次
    this.oneRow.hidden = !what || compare;
  }

  setCard(card) {
    this.card = card;
    this.applyTheme();
  }

  setGroup(group) {
    this.group = group;
    this.applyTheme();
  }

  watchTheme() {
    const html = document.documentElement;
    const set = this.applyTheme = () => {
      const dark = html.dataset.cwfmScheme === 'dark';
      for (const n of [this.bar, this.center, this.panel, this.gap, this.menu, this.notice, this.card?.node, this.card?.peek, ...counter.nodes, ...(this.group?.nodes ?? [])]) n?.classList.toggle('gr-dark', dark);
      if (html.dataset.cwfmScheme) rememberScheme(dark);
      if (this.doc) this.paint(this.doc);
    };
    new MutationObserver(set).observe(html, { attributes: true, attributeFilter: ['data-cwfm-scheme'] });
    set();
  }

  /** 光圈與句子標記的顏色看書頁底色。書的文件讀不到這裡的樣式，把算好的值交過去。 */
  paint(doc) {
    this.doc = doc;
    if (!doc.defaultView || !doc.documentElement) return; // 書正在換章節，換好會再叫一次
    const docs = [doc, this.flow?.cmp.doc].filter(Boolean);
    this.paper.classList.toggle('gr-paper-dark', paperIsDark(doc));
    const from = getComputedStyle(this.paper);
    for (const name of ['--gr-mix', '--gr-over', '--gr-mark', '--gr-gap', '--gr-word', '--gr-blend']) for (const d of docs) d.documentElement.style.setProperty(name, from.getPropertyValue(name));
  }

  show(s) {
    const was = this.last, moved = was?.mode !== s.mode || was.left !== s.left || was.right !== s.right || was.blocked !== s.blocked || was.codes.join() !== s.codes.join();
    this.last = s;
    this.setMix();
    this.buildPicks(s.pack);
    const { notes } = s.pack, code = s.main ? s.two[s.main === 'zh' ? 1 : 0] : s.level, levels = stepsOf(s.pack, code), i = levels.indexOf(code), level = mixed(code)?.level || aim(code)[1] || code;
    const simple = !!s.main || !s.kinds.length;
    this.pill.set(s.kind, simple ? level : tr`翻譯`);
    this.pill.node.classList.toggle('read-wide', !simple);
    this.pill.node.title = s.text;
    this.pill.node.setAttribute('aria-label', tr`${simple ? level : tr`翻譯`}，${s.text}`);
    for (const b of [this.easier, this.easier2]) setOff(b, s.blocked || i === 0, s.blocked || tr`已經是最簡單的一級`);
    for (const b of [this.harder, this.harder2]) setOff(b, s.blocked || i === levels.length - 1, s.blocked || tr`已經是最難的一級`);
    for (const g of [this.seg, this.segInPanel]) {
      g.set(s.mode === 'compare' ? 'compare' : 'single');
      setOff(g.button('compare'), s.blocked || s.narrow, s.blocked || TOO_NARROW);
      setOff(g.button('single'), s.blocked, s.blocked);
    }
    this.ring.set(s.ring === null ? 'off' : s.green ? 'ok' : 'busy', s.ring ?? 0);

    const line = (n, text) => { n.textContent = text ?? ''; n.hidden = !text; };
    line(this.title, mixed(code) && simple ? nameOf(s.pack, code) : simple && !translated(code) ? code + (notes[code] ? tr`（${notes[code]}）` : '') : tr`${nameOf(s.pack, simple ? code : s.two[s.kinds[0] === 'zh' ? 1 : 0])}翻譯`);
    this.easier2.hidden = this.harder2.hidden = !s.main;
    line(this.now, s.text);
    this.now.classList.toggle('gr-is-bad', s.kind === 'bad');
    const e = s.engineState;
    line(this.engineLine, !s.engine && !s.blocked && s.mode !== 'original' && e.state !== 'ready' ? e.message : '');
    line(this.aheadLine, s.ahead === null ? '' : tr`往後備好 ${s.ahead} 頁`);
    line(this.gapLine, s.gaps ? tr`這一頁有 ${s.gaps} 句沒成功，顯示原文` : '');
    if (moved) this.fit();
    if (s.mode === 'compare') for (const [n, which] of ['left', 'right'].entries()) {
      const { node, name } = this.page[which], text = short(s, s.codes[n]);
      node.firstElementChild.textContent = text;
      node.title = tr`${name}放什麼`;
      node.setAttribute('aria-label', tr`${name}：${text}`);
      this.picks[n].set(s.codes[n], s.level);
    }
    if (s.mode !== 'compare') {
      const { node } = this.page.one, text = short(s, s.codes[0]);
      node.firstElementChild.textContent = text;
      node.title = tr`看哪一種`;
      node.setAttribute('aria-label', tr`看哪一種：${text}`);
      setOff(node, s.blocked, s.blocked);
      this.picks[2].set(s.codes[0], s.level);
    }
    this.again.textContent = s.kinds.length && s.kinds.every((k) => mixed(s.two[k === 'zh' ? 1 : 0])) ? tr`重新挑字` : !s.kinds.length || s.kinds.some((k) => !translated(s.two[k === 'zh' ? 1 : 0])) ? tr`重新改寫` : tr`重新翻譯`;
    setOff(this.again, s.blocked || !s.kinds.length, s.blocked || tr`現在看的是原文`);
    const mine = e.run !== false; // 不是主人不能啟動模型，按了也沒用
    this.retry.hidden = !(s.failed || s.gaps || mine && ['error', 'stopped', 'paused'].includes(e.state)) || !!s.blocked;

    // 模型沒好、眼前又是原文時講一聲；同一件事只講一次
    const why = s.original && s.engine ? s.text.replace(/，約.*$/, '') : '';
    if (why !== this.told) {
      this.told = why;
      clearTimeout(this.noticeTimer);
      if (why) {
        this.say(tr`目前顯示原文：${why}`);
      } else this.notice.dataset.off = '';
    }
  }

  /** 書頁上方的短訊息，幾秒後自己消失。 */
  say(text) {
    clearTimeout(this.noticeTimer);
    this.notice.textContent = text;
    delete this.notice.dataset.off;
    this.noticeTimer = setTimeout(() => { this.notice.dataset.off = ''; }, NOTICE_MS);
  }

  /** 面板裡的選單：工具列放不下時用。要等知道是哪種語言的書才做得出來。 */
  buildPicks(pack) {
    if (this.picks) return;
    this.picks = [tr`左邊`, tr`右邊`, tr`看哪一種`].map((name, i) => twoPick(pack, name, `read-pick-${i}`, (code) => (i < 2 ? this.flow.setPage(i, code) : this.flow.setAlone(code))));
    this.sides.prepend(this.picks[0].node, this.picks[1].node);
    this.oneRow.append(this.picks[2].node);
  }

  doRetry() {
    const s = this.last;
    if (s.engineState.state !== 'ready' && s.engineState.run !== false) this.flow.restartEngine();
    else this.flow.redo(s.failed ?? this.flow.gapKeys(), 'retry');
  }

  togglePanel() {
    if (!this.panel.hidden) return this.closePops();
    this.closePops();
    this.panel.hidden = false;
    this.pill.node.setAttribute('aria-expanded', 'true');
    const p = this.pill.node.getBoundingClientRect();
    this.place(this.panel, p.left + p.width / 2, p.bottom + GAP_PX);
    this.timeLine.hidden = true;
    api('GET', '/api/rewrite/stats').then(({ batch_s: s }) => {
      if (s) { this.timeLine.textContent = tr`最近每批約 ${Math.round(s)} 秒`; this.timeLine.hidden = false; }
    }).catch((e) => console.error('[gr]', e));
  }

  /** 點了漏句：說明＋重試，放在那一句下面。 */
  openGap(key, kind, rect) {
    this.closePops();
    this.gapKind = kind;
    this.gapText.textContent = tr`這一句沒有${this.flow.foreign(kind) ? tr`翻譯` : tr`改寫`}成功，先顯示原文。`;
    this.gapKey = key;
    this.gap.hidden = false;
    this.place(this.gap, rect.left + rect.width / 2, rect.bottom + 8, rect.top - 8);
  }

  place(pop, x, below, above) {
    const w = pop.offsetWidth, h = pop.offsetHeight, vw = document.documentElement.clientWidth;
    pop.style.left = `${Math.round(Math.max(8, Math.min(x - w / 2, vw - w - 8)))}px`;
    pop.style.top = `${Math.round(above !== undefined && below + h > innerHeight - 8 ? Math.max(8, above - h) : below)}px`;
  }

  get open() { return !this.panel.hidden || !this.gap.hidden || !this.menu.hidden || !!this.card?.open; }
  closePops() {
    this.card?.close();
    this.panel.hidden = this.gap.hidden = this.menu.hidden = true;
    for (const { node } of Object.values(this.page)) node.setAttribute('aria-expanded', 'false');
    this.pill.node.setAttribute('aria-expanded', 'false');
  }
}
