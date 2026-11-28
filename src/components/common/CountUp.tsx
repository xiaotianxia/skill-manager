import { useEffect, useState } from 'react';

/** 数字从 0 滚到目标值（ease-out cubic，1 秒）。active 变成 true 时重放，减少动效偏好下直接显示终值。 */
export function CountUp({ value, active = true }: { value: number; active?: boolean }) {
  const [shown, setShown] = useState(value);

  useEffect(() => {
    if (!active || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setShown(value);
      return;
    }
    const start = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const p = Math.min(1, (now - start) / 1000);
      setShown(Math.round(value * (1 - Math.pow(1 - p, 3))));
      if (p < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [value, active]);

  return <>{shown}</>;
}
