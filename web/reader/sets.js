// 設定面板「文字」裡的「這一頁用哪一套」：每一套畫一格，用那一套的字型與大小寫幾個字；點了就換，最後一格是另存一套。
// 做法都在 type.js（choose／add／rename／remove），這裡只有畫面。
import { btn, el, setOff } from '/ui/gr-ui.js';
import { tr } from '/ui/text.js';
import { type } from './type.js';

const SAMPLE = { zh: '桃樂絲', ja: 'ドロシー', ko: '도로시' }, WEST = 'Dorothy';
const FIT = { from: 12, to: 24 }; // 格子裡的字多大（px）：照那一套的大小，太大太小收在這中間
const NAME_MAX = 20;
const nameOf = ({ id, name }) => name || { single: tr`平常`, compare: tr`對照` }[id] || tr`另一套`;

export function sets(box, panel, redo) {
  const grid = el('div', 'gr-sets'), about = el('div', 'gr-sm'), row = el('div', 'gr-row'), name = el('input', 'gr-input');
  let gone = null; // 剛刪掉的那一套，關掉面板以前都能復原
  const drop = btn(tr`刪掉`, () => {
    const [view, lang] = panel.now, { settings } = panel, group = `${view}_${lang}`;
    if (gone) { type.restore(settings, gone.lang, gone.id, gone.set, gone.groups); gone = null; } else {
      const id = type.using(settings, group), set = settings.grType.sets[lang][id];
      const groups = Object.entries(settings.grType.use).filter(([g, used]) => used === id && g.endsWith(`_${lang}`)).map(([g]) => g);
      if (type.remove(settings, lang, id)) gone = { lang, id, set, groups };
    }
    redo();
    draw();
  });
  name.type = 'text';
  name.maxLength = NAME_MAX;
  name.setAttribute('aria-label', tr`這一套的名稱`);
  const keep = () => {
    const [view, lang] = panel.now, id = type.using(panel.settings, `${view}_${lang}`), now = type.sets(panel.settings, lang).find((x) => x.id === id), text = name.value.trim();
    if (!now || text === nameOf(now)) return;
    type.rename(panel.settings, lang, id, text);
    panel.apply();
    draw();
  };
  name.addEventListener('change', keep);
  name.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Enter') name.blur(); });
  row.append(name, drop);
  about.textContent = tr`下面改的就是圈起來的這一套，用到它的頁面一起變。`;
  box.append(el('div', '', tr`這一頁用哪一套`), grid, row, about);

  function draw() {
    const [view, lang] = panel.now, group = `${view}_${lang}`, { settings } = panel, all = type.sets(settings, lang), used = type.using(settings, group);
    if (gone && gone.lang !== lang) gone = null;
    const biggest = Math.max(...all.map((x) => x.values.fontSize));
    const tile = (text, said, on) => {
      const b = el('button', 'gr-set gr-raised'), show = el('span', 'gr-set-show', text);
      b.type = 'button';
      b.append(show, el('span', 'gr-set-name', said));
      b.addEventListener('click', on);
      return [b, show];
    };
    grid.replaceChildren(...all.map((x) => {
      const [b, show] = tile(SAMPLE[lang] ?? WEST, nameOf(x), () => { type.choose(settings, group, x.id); gone = null; redo(); draw(); });
      b.setAttribute('aria-pressed', String(x.id === used));
      show.lang = lang;
      show.style.setProperty('--gr-set-font', x.values.fontFamily ? JSON.stringify(x.values.fontFamily) : 'inherit');
      show.style.setProperty('--gr-set-size', `${Math.max(FIT.from, Math.min(FIT.to, 20 * x.values.fontSize / biggest))}px`);
      show.style.setProperty('--gr-set-space', `${x.values.letterSpacing}em`);
      return b;
    }), tile('+', tr`另存一套`, () => { type.add(settings, group, tr`第 ${all.length + 1} 套`); gone = null; redo(); draw(); name.focus(); name.select(); })[0]);
    name.value = nameOf(all.find((x) => x.id === used));
    drop.textContent = gone ? tr`復原` : tr`刪掉`;
    setOff(drop, !gone && all.length < 2, tr`只剩這一套，不能刪`);
  }
  panel.wrap.addEventListener('gr:pick', draw);
  panel.wrap.addEventListener('change', () => queueMicrotask(draw)); // 改了字型、大小，格子裡的字跟著變
}
