import { btn, el } from '/ui/gr-ui.js';
import { install } from './reader/bridge.js';
import { api, saver } from './reader/store.js';

const id = Number(location.pathname.split('/')[2]);

function fail(message) {
  document.getElementById('cwfm-loading')?.remove();
  const box = el('div', 'gr read-failed');
  box.append(el('p', 'gr-t-sec', message), btn('回書架', () => { location.href = '/'; }));
  document.body.append(box);
}

try {
  const [book, settings] = await Promise.all([api('POST', `/api/books/${id}/open`, {}), api('GET', '/api/settings')]);
  document.title = book.title;
  const reader = settings.values.reader;
  window.__cwfmBoot = {
    bookId: id,
    settings: Object.keys(reader).length ? reader : null, // null＝閱讀器照這台裝置算第一次的預設
    position: book.state.position ?? null,
    api: '/api/reader',
  };
  const saveSettings = saver('PUT', '/api/settings'), saveState = saver('PUT', `/api/books/${id}/state`);
  document.addEventListener('cwfm:gm-set', ({ detail: { key, value } }) => {
    if (key === 'cwfm-settings') saveSettings({ reader: value });
    else if (key === `cwfm-position-${id}`) saveState({ position: value });
    // 書籤與跳轉紀錄閱讀器會逐筆送 /api/reader，這裡不用再存
  });
  install();
  await import('./vendor/reader.js');
} catch (e) {
  console.error(e);
  fail(e.code ? e.message : '閱讀器打不開，請重新整理再試一次。');
}
