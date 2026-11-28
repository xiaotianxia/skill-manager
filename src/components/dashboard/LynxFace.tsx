import { useEffect, useRef, useState } from 'react';

/** 首屏吉祥物：瞳孔跟随鼠标，每 4 秒眨一次眼 */
export function LynxFace() {
  const ref = useRef<SVGSVGElement>(null);
  const [blink, setBlink] = useState(false);

  useEffect(() => {
    const svg = ref.current;
    if (!svg) return;
    const pupils = [...svg.querySelectorAll<SVGEllipseElement>('.pupil')];
    const follow = (e: PointerEvent) => {
      for (const p of pupils) {
        const host = p.parentElement;
        if (!host) continue;
        const r = host.getBoundingClientRect();
        const dx = e.clientX - (r.left + r.width / 2);
        const dy = e.clientY - (r.top + r.height / 2);
        const dist = Math.hypot(dx, dy) || 1;
        const k = Math.min(1, dist / 260);
        p.style.transform = `translate(${((dx / dist) * k * 9).toFixed(2)}px,${((dy / dist) * k * 3.5).toFixed(2)}px)`;
      }
    };
    window.addEventListener('pointermove', follow);
    return () => window.removeEventListener('pointermove', follow);
  }, []);

  useEffect(() => {
    let off: ReturnType<typeof setTimeout> | undefined;
    const id = setInterval(() => {
      setBlink(true);
      off = setTimeout(() => setBlink(false), 140);
    }, 4200);
    return () => {
      clearInterval(id);
      if (off) clearTimeout(off);
    };
  }, []);

  const eye = blink ? 'eye blink' : 'eye';
  return (
    <svg ref={ref} className="face" viewBox="140 236 232 116" aria-hidden="true">
      <g className={eye}>
        <polygon points="156,264 192,250 230,268 194,286" fill="#00C2FF" stroke="#0B1F4D" strokeWidth="4" strokeLinejoin="round" />
        <ellipse className="pupil" cx="194" cy="268" rx="7" ry="13" fill="#0B1F4D" />
      </g>
      <g className={eye}>
        <polygon points="356,264 320,250 282,268 318,286" fill="#00C2FF" stroke="#0B1F4D" strokeWidth="4" strokeLinejoin="round" />
        <ellipse className="pupil" cx="318" cy="268" rx="7" ry="13" fill="#0B1F4D" />
      </g>
      <polygon points="240,318 272,318 256,338" fill="#0B1F4D" stroke="#0B1F4D" strokeWidth="10" strokeLinejoin="round" />
    </svg>
  );
}
