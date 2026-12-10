import { useLayoutEffect, useState, type ReactNode } from 'react';

/** 缩放基准：窗口小于它时整体等比缩小；大于它时不放大，多出来的空间留给两个列表 */
const BASE_W = 1100;
const BASE_H = 720;

function measure() {
  const w = document.documentElement.clientWidth || window.innerWidth;
  const h = document.documentElement.clientHeight || window.innerHeight;
  const s = Math.min(1, w / BASE_W, h / BASE_H);
  // 内层的排版尺寸 = 窗口 / 缩放比，缩放后刚好铺满窗口，所以外层永远不会出现滚动条
  return { s, w: w / s, h: h / s };
}

/** 固定高度的舞台：占满窗口，不出外部滚动条；窗口小于基准尺寸时整体等比缩小。fixed 定位的浮层（向导、遮罩、提示）要放在它外面。 */
export function FitStage({ children }: { children: ReactNode }) {
  const [box, setBox] = useState(measure);

  useLayoutEffect(() => {
    let raf = 0;
    const on = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => setBox(measure()));
    };
    window.addEventListener('resize', on);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('resize', on);
    };
  }, []);

  // 缩放比写到根元素上：macOS 红绿灯是原生控件，不跟着页面缩放，顶栏左侧给它让的位置要按缩放比反算回去
  useLayoutEffect(() => {
    document.documentElement.style.setProperty('--fit-s', String(box.s));
  }, [box.s]);

  return (
    <div className="fit-stage">
      <div className="fit-inner" style={{ width: box.w, height: box.h, transform: box.s < 1 ? `scale(${box.s})` : undefined }}>
        {children}
      </div>
    </div>
  );
}
