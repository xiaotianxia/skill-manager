import { useEffect, useId, useRef } from 'react';

// viewBox="140 236 232 116" 里各部件的中心（用户坐标）
const VIEW = { x: 140, y: 236, w: 232 };
const EYE_POINTS = ['156,264 192,250 230,268 194,286', '356,264 320,250 282,268 318,286'];
const EYE_C: ReadonlyArray<{ x: number; y: number }> = [
  { x: 193, y: 268 },
  { x: 319, y: 268 },
];
const PUPIL_C: ReadonlyArray<{ x: number; y: number }> = [
  { x: 194, y: 268 },
  { x: 318, y: 268 },
];
const HEAD_C = { x: 256, y: 300 };

/** 瞳孔在眼眶里最大位移（用户坐标） */
const MAX_X = 10;
const MAX_Y = 4.5;
/** 扫描时左右扫视的相位除数（毫秒）：越小越快，130 约 0.8 秒一个来回（原 240 约 1.5 秒） */
const SCAN_PERIOD = 130;
/** 鼠标停多久后眼睛开始自己四处看（毫秒） */
const IDLE_AFTER = 2200;

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const rand = (a: number, b: number) => a + Math.random() * (b - a);
const f = (n: number) => n.toFixed(2);

interface Eye {
  x: number;
  y: number;
  vx: number;
  vy: number;
  tx: number;
  ty: number;
}

/**
 * 首屏吉祥物。动画全部由一个 rAF 循环直接写 SVG 属性，不经过 React 渲染：
 * - 瞳孔用弹簧追踪鼠标（带约 15% 过冲），两只眼各算各的角度，鼠标靠近时会聚
 * - 整张脸随鼠标轻微倾斜，鼻子和眼眶有视差；鼠标越近瞳孔越圆
 * - 点击时瞳孔放大、眼睛睁大一下
 * - 眨眼间隔随机，偶尔连眨两下
 * - 鼠标不动 2 秒后眼睛自己四处看；scanning 时左右扫视
 * 系统开启「减少动态效果」时保持静止。
 */
