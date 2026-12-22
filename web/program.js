// 程式設定（在選書頁）：書庫、模型、匯出紀錄、關於。
import { btn, dialog, el, setOff } from '/ui/gr-ui.js';
import { api } from './reader/store.js';

const REPO = 'https://github.com/bgtsai/graded-reader';
const PAUSED = ['paused', 'stopped', 'none', 'error'];

/** onLibrary()：書庫換了；engine()：現在的模型狀態。回傳 { engineChanged } 讓外面告訴它模型狀態變了。 */
export async function openProgram({ onLibrary, engine }) {
  const [{ values }, status] = await Promise.all([api('GET', '/api/settings'), api('GET', '/api/status')]);
  const live = {};
  const box = dialog('設定', () => { live.engineChanged = null; });
  box.node.classList.add('s-set');
  const part = (title, note) => {
    const sec = el('div', 'gr-sec');
    sec.append(el('h3', 'gr-t-sec', title));
    if (note) sec.append(el('div', 'gr-sm', note));
    box.node.append(sec);
    return sec;
  };
  const tell = (node, text, bad) => { node.textContent = text; node.classList.toggle('gr-is-bad', !!bad); node.hidden = !text; };

  /** 一個路徑：輸入框＋〔選擇〕〔儲存〕。saved(值)＝存好之後要做的事。 */
  function path(sec, kind, label, saved) {
    const key = `${kind}_path`, field = el('div', 's-field'), name = el('label', '', label), row = el('div', 'gr-row'), input = el('input', 'gr-input'), said = el('div', 'gr-sm');
    input.id = `s-${kind}`;
    input.spellcheck = false;
    input.value = values[key];
    name.htmlFor = input.id;
    said.setAttribute('role', 'status');
    said.hidden = true;
    const save = async (v) => {
      try {
        ({ [key]: values[key] } = (await api('PUT', '/api/settings', { [key]: v })).values);
        input.value = values[key];
        mark();
        await saved(said);
      } catch (e) { tell(said, `沒有存到：${e.message}`, true); }
    };
    const keep = btn('儲存', () => save(input.value)), mark = () => setOff(keep, input.value.trim() === values[key], '沒有改過');
    input.addEventListener('input', mark);
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) save(input.value); });
    row.append(input);
    if (status.can_pick) {
      const choose = btn('選擇', async () => {
        setOff(choose, true, '選檔視窗開著');
        try { const { path: got } = await api('POST', `/api/pick/${kind}`, {}); if (got) await save(got); } catch (e) { tell(said, e.message, true); }
        setOff(choose, false);
      });
      row.append(choose);
    }
    row.append(keep);
    field.append(name, row, said);
    sec.append(field);
    mark();
    return { said, save };
  }

  // ---- 書庫 ----
  const lib = part('Calibre 書庫', '只讀取，不會改動你的書庫。');
  const checkLibrary = async (said) => {
    tell(said, '正在讀書庫');
    onLibrary();
    try { tell(said, `讀到 ${(await api('GET', '/api/calibre/books')).books.length.toLocaleString()} 本有 EPUB 的書`); } catch (e) { tell(said, e.message, true); }
    others();
  };
  const library = path(lib, 'library', '書庫資料夾', checkLibrary), found = el('div');
  lib.append(found);
  let list = [];
  const others = () => found.replaceChildren(...list.filter((p) => p !== values.library_path).slice(0, 4).map((p) => {
    const row = el('div', 'gr-row'), text = el('div', 's-path gr-sm', `找到 ${p}`);
    text.title = p;
    row.append(text, btn('使用', () => library.save(p)));
    return row;
  }));
  api('GET', '/api/calibre/libraries').then((d) => { list = d.found; others(); }).catch((e) => console.error('[gr]', e));
  if (values.library_path) checkLibraryQuietly();
  async function checkLibraryQuietly() { try { await api('GET', '/api/calibre/books'); } catch (e) { tell(library.said, e.message, true); } }

  // ---- 模型 ----
  const model = part('模型'), restart = async () => { await api('POST', '/api/engine/start', {}); };
  path(model, 'model', '模型檔（.gguf）', restart);
  path(model, 'llama', 'llama.cpp 資料夾', restart);
  const row = el('div', 'gr-row'), state = el('div'), act = btn('', async () => {
    try { live.engineChanged(await api('POST', `/api/engine/${PAUSED.includes(engine().state) ? 'start' : 'pause'}`, {})); } catch (e) { tell(state, e.message, true); }
  });
  state.setAttribute('role', 'status');
  row.append(state, act);
  model.append(row, el('div', 'gr-sm', '暫停會空出約 8 GB 的顯示卡記憶體，要玩遊戲時可以用。'));
  live.engineChanged = (e) => {
    tell(state, e.eta_s ? `${e.message}，約 ${e.eta_s >= 90 ? `${Math.round(e.eta_s / 60)} 分` : `${e.eta_s} 秒`}` : e.message, e.state === 'error');
    act.textContent = PAUSED.includes(e.state) ? '啟動模型' : '暫停模型';
    setOff(act, e.state === 'none', '先選好模型檔與 llama.cpp 資料夾');
  };
  live.engineChanged(engine());

  // ---- 匯出 ----
  const out = part('改寫紀錄'), exp = el('div', 'gr-row');
  const dump = btn('匯出', () => { const a = el('a'); a.href = '/api/export/records.zip'; a.download = ''; a.click(); });
  exp.append(el('div', 'gr-sm', '一個 zip，給 Claude 比較不同模型與提示詞的效果。裡面有書的內文，不要公開。'), dump);
  out.append(exp);

  // ---- 關於 ----
  const about = part('關於'), link = (text, href) => { const a = el('a', 'gr-link', text); a.href = href; a.target = '_blank'; a.rel = 'noreferrer'; return a; };
  const line = el('div', 'gr-row'), text = el('div', 'gr-sm', `graded-reader ${status.version}（${status.released}）　MIT 授權　`);
  text.append(link('原始碼', REPO), '　', link('用到的套件', `${REPO}/blob/main/THIRD_PARTY.md`));
  line.append(text);
  about.append(line);
  if (status.dictionary_error) about.append(el('div', 'gr-sm gr-is-bad', status.dictionary_error));

  box.open();
  return live;
}
