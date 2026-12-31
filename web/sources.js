// 書庫與模型從哪裡來。第一次使用（setup.js）與〔設定〕（program.js）共用。
import { btn, el, setOff } from '/ui/gr-ui.js';
import { joined, tr } from '/ui/text.js';
import { aPage, span } from './prep.js';
import { api } from './reader/store.js';

const quiet = (e) => { if (e.code) console.error('[gr]', e); }; // 正在離開這一頁時請求會被切斷，那種不用記
const PAUSED = ['paused', 'stopped', 'none', 'error'];
const FOLDER_FROM = 2 ** 48; // folder.py 的 ID_FROM
const BUSY = ['running', 'checking'];
export const gb = (n) => (n < 2 ** 30 ? `${Math.round(n / 2 ** 20)} MB` : `${(n / 2 ** 30).toFixed(1)} GB`); // 照 Windows 的算法
export const tell = (node, text, bad) => { node.textContent = text; node.classList.toggle('gr-is-bad', !!bad); node.hidden = !text; };

export class Sources {
  constructor(values, canPick) {
    Object.assign(this, { values, canPick, engine: { state: 'stopped', message: '' }, watch: [] });
  }

  static async load() {
    const [{ values }, status] = await Promise.all([api('GET', '/api/settings'), api('GET', '/api/status')]);
    return Object.assign(new Sources(values, status.can_pick), { status });
  }

  /** 小程式推來的事件都交給它。 */
  event(e) {
    if (e.type === 'hello' || e.type === 'engine') this.engine = e.type === 'hello' ? e.engine : e;
    const download = e.type === 'hello' ? e.download : e.type === 'download' ? e : null;
    for (const f of this.watch) f(download);
  }

