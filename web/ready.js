// 每本書準備了什麼：書架上封面下面那一塊，以及按下去之後決定要準備哪幾種的對話框。
import { btn, dialog, el, icon, lineup, reicon, reword, rungs, setOff, toggle, trio } from '/ui/gr-ui.js';
import { native, tr } from '/ui/text.js';
import { cost, money, tokens } from './cost.js';
import { namesRow } from './names.js';
import { span } from './prep.js';
import { api } from './reader/store.js';
import { aim, alike, codesOf, kinOf, langName, mixed, nameOf, rewritten, threePick, tongueOf, translated, twoPick } from './two.js';

/** 這本書可以準備哪幾種：各級改寫＋翻譯。pack＝這本書的語言（packs.py 的 public）。 */
/** d＝小程式回報的這一本：多了別種語言、指定難度的翻譯。 */
export const kindsOf = (pack, d) => (d ? Object.keys(d.share) : [...pack.levels, ...(pack.same ? [] : [pack.tag])]);
export { langName };
const long = (k, pack) => (mixed(k) ? `${tr`${langName(mixed(k).lang)} 單字練習`} ${mixed(k).level}` : translated(k) ? tr`${nameOf(pack, k).replace(/[A-Za-zÀ-ÿ0-9]$/, '$& ')}翻譯`.replace(/ {2,}/, ' ') : tr`改寫 ${k}`); // 前面是西文才空一格：「English B1 翻譯」「中文翻譯」
/** 做了百分之幾；沒有全部做完就不寫 100。 */
const percent = ([have, all]) => (have >= all ? 100 : have ? Math.max(1, Math.min(99, Math.floor((100 * have) / all))) : 0);

/** prep＝小程式回報的狀態（prep.py 的 status）。回傳書架上那一塊的內容：{ text 一句話（四個字以內，旁邊有按鈕）, rows: [{ kind, percent, want }], act 按鈕要做的事（run／stop），空的＝不能按, at 排第幾（0＝正在做，沒有＝不在排隊）, last 最後一本是第幾, busy 模型正在做這本, waits 還有要做的 }。 */
export function readyOf(prep, id, pack) {
  const d = prep.detail?.[id], KINDS = kindsOf(pack, d);
  if (!d) return { text: tr`還沒看過`, rows: KINDS.map((kind) => ({ kind, percent: 0, want: false, own: false })), act: '', why: tr`還在看這本書有哪些段落` };
  const rows = KINDS.map((kind) => ({ kind, percent: percent(d.share[kind] ?? [0, 1]), want: d.kinds.includes(kind), own: d.grade === kind })); // 每一種固定都列，同一種語言的書才對得齊
  const left = rows.filter((r) => r.want && r.percent < 100);
  if (d.kinds.length && !left.length) return { text: tr`已完成`, rows, act: '', why: tr`選的都已完成` };
  if (!d.kinds.length && d.plain && d.mode === 'auto') return { text: tr`不用改寫`, rows, act: '', why: tr`原文大約是 ${d.grade}，不用改寫。要改寫就按左邊的設定，把那一級打開。` };
  if (!d.kinds.length || d.finished) return { text: d.kinds.length ? tr`已讀完` : tr`不處理`, rows, act: 'run' };
  if (prep.state === 'off' || d.hold) return { text: tr`暫停中`, rows, act: 'run', waits: true };
  if (prep.book_id === Number(id)) return { text: prep.state === 'work' ? tr`處理中` : tr`等模型`, rows, act: 'stop', at: 0, last: prep.more, busy: prep.state === 'work', waits: true };
  return { text: prep.queue?.[id] ? tr`排第 ${prep.queue[id]}` : tr`排隊中`, rows, act: 'stop', at: prep.queue?.[id], last: prep.more, waits: true };
}