export function LynxFace({ scanning = false, className }: { scanning?: boolean; className?: string }) {
  const ref = useRef<SVGSVGElement>(null);
  // 同一页面可能同时有多张脸（首页 + 扫描遮罩），clipPath 的 id 必须各自唯一
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const scanRef = useRef(scanning);

  useEffect(() => {
    scanRef.current = scanning;
  }, [scanning]);

  useEffect(() => {
    const svg = ref.current;
    if (!svg) return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

    const head = svg.querySelector<SVGGElement>('[data-head]');
    const nose = svg.querySelector<SVGPolygonElement>('[data-nose]');
    const eyes = [...svg.querySelectorAll<SVGGElement>('[data-eye]')];
    const pupils = [...svg.querySelectorAll<SVGEllipseElement>('[data-pupil]')];
    if (!head || !nose || eyes.length !== 2 || pupils.length !== 2) return;

    const t0 = performance.now();
    const st = {
      p: [0, 1].map((): Eye => ({ x: 0, y: 0, vx: 0, vy: 0, tx: 0, ty: 0 })),
      dil: 1,
      dilV: 0,
      dilT: 1,
      tilt: 0,
      tiltV: 0,
      tiltT: 0,
      startle: 0,
      lastMove: -Infinity, // 一开始就当作没人动鼠标：先自己看看
      nextWander: t0 + 800,
      nextBlink: t0 + 1800,
      blinkAt: -1,
    };
    const ptr = { x: 0, y: 0 };

    const onMove = (e: PointerEvent) => {
      ptr.x = e.clientX;
      ptr.y = e.clientY;
      st.lastMove = performance.now();
    };
    const onDown = (e: PointerEvent) => {
      ptr.x = e.clientX;
      ptr.y = e.clientY;
      st.lastMove = performance.now();
      st.startle = 1;
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerdown', onDown);

    let raf = 0;
    let last = t0;
    let settledDrawn = false;

    const loop = (now: number) => {
      raf = requestAnimationFrame(loop);
      const dt = Math.min(now - last, 50);
      last = now;
      // 切到别的页面时这张脸是 display:none，什么都不用做
      if (svg.getClientRects().length === 0) return;

      const scanningNow = scanRef.current;
      const active = now - st.lastMove < IDLE_AFTER;

      if (scanningNow) {
        const sx = Math.sin(now / SCAN_PERIOD) * MAX_X;
        const sy = Math.sin(now / 610) * 1.2;
        for (const p of st.p) {
          p.tx = sx;
          p.ty = sy;
        }
        st.dilT = 1.25;
        st.tiltT = Math.sin(now / SCAN_PERIOD) * 2;
      } else if (active) {
        const r = svg.getBoundingClientRect();
        const k = r.width / VIEW.w;
        const toScreen = (c: { x: number; y: number }) => ({
          x: r.left + (c.x - VIEW.x) * k,
          y: r.top + (c.y - VIEW.y) * k,
        });
        EYE_C.forEach((c, i) => {
          const s = toScreen(c);
          const dx = ptr.x - s.x;
          const dy = ptr.y - s.y;
          const d = Math.hypot(dx, dy) || 1;
          // 开方曲线：鼠标稍微离开中心瞳孔就大幅偏过去，跟得更灵敏
          const reach = Math.min(1, d / 160) ** 0.6;
          st.p[i].tx = (dx / d) * reach * MAX_X;
          st.p[i].ty = (dy / d) * reach * MAX_Y;
        });
        const h = toScreen(HEAD_C);
        const hdx = ptr.x - h.x;
        const faceDist = Math.hypot(hdx, ptr.y - h.y);
        st.tiltT = clamp(hdx / 400, -1, 1) * 3.5;
        st.dilT = 0.85 + 0.5 * (1 - Math.min(1, faceDist / 650));
      } else if (now >= st.nextWander) {
        const center = Math.random() < 0.3;
        const tx = center ? 0 : rand(-1, 1) * MAX_X * 0.9;
        const ty = center ? 0 : rand(-1, 1) * MAX_Y * 0.8;
        for (const p of st.p) {
          p.tx = tx;
          p.ty = ty;
        }
        st.tiltT = (tx / MAX_X) * 1.5;
        st.dilT = 1;
        st.nextWander = now + rand(700, 2100);
      }

      // 弹簧：k=0.22、阻尼 0.62 约 15% 过冲，十来帧就稳住；按帧间隔补步数，掉帧时速度不变
      const steps = Math.max(1, Math.round(dt / 16.7));
      for (let s = 0; s < steps; s++) {
        for (const p of st.p) {
          p.vx = (p.vx + (p.tx - p.x) * 0.22) * 0.62;
          p.vy = (p.vy + (p.ty - p.y) * 0.22) * 0.62;
          p.x += p.vx;
          p.y += p.vy;
        }
        st.dilV = (st.dilV + (st.dilT + st.startle * 0.45 - st.dil) * 0.12) * 0.7;
        st.dil += st.dilV;
        st.tiltV = (st.tiltV + (st.tiltT - st.tilt) * 0.06) * 0.8;
        st.tilt += st.tiltV;
        st.startle *= 0.95;
      }

      // 眨眼：约 170ms，间隔 2.2–5.6 秒随机，22% 概率紧接着再眨一次
      if (st.blinkAt < 0 && now >= st.nextBlink) {
        st.blinkAt = now;
        st.nextBlink = now + (Math.random() < 0.22 ? 280 : rand(2200, 5600));
      }
      let lid = 1;
      if (st.blinkAt >= 0) {
        const p = (now - st.blinkAt) / 170;
        if (p >= 1) st.blinkAt = -1;
        else lid = 1 - 0.93 * Math.sin(Math.PI * p);
      }

      const moving =
        scanningNow ||
        st.blinkAt >= 0 ||
        st.startle > 0.01 ||
        Math.abs(st.dilV) > 0.002 ||
        Math.abs(st.dilT - st.dil) > 0.002 ||
        Math.abs(st.tiltV) > 0.002 ||
        Math.abs(st.tiltT - st.tilt) > 0.01 ||
        st.p.some(
          (p) =>
            Math.abs(p.vx) > 0.005 ||
            Math.abs(p.vy) > 0.005 ||
            Math.abs(p.tx - p.x) > 0.01 ||
            Math.abs(p.ty - p.y) > 0.01,
        );
      // 完全静止后只补画最后一帧，之后不再碰 DOM
      if (!moving && settledDrawn) return;
      settledDrawn = !moving;

      const avgX = (st.p[0].x + st.p[1].x) / 2;
      const avgY = (st.p[0].y + st.p[1].y) / 2;
      head.setAttribute(
        'transform',
        `translate(${f(avgX * 0.35)} ${f(avgY * 0.35)}) rotate(${f(st.tilt)} ${HEAD_C.x} ${HEAD_C.y})`,
      );
      nose.setAttribute('transform', `translate(${f(avgX * 0.3)} ${f(avgY * 0.3)})`);

      const eyeSx = 1 + st.startle * 0.08;
      const eyeSy = lid * (1 + st.startle * 0.12);
      eyes.forEach((g, i) => {
        const c = EYE_C[i];
        const p = st.p[i];
        g.setAttribute(
          'transform',
          `translate(${f(c.x + p.x * 0.2)} ${f(c.y + p.y * 0.2)}) scale(${f(eyeSx)} ${f(eyeSy)}) translate(${-c.x} ${-c.y})`,
        );
      });

      const psx = clamp(st.dil, 0.6, 1.7);
      const psy = 1 + (st.dil - 1) * 0.25;
      pupils.forEach((el, i) => {
        const c = PUPIL_C[i];
        const p = st.p[i];
        el.setAttribute(
          'transform',
          `translate(${f(c.x + p.x)} ${f(c.y + p.y)}) scale(${f(psx)} ${f(psy)}) translate(${-c.x} ${-c.y})`,
        );
      });
    };
    raf = requestAnimationFrame(loop);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerdown', onDown);
    };
  }, []);

  return (
    <svg ref={ref} className={className ? `face ${className}` : 'face'} viewBox="140 236 232 116" aria-hidden="true">
      <defs>
        {EYE_POINTS.map((pts, i) => (
          <clipPath key={i} id={`lynx-eye-${uid}-${i}`}>
            <polygon points={pts} />
          </clipPath>
        ))}
      </defs>
      <g data-head>
        {EYE_POINTS.map((pts, i) => (
          <g key={i} data-eye>
            <polygon points={pts} fill="#00C2FF" />
            {/* 瞳孔裁在眼眶里，滑到边上会被眼皮盖住，不会越界 */}
            <g clipPath={`url(#lynx-eye-${uid}-${i})`}>
              <ellipse data-pupil cx={PUPIL_C[i].x} cy={PUPIL_C[i].y} rx="7" ry="13" fill="#0B1F4D" />
            </g>
            <polygon points={pts} fill="none" stroke="#0B1F4D" strokeWidth="4" strokeLinejoin="round" />
          </g>
        ))}
        <polygon data-nose points="240,318 272,318 256,338" fill="#0B1F4D" stroke="#0B1F4D" strokeWidth="10" strokeLinejoin="round" />
      </g>
    </svg>
  );
}
