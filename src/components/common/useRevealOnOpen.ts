import { useEffect, useRef } from 'react';

/** 滚动时长：比卡片展开动画（0.4s）略短，和展开同时进行 */
const DURATION = 280;
/** 滚完后卡片和可视区边缘留的空隙 */
const GAP = 16;

/** 找最近的可滚动祖先；找不到就是整个页面 */
function scrollParent(el: HTMLElement): HTMLElement | null {
  for (let p = el.parentElement; p; p = p.parentElement) {
    const oy = getComputedStyle(p).overflowY;
    if ((oy === 'auto' || oy === 'scroll') && p.scrollHeight > p.clientHeight) return p;
  }
  return null;
}

const easeOut = (x: number) => 1 - Math.pow(1 - x, 3);

/**
 * 折叠卡片展开时，如果展开后的底部会超出可视区，就同步往上滚，让整张卡露出来。
 * - 不等展开动画结束：一开始就算出展开后的高度，滚动和展开同时进行
 * - 卡片本来就完整可见时不滚；比可视区还高时最多滚到卡片顶部贴边，标题不会被滚出去
 * - 用户滚轮 / 触摸时立即停下，不跟用户抢
 * - 只在「收起 → 展开」时触发
 */
export function useRevealOnOpen<T extends HTMLElement>(open: boolean) {
  const ref = useRef<T>(null);
  const was = useRef(open);

  useEffect(() => {
    const opened = open && !was.current;
    was.current = open;
    const el = ref.current;
    if (!opened || !el) return;

    // 展开后要多出来的高度 = 内容实际高度 - 当前（动画起点）高度
    const body = el.querySelector<HTMLElement>('.ib');
    const inner = body?.firstElementChild as HTMLElement | null;
    const extra = body && inner ? Math.max(0, inner.scrollHeight - body.getBoundingClientRect().height) : 0;

    const box = scrollParent(el);
    const view = box ? box.getBoundingClientRect() : { top: 0, bottom: window.innerHeight };
    const rect = el.getBoundingClientRect();
    const need = rect.bottom + extra + GAP - view.bottom;
    const room = rect.top - view.top - GAP;
    // 卡片顶部在可视区上方（比如从概览跳过来）：往上滚到顶部露出；否则往下滚到底部露出，但标题不能被滚出去
    const delta = room < 0 ? room : Math.min(need, room);
    if (Math.abs(delta) <= 1) return;

    const getY = () => (box ? box.scrollTop : window.scrollY);
    const setY = (y: number) => (box ? (box.scrollTop = y) : window.scrollTo(0, y));
    const from = getY();

    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      setY(from + delta);
      return;
    }

    let raf = 0;
    let start = 0;
    const stop = () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('wheel', stop);
      window.removeEventListener('touchstart', stop);
    };
    const step = (now: number) => {
      if (!start) start = now;
      const p = Math.min(1, (now - start) / DURATION);
      setY(from + delta * easeOut(p));
      if (p < 1) raf = requestAnimationFrame(step);
      else stop();
    };
    window.addEventListener('wheel', stop, { passive: true });
    window.addEventListener('touchstart', stop, { passive: true });
    raf = requestAnimationFrame(step);
    return stop;
  }, [open]);

  return ref;
}