/** 書架上那一塊：三格一條（設定＝決定要處理什麼、現在怎樣、▶ ⏸），接著一種語言一條。在排隊的按中間那一格，打開刻度尺決定排第幾。
    書的語言那一條可以選打開時看哪一級；原文本來就是那一級的，選它＝看原文。這本看哪幾種翻譯就再各一條（two.js），用那種語言自己的級數，按一級＝翻成那一級，右邊的〔自動〕＝不指定。
    on：open 決定要處理什麼、run(要開始嗎)、order 調整排第幾、level(哪一份的代碼，'original'＝原文)。
    away：收起來的那幾樣（shelf.js 的 SHOWS），放進 more 而不是 node；兩邊是同一批元素，只是放的地方不同。show(readyOf 的結果, 打開時看哪一級, 原文的分級, 這本看哪兩份)，回傳封面的燈：busy 正在處理這本／wait 還有要做的、現在沒在做／空的＝不用燈。 */
export function readyBox(title, pack, on, away = new Set()) {
  const node = el('div', 'gr-ready gr-tile'), more = el('div', 'gr-ready gr-tile'), into = (what) => (away.has(what) ? more : node), head = el('div', 'gr-row');
  let act = '', own = -1;
  const go = icon('play', tr`開始處理 ${title}`, () => on.run(act === 'run')), { levels } = pack;
  const said = icon('tune', tr`${title}：決定要處理什麼`, on.open), state = trio(said, go, on.order);
  said.title = tr`決定要處理什麼`;
  head.append(state.node);
  into('state').append(head);
  /** 一條：名稱、右邊的說明、每一級。 */
  const lane = (what, name, note, r) => {
    const line = el('div', 'gr-lang');
    line.append(el('span', 'gr-line1', name), ...note);
    into(what).append(line, r.node);
    return { ...r, line };
  };
  const original = tr`原文${''}`; // 格子很窄，跟別處的「原文」分開，別的語言可以寫短一點
  const mine = lane('own', langName(pack.code, pack.own), [], rungs([original, ...levels], tr`用哪個難度打開 ${title}`, (i) => on.level(!i || i - 1 === own ? 'original' : levels[i - 1])));
  const theirs = (pack.into ?? []).map((x) => {
    const auto = el('span', '', tr`自動`), back = el('button', 'gr-link', tr`自動`), name = tongueOf(pack, x.tag), steps = x.levels.length ? x.levels : levels;
    back.type = 'button';
    back.title = tr`${name}翻譯的難度改回自動`;
    back.setAttribute('aria-label', back.title);
    back.addEventListener('click', () => on.level(x.tag));
    return { x, auto, back, name, steps, ...lane('zh', name, [auto, back], rungs(steps, tr`${name}翻譯的難度`, x.levels.length ? (i) => on.level(`${x.tag}@${steps[i]}`) : null)) };
  });
  // 練單字也是一種一條，看的時候才有；換進去的是別種語言的字，級數照那種語言的
  const drills = (pack.mix ?? []).map((m) => {
    const kin = `${pack.same ? '' : pack.tag}~${m.code}`, name = tr`${langName(m.code, m.own)} 單字練習`;
    return { kin, name, steps: m.levels, ...lane('zh', name, [], rungs(m.levels, tr`${name}的難度`, (i) => on.level(`${kin}@${m.levels[i]}`))) };
  });
  return { node, more, show(r, entry, grade, two = []) {
    act = r.act;
    const tags = two.map((k) => aim(k)[0]).filter(Boolean), seen = tags.length || pack.same ? tags : [pack.tag]; // 母語寫的書沒有翻譯，選了才有
    for (const t of theirs) t.line.hidden = t.node.hidden = !seen.includes(t.x.tag);
    for (const d of drills) d.line.hidden = d.node.hidden = !two.some((k) => kinOf(k) === d.kin);
    for (const x of [node, more]) x.hidden = ![...x.children].some((e) => !e.hidden); // 一塊裡的東西都收起來了，不留空的框
    reword(state.text, r.text);
    const queued = r.at >= 0 && r.last > 0;
    setOff(state.now, !queued, r.at === 0 ? tr`現在只有這本在處理，不用排` : r.why ?? tr`沒有在排隊`);
    if (queued) state.now.title = tr`調整排第幾`;
    state.now.setAttribute('aria-label', queued ? tr`${title}：${r.text}。調整排第幾` : tr`${title}：${r.text}`);
    setOff(go, !act, r.why);
    if (act === 'stop') reicon(go, 'pause', tr`暫停處理 ${title}`); else reicon(go, 'play', tr`開始處理 ${title}`);
    const lamp = r.busy ? 'busy' : r.waits ? 'wait' : '';
    const colour = (x) => (x.percent === 100 ? 'ok' : x.want && act === 'stop' && !r.at ? 'busy' : x.want || x.percent ? 'wait' : 'none');
    const number = (x) => (x.percent === 100 ? '✓' : x.want || x.percent ? `${x.percent}%` : ''), at = grade ? Math.min(levels.length - 1, Math.floor(grade.at)) : -1;
    const rows = levels.map((kind) => r.rows.find((x) => x.kind === kind) ?? { kind, percent: 0, want: false }); // 剛換了語言，小程式回報的可能還是另一種語言的級數
    own = rows.findIndex((x, i) => i === at && !x.want && !x.percent); // 那一級做過改寫就照樣顯示改寫，原文另外一格
    mine.set([{ state: 'ok', n: '', say: tr`看原文`, hidden: own >= 0, on: entry === 'original' && own < 0 },
      ...rows.map((x, i) => (i === own ? { state: 'ok', n: original, say: tr`看原文，原文大約就是 ${x.kind}`, on: entry === 'original' || entry === x.kind }
        : { state: colour(x), n: number(x), say: tr`看 ${x.kind}：${x.percent ? tr`做好 ${x.percent}%` : tr`還沒做`}`, on: entry === x.kind }))]);
    for (const { x, auto, back, name, steps, node: bar, set } of theirs.filter((t) => !t.node.hidden)) {
      const now = two.find((k) => kinOf(k) === x.tag) ?? x.tag, free = now === x.tag, of = (kind) => r.rows.find((w) => w.kind === kind) ?? { kind, percent: 0, want: false };
      auto.hidden = !free;
      back.hidden = free;
      // 難度自動的：畫在估計的那一級。不知道原文多難、或那種語言分的級數不一樣多，就估不出落在哪一級：只留一格，不寫級數
      const zh = of(x.tag), spot = free && steps.length === levels.length ? at : -1, whole = free && spot < 0;
      const cell = { state: colour(zh), n: number(zh), on: spot >= 0, say: spot < 0 ? tr`${name}翻譯做好 ${zh.percent}%` : tr`${name}翻譯做好 ${zh.percent}%，難度大約 ${steps[spot]}（估計）` };
      bar.toggleAttribute('data-whole', whole);
      set(steps.map((l, i) => {
        if (whole) return i ? { state: 'none', n: '', hidden: true } : cell;
        if (i === spot) return cell;
        const one = of(`${x.tag}@${l}`);
        return { state: colour(one), n: number(one), on: now === one.kind, say: tr`看${name} ${l}：${one.percent ? tr`做好 ${one.percent}%` : tr`還沒做`}` };
      }), free && !whole && grade ? grade.at : null);
    }
    for (const d of drills.filter((x) => !x.node.hidden)) {
      d.set(d.steps.map((l) => {
        const kind = `${d.kin}@${l}`, one = r.rows.find((w) => w.kind === kind) ?? { kind, percent: 0, want: false };
        return { state: colour(one), n: number(one), on: two.includes(kind), say: tr`看${d.name} ${l}：${one.percent ? tr`做好 ${one.percent}%` : tr`還沒做`}` };
      }), null);
    }
    return lamp;
  } };
}