  /** 一個路徑：輸入框＋〔選擇〕〔儲存〕。saved(說明那一行)＝存好之後要做的事；ask(新的, 存, 恢復)＝存之前先問。 */
  path(sec, kind, label, saved, ask = null) {
    const { values } = this, key = `${kind}_path`, field = el('div', 'gr-field'), name = el('label', '', label), row = el('div', 'gr-row'), input = el('input', 'gr-input'), said = el('div', 'gr-sm');
    input.id = `s-${kind}`;
    input.spellcheck = false;
    input.value = values[key];
    name.htmlFor = input.id;
    said.setAttribute('role', 'status');
    said.hidden = true;
    const put = async (v) => {
      try {
        ({ [key]: values[key] } = (await api('PUT', '/api/settings', { [key]: v })).values);
        show();
        await saved(said);
      } catch (e) { tell(said, tr`沒有存到：${e.message}`, true); }
    };
    const save = (v) => (ask ? ask(v, () => put(v), show) : put(v));
    const keep = btn(tr`儲存`, () => save(input.value)), mark = () => setOff(keep, input.value.trim() === values[key], tr`沒有改過`);
    const show = () => { input.value = values[key]; mark(); };
    input.addEventListener('input', mark);
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) save(input.value); });
    row.append(input);
    if (this.canPick) {
      const choose = btn(tr`選擇`, async () => {
        setOff(choose, true, tr`選檔視窗開著`);
        try { const { path: got } = await api('POST', `/api/pick/${kind}`, {}); if (got) await save(got); } catch (e) { tell(said, e.message, true); }
        setOff(choose, false);
      });
      row.append(choose);
    }
    row.append(keep);
    field.append(name, row, said);
    sec.append(field);
    mark();
    return { said, save, input, show };
  }

  /** 書庫：路徑＋自動找到的。first＝還沒選過時直接用找到的第一個。 */
  library(sec, { first = false, onLibrary = () => {} } = {}) {
    const { values } = this, found = el('div');
    let list = [];
    const others = () => found.replaceChildren(...list.filter((p) => p !== values.library_path).slice(0, 4).map((p) => {
      const row = el('div', 'gr-row'), text = el('div', 's-path gr-sm', tr`找到 ${p}`);
      text.title = p;
      row.append(text, btn(tr`使用`, () => box.save(p)));
      return row;
    }));
    const read = async (said) => {
      tell(said, values.library_path ? tr`正在讀書庫` : '');
      onLibrary();
      others();
      if (values.library_path) await count(said, true);
    };
    /** 只看 Calibre 這一邊；一般資料夾讀不到是另一格的事。all＝沒有錯也寫有幾本。 */
    const count = async (said, all) => {
      try {
        const { books, wrong } = await api('GET', '/api/calibre/books'), bad = wrong.find((w) => !w.code.startsWith('library_folder'));
        if (bad) tell(said, bad.message, true);
        else if (all) tell(said, tr`讀到 ${books.filter((b) => b.id < FOLDER_FROM).length.toLocaleString()} 本有 EPUB 的書`);
      } catch (e) { tell(said, e.message, true); }
    };
    const box = this.path(sec, 'library', tr`Calibre 的書庫資料夾`, read);
    sec.append(found);
    api('GET', '/api/calibre/libraries').then((d) => {
      list = d.found;
      if (this.status.nas && !list.length && !d.folders.length) tell(box.said, tr`容器裡沒有找到 /books 或 /calibre，檢查 compose.yaml 的 volumes。`, true);
      others();
      if (first && !values.library_path && list[0]) box.save(list[0]);
      else if (first && !this.status.nas && !list.length && !values.library_path) tell(box.said, tr`沒有自動找到書庫。`);
    }).catch(quiet);
    if (values.library_path) {
      if (first) read(box.said);
      else count(box.said, false);
    }
  }

  /** 一般的資料夾：沒有用 Calibre 的人，或 Calibre 以外還有別的書。 */
  folder(sec, { first = false, onLibrary = () => {} } = {}) {
    let run = 0;
    const read = async (said, quiet) => {
      const now = run += 1;
      if (!quiet) onLibrary();
      if (!this.values.folder_path) { tell(said, ''); return; }
      for (;;) {
        let d;
        try { d = await api('GET', '/api/calibre/books'); } catch (e) { if (now === run) tell(said, e.message, true); return; }
        if (now !== run) return;
        const wrong = d.wrong.find((w) => w.code.startsWith('library_folder')), n = d.books.filter((b) => b.id >= FOLDER_FROM).length;
        if (wrong) { tell(said, wrong.message, true); return; }
        const { left, bad, busy } = d.folder;
        tell(said, tr`${busy ? tr`正在看裡面有哪些書，還有 ${left.toLocaleString()} 個檔。已經` : ''}找到 ${n.toLocaleString()} 本 EPUB${bad ? tr`，另外 ${bad.toLocaleString()} 個檔壞了、打不開` : ''}`);
        if (!busy) { if (!quiet) onLibrary(); return; }
        await new Promise((go) => { setTimeout(go, 2000); });
        if (!said.isConnected) return;
      }
    };
    const box = this.path(sec, 'folder', tr`一般放 EPUB 的資料夾（沒有 Calibre 就選這個）`, read);
    box.input.placeholder = tr`沒有就空著`;
    if (this.values.folder_path) read(box.said, true);
    if (!this.status.nas) return;
    const found = el('div'); // 主機上沒有選檔視窗：掛進容器的資料夾直接列出來選
    let list = [];
    const others = () => found.replaceChildren(...list.filter((p) => p !== this.values.folder_path).map((p) => {
      const row = el('div', 'gr-row'), text = el('div', 's-path gr-sm', tr`找到 ${p}`);
      text.title = p;
      row.append(text, btn(tr`使用`, async () => { await box.save(p); others(); }));
      return row;
    }));
    sec.append(found);
    api('GET', '/api/calibre/libraries').then(async (d) => { list = d.folders; others(); if (first && !this.values.folder_path && list[0]) { await box.save(list[0]); others(); } }).catch(quiet);
  }

  /** 模型：兩個路徑、下載（放進 sec）、狀態與啟動（放進 foot）。apart＝下載的位置放在別段（〔設定〕的「資料放在哪裡」），
   *  那裡換位置時會問要不要把正在用的一起搬（carry.js）。回傳 again()：路徑被小程式改過，重新讀。
   *  沒有螢幕的主機（nas）：llama.cpp 在映像檔裡，模型檔列出來選，最上面是不在這台跑。 */
  model(sec, foot = sec, apart = null, moved = () => {}, carry = null) {
    const { values } = this, { nas } = this.status, files = el('ul', 'gr-list gr-open'), slow = el('div', 'gr-sm'), start = async () => { await api('POST', '/api/engine/start', {}); look(); };
    if (nas) sec.append(el('div', 'gr-sm', tr`模型可以讓家裡有顯示卡的電腦來跑：在那台電腦打開 graded-reader，到〔設定〕的「模型」、「幫忙其他使用者的任務」，填這台主機的網址和〔其他裝置〕裡的配對碼。`), el('h3', 'gr-t-sec', tr`在這台主機上跑`), slow, files);
    const fields = nas ? [] : [this.path(sec, 'model', tr`模型檔（.gguf）`, start), this.path(sec, 'llama', tr`llama.cpp 資料夾`, start)];

    let fits = () => null;
    const paintFiles = () => {
      chosen();
      const card = room.cards.toSorted?.((a, b) => b.total - a.total)[0] ?? room.cards[0]; // 只用一張
      slow.textContent = card ? tr`顯示卡：${card.name}，${gb(card.total * 2 ** 20)}。` : tr`沒有找到顯示卡。用處理器也能跑，但會很慢，不急著看的書才適合。`;
      // 不能用到滿：桌面、瀏覽器也要用。剩不到 least 小程式不會載入；剩不多只是先講，讓使用者自己決定
      fits = (need) => {
        const left = card ? card.total - need : Infinity, size = (mb) => gb(Math.max(0, mb) * 2 ** 20);
        if (left >= room.easy) return null;
        return left < room.least ? { bad: true, text: tr`放不下：顯示卡共 ${size(card.total)}，模型約佔 ${size(need)}。` } : { text: tr`很吃緊：顯示卡共 ${size(card.total)}，模型約佔 ${size(need)}，只剩 ${size(left)} 給其他程式。可以用，但開著別的程式時可能會變慢或停下來。` };
      };
      files.replaceChildren(...(room.files.length ? ['', ...room.files] : []).map((f) => {
        const p = f && f.path, li = el('li'), row = el('div', 'gr-item'), name = el('div'), title = p ? p.split('/').at(-1) : tr`不在這台跑`, no = f && fits(f.need);
        name.append(el('div', 's-path', title), ...(f ? [el('div', `gr-sm${no ? (no.bad ? ' gr-is-bad' : ' gr-is-warn') : ''}`, [no?.text ?? tr`要約 ${gb(f.need * 2 ** 20)} 記憶體`, aPage(f.pace)].filter(Boolean).join('　'))] : []));
        name.title = p;
        row.append(name);
        if (p === values.model_path) { row.append(el('span', 'm-now gr-sm gr-is-on', tr`使用中`)); li.setAttribute('aria-current', 'true'); } else {
          const b = btn(tr`使用`, async () => {
            try { await api('PUT', '/api/settings', { model_path: p }); await start(); await again(); } catch (e) { tell(text, e.message, true); }
          });
          b.setAttribute('aria-label', tr`使用 ${title}`);
          row.append(b);
        }
        li.append(row);
        return li;
      }));
    };

    // ---- 下載 ----
    const box = el('div', 'gr-inset s-get'), row = el('div', 'gr-row'), text = el('div', 'gr-sm'), bar = el('div', 'gr-bar'), full = el('span');
    let now = { state: 'idle' }, room = null;
    const act = btn(tr`下載`, async () => {
      try { paint(await api('POST', `/api/download/${BUSY.includes(now.state) ? 'stop' : 'start'}`, {})); } catch (e) { tell(text, e.message, true); }
    });
    box.append(el('div', '', tr`還沒有的話，可以在這裡下載`));
    const place = nas ? null : this.path(apart ?? box, 'download', apart ? tr`新下載的模型` : tr`放在哪個資料夾`, async () => { await look(); moved(); }, carry?.ask);
    const again = async () => { const got = await api('GET', '/api/settings'); if (!got) return; /* 正在離開這一頁 */ Object.assign(values, got.values); [...fields, place].forEach((f) => f?.show()); await look(); };
    text.setAttribute('role', 'status');
    bar.append(full);
    row.append(text, act);
    box.append(row, bar);
    box.hidden = true;
    sec.append(box);
    const look = async () => {
      try { room = await api('GET', '/api/download'); } catch (e) { room = null; box.hidden = false; setOff(act, true, e.message); tell(text, e.message, true); return; }
      if (!room) return; // 正在離開這一頁
      if (nas) paintFiles();
      paint(room.now);
    };
    const paint = (d) => {
      const was = now.state;
      now = d;
      const busy = BUSY.includes(d.state);
      if (d.state === 'done' && was !== 'done') { // 小程式已經把路徑寫進設定
        again().catch(quiet);
        return;
      }
      if (!room) return;
      box.hidden = !busy && (!room.missing.length || nas && !room.left && !!room.files.length);
      if (place) place.input.placeholder = room.folder;
      bar.hidden = !busy;
      act.textContent = busy ? tr`停止` : tr`下載`;
      setOff(act, !busy && !room.fits, tr`空間不夠，換一個資料夾`);
      if (busy) {
        full.style.width = `${100 * d.done / Math.max(1, d.total)}%`;
        tell(text, tr`${d.message}　${gb(d.done)}／${gb(d.total)}${d.eta_s ? tr`　約 ${span(d.eta_s)}` : ''}`);
      } else if (d.state === 'error') tell(text, d.message, true);
      else if (nas && fits(room.need)?.bad) tell(text, fits(room.need).text, true);
      else if (!room.fits) tell(text, tr`還要 ${gb(room.left)}，這個磁碟只剩 ${gb(room.free)}。換一個資料夾。`, true);
      else tell(text, room.left ? tr`${d.message}要下載 ${gb(room.left)}，這個磁碟剩 ${gb(room.free)}。${apart || nas ? tr`會放在 ${room.folder}` : ''}` : tr`這個資料夾已經有了，按〔下載〕會檢查一次再直接使用。`);
      const near = nas && !busy && d.state !== 'error' && room.fits ? fits(room.need) : null; // 下載之前就先講
      text.classList.toggle('gr-is-warn', !!near && !near.bad);
      if (near && !near.bad) text.textContent = joined(text.textContent, near.text);
    };

    // ---- 狀態 ----
    const line = el('div', 'gr-row s-engine'), state = el('div'), go = btn('', async () => {
      try { this.event({ type: 'engine', ...await api('POST', `/api/engine/${PAUSED.includes(this.engine.state) ? 'start' : 'pause'}`, {}) }); } catch (e) { tell(state, e.message, true); }
    });
    state.setAttribute('role', 'status');
    line.append(state, go);
    const chosen = () => { go.hidden = nas && !values.model_path; };
    foot.append(line);
    this.watch.push((download) => {
      const e = this.engine;
      chosen();
      tell(state, e.eta_s ? tr`${e.message}，約 ${span(e.eta_s)}` : e.message, e.state === 'error');
      const word = PAUSED.includes(e.state) ? tr`啟動模型` : tr`暫停模型`;
      if (go.textContent !== word) go.textContent = word; // 按下去到放開之間字被重寫，WebKit 會當成沒按到
      setOff(go, e.state === 'none', tr`先選好模型檔與 llama.cpp 資料夾`);
      if (download) paint(download);
    });
    look();
    return { again };
  }
}
