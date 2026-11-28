import { useEffect, useState } from 'react';

/** 挂载后下一帧才变 true，让抽屉和遮罩有进场过渡 */
export function useEntered(): boolean {
  const [entered, setEntered] = useState(false);
  useEffect(() => {
    const frame = requestAnimationFrame(() => setEntered(true));
    return () => cancelAnimationFrame(frame);
  }, []);
  return entered;
}