export function langSelect(langs, value) {
  const s = el('select', 'gr-input gr-w3');
  s.append(...langs.map((l) => new Option(l.name, l.code)));
  s.value = value;
  return s;
}

/** 排第幾：一把刻度尺，拖到第幾就排第幾。now()、onMove 看 gr-ui.js 的 lineup。 */
export const openLine = (title, { now, onMove, onClose }) => lineup(title, { zero: tr`現在`, slider: tr`${title} 排第幾`, prev: tr`往前一本`, next: tr`往後一本`, at: (n) => (n ? tr`這本排第 ${n}` : tr`這本現在做`), top: tr`現在就做這本`, end: tr`這是最後一本` }, now, onMove, onClose);

/** 決定這本書用什麼打開、要處理什麼。three()＝單頁、左頁、右頁現在各是哪一份，onThree(新的, 剛選了改寫嗎)＝存在這一本，usual()＝通用設定的。prep()、engine()＝現在的狀態；onPrep(狀態)＝改了之後小程式回的。回傳 { event } 讓外面在進度變了時叫它重畫。 */
export async function openReady(book, { prep, engine, here, onPrep, onClose, langs = [], onLang, three, onThree, usual }) {
  const outside = !!engine().source, source = outside && here ? (await api('GET', '/api/sources')).sources.find((s) => s.id === engine().source) : null;
  const { pack } = book, d = dialog(tr`要處理什麼`, onClose), node = d.node, now = () => prep().detail[book.id];
  /** 自己選的時候先打開哪一種：原文夠簡單的只要翻譯。 */
  const first = () => ((now().plain && now().two[1]) || now().two[0]);
  node.classList.add('s-set', 'r-set');
  const said = el('div', 'gr-sm gr-is-bad'), what = el('div', 'gr-sm gr-two'), total = el('div', 'r-total'), paused = el('div', 'gr-row');
  said.setAttribute('role', 'status');
  said.hidden = true;
  let mode = now().mode, picked = new Set(mode === 'pick' ? now().kinds : outside ? [first()] : now().kinds), draft = false;

  const send = async () => {
    try { onPrep(await api('PUT', `/api/books/${book.id}/prep`, { mode, kinds: mode === 'pick' ? [...picked] : [] })); draft = false; said.hidden = true; } catch (e) { said.textContent = e.message; said.hidden = false; }
    paint();
  };
  /** 刪掉這一種做好的（做到一半的也算）；放 30 天，可以復原。刪了就不再準備這一種，不然馬上又重做；復原時把原本的選擇也放回去。 */
  const before = {};
  let turn = Promise.resolve(); // 一件做完才做下一件：復原要送兩次，中間又刪了別的，後到的那一次會把剛刪的又打開
  const throwAway = (...what) => (turn = turn.then(() => binned(...what)));
  async function binned(kind, undo = false) {
    const r = rows.find((x) => x.kind === kind), was = { mode: now().mode, kinds: now().kinds }, held = [r.drop, r.back].includes(document.activeElement);
    try {
      onPrep(await api(undo ? 'POST' : 'DELETE', `/api/books/${book.id}/made/${kind}${undo ? '/restore' : ''}`));
      const old = undo && before[kind];
      if (old && !outside) onPrep(await api('PUT', `/api/books/${book.id}/prep`, { mode: old.mode, kinds: old.mode === 'pick' ? old.kinds : [] }));
      if (undo) delete before[kind]; else before[kind] = was;
      said.hidden = true;
      draft = false;
      mode = now().mode;
      picked = new Set(mode === 'off' ? [] : now().kinds);
    } catch (e) { said.textContent = e.message; said.hidden = false; }
    paint();
    save?.look(true);
    if (held) (r.drop.hidden ? r.back : r.drop).focus({ preventScroll: true }); // 按的那顆藏起來了，換成同一個位置的另一顆
  }
  // 要花錢的先算給人看，按了〔開始處理〕才算數
  const changed = () => { mode = picked.size ? 'pick' : 'off'; if (outside && picked.size) { draft = true; paint(); } else send(); };
  /** 上面三列換了：新選的打開、不再看的關掉（做好的留著）。沒動過開關的（auto）小程式自己會跟；全部關掉的不會自己打開。 */
  const moved = (was, code) => {
    if (mode !== 'pick') return;
    const codes = codesOf(three()).filter((k) => k !== 'original'), left = [...picked].filter((k) => codes.includes(k) || !was.includes(k)), next = new Set([...left, ...codes.filter((k) => !was.includes(k) || k === code)]);
    if ([...next].join() === [...picked].join()) return;
    picked = next;
    changed();
  };
  // 用什麼打開：只改這一本。跟通用設定不一樣的才有〔套用通用設定〕可以按
  const failed = (e) => { said.textContent = e.message; said.hidden = false; };
  const told = el('div'), entry = el('div', 'gr-sec'), last = el('div', 'gr-which'), own = el('div', 'gr-sm gr-over'), follow = btn(tr`套用通用設定`, () => use(usual()));
  const views = threePick(pack, 'r-view', three(), (next, code) => use(next, code), { more: here, onFail: failed });
  async function use(next, code) { const was = codesOf(three()); await onThree(next, rewritten(code)); views.set(three()); moved(was, code); paint(); }
  last.append(own, follow);
  entry.append(el('h3', 'gr-t-sec', tr`書用什麼打開`), views.node, last);
  node.append(el('div', 'r-title', book.title), told, entry);

  const list = el('ul', 'gr-list gr-open r-list'), rows = [], row = (kind) => {
    const li = el('li'), row = el('div', 'gr-item'), text = el('div'), name = el('div', '', long(kind, pack)), bar = el('div', 'gr-bar'), full = el('span'), note = el('div', 'gr-sm');
    const own = el('span', 'gr-own', tr`原文就是這一級`);
    if (pack.notes[kind]) name.append(el('span', 'gr-sm', `　${pack.notes[kind]}`));
    name.append('\u2002', own); // 用空白隔開，不用邊距：換到下一行時才會從最左邊開始
    const sw = toggle(false, (v) => {
      if (v) picked.add(kind); else picked.delete(kind);
      changed();
    }, long(kind, pack));
    // 一種只露出一顆：平常是刪掉；刪了、還沒做新的，就是復原（跟對話框關過沒有無關，放 30 天）；做了新的又變回刪掉
    const drop = btn(tr`刪掉`, () => throwAway(kind)), back = btn(tr`復原`, () => throwAway(kind, true));
    drop.classList.add('r-drop');
    back.classList.add('r-back');
    drop.setAttribute('aria-label', tr`刪掉做好的${long(kind, pack)}`);
    back.setAttribute('aria-label', tr`復原刪掉的${long(kind, pack)}`);
    bar.append(full);
    text.append(name, bar, note);
    row.append(text, drop, back, sw.node);
    li.append(row);
    rows.push({ kind, li, own, full, note, sw, drop, back });
  };
  // 加一種：現在沒有在看、也想先做好的
  const extra = el('div', 'gr-sec'), more = el('div', 'gr-row'), long_ = el('div', 'gr-sm');
  let added = '';
  const adds = twoPick(pack, tr`加一種`, 'r-add', (code) => { added = code; paint(); }, { original: false, more: here, onFail: failed });
  const add = btn(tr`加入`, () => {
    picked.add(added);
    added = '';
    changed();
  });
  more.append(long_, add);
  extra.append(adds.node, more);
  const go = btn(tr`開始處理`, send, { wide: true }), foot = el('div', 'gr-row');
  foot.append(total, go);
  paused.append(el('div', '', tr`這本現在暫停著`), btn(tr`開始`, async () => {
    try { onPrep(await api('PUT', `/api/books/${book.id}/prep`, { run: true })); } catch (e) { said.textContent = e.message; said.hidden = false; }
    paint();
  }));
  const ahead = el('div', 'gr-sec');
  ahead.append(el('h3', 'gr-t-sec', tr`在背景先做好的`), what, list, foot, paused);
  const rest = el('div', 'gr-sec');
  node.append(ahead, extra, said, rest);
  const only = ownPart(book.id, pack, kindsOf(pack, now()), now, () => engine().run !== false, onPrep, () => { paint(); save?.look(true); });
  { const who = namesRow(book.id, book.title); rest.append(who.node); who.look(); }
  if (langs.length > 1) { // 只裝了一種語言時沒有東西可以選
    const row = el('div', 'gr-row'), say = el('label', '', tr`書的語言（原文）`), choice = langSelect(langs, pack.code);
    say.htmlFor = choice.id = 'r-lang';
    choice.addEventListener('change', () => { d.close(); onLang(choice.value); });
    row.append(say, choice);
    told.append(row); // 語言認錯了，下面全部都不對，所以放最上面
  }
  rest.hidden = !rest.children.length;
  node.append(only.node);
  const save = here ? saveAs(book, prep) : null; // 存成檔案只在自己的電腦上
  if (save) node.append(save.node);

  /** 還沒做的要多久、多少錢。 */
  const need = (kind, words) => {
    if (outside) return source ? cost(source, kind, words) : { tokens: 0, cost: null };
    return { s: words * prep().rate[translated(kind) ? 'zh' : 'simple'] };
  };
  const write = (n) => (outside ? (source ? tr`約 ${n.cost === null ? '' : tr`${money(n.cost, source.currency)}，`}${tokens(Math.round(n.tokens))} token` : '') : tr`約 ${span(Math.max(1, Math.round(n.s)))}`);
  function paint() {
    const it = now();
    if (!it) return;
    if (!draft && mode !== 'pick') picked = new Set(it.kinds);
    const want = mode === 'off' ? new Set() : picked, sum = { s: 0, tokens: 0, cost: 0 };
    let left = 0;
    // 只列用得到的：上面三列選的、用「加一種」加的、做過的、刪掉還能復原的
    const { share, gone } = it, codes = codesOf(three()), listed = [...new Set([...codes, ...kindsOf(pack, it), ...want])].filter((k) => k && k !== 'original' && (codes.includes(k) || want.has(k) || share[k]?.[0] || gone?.[k]));
    for (const k of listed) if (!rows.some((r) => r.kind === k)) row(k);
    rows.sort((a, b) => listed.indexOf(a.kind) - listed.indexOf(b.kind));
    if (rows.some((r, i) => list.children[i] !== r.li)) { const at = document.activeElement; list.append(...rows.map((r) => r.li)); if (list.contains(at)) at.focus({ preventScroll: true }); }
    const whole = Math.max(0, ...Object.values(share).map(([, all]) => all));
    for (const r of rows) {
      const [have, all] = share[r.kind] ?? [0, whole], words = all - have, on = want.has(r.kind);
      r.li.hidden = !listed.includes(r.kind);
      const p = percent([have, all]), n = need(r.kind, words);
      r.own.hidden = it.grade !== r.kind;
      r.sw.set(on);
      r.full.style.width = `${p}%`;
      r.li.dataset.state = p === 100 ? 'ok' : on ? 'busy' : 'idle';
      const gone = !have && !!it.gone?.[r.kind];
      r.back.hidden = !gone;
      r.drop.hidden = gone;
      setOff(r.drop, !have, tr`還沒有做好的可以刪`);
      if (have) r.drop.title = tr`刪掉做好的${long(r.kind, pack)}`;
      r.note.textContent = p === 100 ? tr`已完成` : gone ? tr`已刪掉，30 天內可以復原` : tr`做好 ${p}%，還要${write(n) || tr`做 ${words.toLocaleString()} 字`}`;
      if (!on && !have && !gone && it.grade && pack.levels.indexOf(it.grade) <= pack.levels.indexOf(r.kind) && rewritten(r.kind)) { // 要強行改寫就從這裡
        const cost = write(n) || tr`要做 ${words.toLocaleString()} 字`;
        r.note.textContent = it.grade === r.kind ? tr`原文大約就是 ${r.kind}，通常不用改寫。還是要改寫就打開，${cost}` : tr`原文比 ${r.kind} 簡單，通常不用改寫。還是要改寫就打開，${cost}`;
      }
      if (!on || !words) continue;
      left++;
      sum.s += n.s ?? 0;
      sum.tokens += n.tokens ?? 0;
      sum.cost = n.cost == null || sum.cost === null ? null : sum.cost + n.cost;
    }
    what.textContent = it.plain && mode === 'auto' ? tr`原文大約是 ${it.grade}，不用改寫。還是要改寫就把下面那一級打開。` : outside ? tr`選好之後按〔開始處理〕才會送出去、開始花錢。` : tr`打開的會先把整本做好；沒打開的，讀到哪裡做到哪裡。做好的都留著。`;
    if (!added || listed.includes(added)) added = [pack.level, ...(pack.same ? [] : [pack.tag]), ...pack.levels, ...(pack.into ?? []).map((x) => x.tag)].find((k) => !listed.includes(k)) ?? pack.level;
    adds.set(added, pack.level);
    const there = want.has(added), n = need(added, whole), price = write(n);
    long_.textContent = there ? tr`上面已經有了` : outside ? tr`整本${price}。按〔加入〕之後還要按〔開始處理〕才會花錢` : tr`整本${price}，用這台電腦的模型，不用錢`;
    setOff(add, there, tr`上面已經有了`);
    const same = alike(three(), usual());
    own.textContent = same ? tr`跟通用設定一樣` : tr`跟通用設定不一樣`;
    follow.hidden = same;
    total.textContent = !want.size ? '' : !left ? tr`選的都已完成` : tr`選的還要${write(sum) || tr`一些時間`}`;
    go.hidden = !draft || !left;
    only.paint();
    paused.hidden = (prep().state !== 'off' && !it.hold) || !want.size || !left || draft;
  }
  paint();
  d.open();
  return { event() { paint(); save?.look(); } };
}

