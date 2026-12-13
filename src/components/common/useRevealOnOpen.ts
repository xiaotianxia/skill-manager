import { useEffect, useRef } from 'react';

/**
 * 折叠卡片展开后，如果卡片底部在可视区外，就平滑滚动让整张卡露出来。
 * 卡片本来就完整可见时不滚；比视口还高时对齐到顶部（block: 'nearest' 的行为）。
 * 只在「收起 → 展开」时触发，首次渲染就是展开的不滚。
 */
export function useRevealOnOpen<T extends HTMLElement>(open: boolean) {
  const ref = useRef<T>(null);
  const was = useRef(open);

  useEffect(() => {
    const opened = open && !was.current;
    was.current = open;
    const el = ref.current;
    if (!opened || !el) return;

    let done = false;
    const reveal = () => {
      if (done) return;
      done = true;
      const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      el.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'nearest' });
    };

    // 等展开动画结束再滚，这时高度才是最终高度；没有动画或事件没来时用兜底定时
    const body = el.querySelector('.ib');
    const onEnd = (e: Event) => {
      if (e.target === body) reveal();
    };
    body?.addEventListener('transitionend', onEnd);
    const timer = window.setTimeout(reveal, 450);
    return () => {
      body?.removeEventListener('transitionend', onEnd);
      window.clearTimeout(timer);
    };
  }, [open]);

  return ref;
}
