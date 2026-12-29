// 手指還按著上下兩條工具列時，不自動收起來；全部放開才重新數。滑鼠不用管：閱讀器自己認滑鼠停在上面，拖到外面也還算（build/make_reader.py 的「按著不收工具列」）。
const fingers = new Set();
export const held = () => fingers.size > 0;

/** bar＝哪一條，again()＝重新數幾秒後收起來。
    手指不能看 pointerenter／pointerleave：iOS 點一下會模擬「滑鼠移進來」卻不會移出去，就永遠不收了。 */
export function watchHold(bar, again) {
  const free = () => { if (!held()) again(); };
  bar.addEventListener('touchstart', (e) => {
    const still = new Set([...e.touches].map((t) => t.identifier));
    for (const id of fingers) if (!still.has(id)) fingers.delete(id); // 萬一哪次放開沒收到，不能一直算按著
    for (const t of e.changedTouches) fingers.add(t.identifier);
    // 放開的事件只送給一開始按到的那個東西：按下去它就被換掉的話，掛在工具列上會收不到
    const from = e.target, end = (x) => {
      for (const t of x.changedTouches) fingers.delete(t.identifier);
      if (x.targetTouches.length) return;
      for (const k of ['touchend', 'touchcancel']) from.removeEventListener(k, end);
      free();
    };
    for (const k of ['touchend', 'touchcancel']) from.addEventListener(k, end);
  }, { capture: true, passive: true });
}