/** 只有自己看得到的那一份：自己按〔重新改寫〕、用自己的提示詞做的。沒有的時候整段不出現。owner()＝是不是主人，只有主人能換成大家共用。 */
function ownPart(id, pack, kinds, now, owner, onPrep, done) {
  const say = (kind) => long(kind, pack), node = el('div', 'gr-sec'), list = el('ul', 'gr-list gr-open'), wrong = el('div', 'gr-sm gr-is-bad'), about = el('div', 'gr-sm');
  wrong.setAttribute('role', 'status');
  const rows = kinds.map((kind) => {
    const li = el('li'), item = el('div', 'gr-item'), text = el('div'), note = el('div', 'gr-sm');
    const key = (name, method, tail, say) => {
      const b = btn(name, async () => {
        wrong.textContent = '';
        try { onPrep(await api(method, `/api/books/${id}/own/${kind}${tail}`)); } catch (e) { wrong.textContent = e.message; }
        done();
        if (b.hidden) [...item.querySelectorAll('button')].find((x) => !x.hidden)?.focus({ preventScroll: true }); // 按的那顆藏起來了，換成同一列的另一顆
      });
      b.setAttribute('aria-label', say);
      return b;
    };
    const share = key(tr`給大家用`, 'POST', '/share', tr`你自己那一份${say(kind)}給大家用`), drop = key(tr`刪掉`, 'DELETE', '', tr`刪掉你自己那一份${say(kind)}`);
    const back = key(tr`復原`, 'POST', '/restore', tr`復原你自己那一份${say(kind)}`), undo = key(tr`換回來`, 'POST', '/unshare', tr`${say(kind)}換回原本的`);
    text.append(el('div', '', say(kind)), note);
    item.append(text, share, drop, back, undo);
    li.append(item);
    list.append(li);
    return { kind, li, note, share, drop, back, undo };
  });
  node.append(el('h3', 'gr-t-sec', tr`只有你看得到的`), about, list, wrong);
  return { node, paint() {
    const mine = now()?.mine ?? {};
    node.hidden = !Object.keys(mine).length;
    about.textContent = owner() ? tr`你自己按〔重新改寫〕、或用自己的提示詞做的，別人看的是大家共用的那一份。給大家用之後，原本那一份還留 30 天。` : tr`你自己按〔重新改寫〕、或用自己的提示詞做的，別人看的是大家共用的那一份。`;
    for (const r of rows) {
      const [live, gone, given] = mine[r.kind] ?? [0, 0, 0], n = (x) => x.toLocaleString();
      r.li.hidden = !live && !gone && !given;
      r.share.hidden = !live || !owner();
      r.drop.hidden = !live;
      r.undo.hidden = !!live || !given;
      r.back.hidden = !!live || !!given || !gone;
      r.note.textContent = live ? tr`${n(live)} 段` : given ? tr`${n(given)} 段給大家用了，30 天內可以換回來` : tr`${n(gone)} 段刪掉了，30 天內可以復原`;
    }
  } };
}

const LOOK_MS = 5000; // 對話框開著時，多久重數一次還有幾段沒做好
/** 另存成 EPUB：把做好的放回原本的書，存成新的一本。 */
function saveAs(book, prep) {
  const node = el('section', 'gr-sec'), row = el('div', 'gr-row'), pick = el('select', 'gr-input gr-w3 r-kind'), note = el('div', 'gr-sm gr-two r-left');
  const go = btn(tr`匯出`, () => {
    const a = el('a');
    a.href = `/api/books/${book.id}/newbook/${pick.value}.epub`;
    a.download = '';
    a.click();
    note.textContent = tr`正在做這個檔，好了會出現在瀏覽器的下載。`;
    busy = Date.now();
  });
  const { pack } = book, tail = pack.code === 'en' && pack.tag === 'ZH' ? { ZH: native, BOTH: tr`英中對照` } : {};
  let kinds = null, last = 0, busy = 0, own = false;
  pick.setAttribute('aria-label', tr`要存哪一種`);
  pick.addEventListener('change', () => { own = true; busy = 0; say(); });
  row.append(pick, go);
  node.append(el('h3', 'gr-t-sec', tr`匯出 EPUB`), row, note);
  function say() {
    const has = !!pick.value;
    setOff(go, !has, tr`還沒有做好的可以存`);
    pick.disabled = !has;
    if (!has) { note.textContent = tr`還沒有做好的。完成一種之後，可以存成新的一本 EPUB，放到別的閱讀器看。`; return; }
    if (Date.now() - busy < LOOK_MS) return;
    const [left, all] = kinds[pick.value === 'BOTH' ? pack.tag : pick.value];
    note.textContent = tr`${left ? tr`全部 ${all.toLocaleString()} 段裡有 ${left.toLocaleString()} 段還沒做好，那幾段放原文。` : tr`${all.toLocaleString()} 段都做好了。`}圖片、目錄、排版照原本的書，${(translated(pick.value) || pick.value === 'BOTH') && !tail[pick.value] ? tr`書名後面會寫是哪種語言` : tr`書名後面加（${tail[pick.value] ?? pick.value}）`}。`;
  }
  async function look(now = false) {
    if (!now && Date.now() - last < LOOK_MS) return;
    last = Date.now();
    try { ({ kinds } = await api('GET', `/api/books/${book.id}/newbook`)); } catch (e) { note.textContent = e.message; return; }
    const list = Object.keys(kinds).filter((k) => kinds[k][1] > kinds[k][0] && !mixed(k)).flatMap((k) => (translated(k) ? [[k, nameOf(pack, k)], ...(k === pack.tag ? [['BOTH', tr`原文＋${native}`]] : [])] : [[k, tr`改寫 ${k}`]])), was = own || pick.value ? pick.value : prep().detail[book.id]?.level ?? pack.level;
    if ([...pick.options].map((o) => o.value).join() !== (list.map(([v]) => v).join() || '')) {
      pick.replaceChildren(...(list.length ? list.map(([v, t]) => new Option(t, v)) : [new Option(tr`還沒有`, '')]));
      pick.value = list.some(([v]) => v === was) ? was : list[0]?.[0] ?? '';
    }
    say();
  }
  look(true);
  return { node, look };
}
