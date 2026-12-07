/**
 * 石堆布局：给一组大小不一的不规则多边形石块（四到八边形都有），按重力往下堆，彼此咬合、缝隙约 1～2px。
 * 纯函数，不碰 DOM、不依赖 canvas，相同输入永远得到相同结果。
 *
 * 做法：每块石头先随机转几个角度，各自栅格化成占位格；在二维占位栅格上找一个
 * 「不重叠、接触最多、位置最低」的落点，所以小石头能嵌进大石头之间的凹处。
 */

export interface PileInput {
  key: string;
  /** 大致半径（px） */
  r: number;
  seed: number;
  /** 顶点半径的随机程度：0 是规整，越大越歪 */
  jag: number;
  /** 外面再套一圈（安全风险红环）：布局时给红环留出空间 */
  ring?: boolean;
}

export interface PlacedShape {
  key: string;
  /** 落下的先后：大的先落，动画延迟按它排 */
  order: number;
  x: number;
  y: number;
  d: string;
  ringD: string | null;
  box: { x0: number; y0: number; x1: number; y1: number };
}

export interface Pile {
  shapes: PlacedShape[];
  width: number;
  /** 堆的上沿，作 viewBox 的 y 起点 */
  top: number;
  height: number;
}

const CELL = 2;
const GAP = 1;
const FLOOR = 1000;
const TAU = Math.PI * 2;
/** 评分：越低越好。高度项、居中项、接触项的权重 */
const HA = 0.5;
const DX = 0.2;
const CW = 0.3;
const NROT = 8;
const STRIDE = 3;
const MIN_CONTACT = 3;
const REFINE = 3;

type Pt = [number, number];

interface Mask {
  S: number;
  cells: Uint8Array;
  /** 用来判重叠的格子：边缘 + 稀疏的内部，省得逐格比 */
  body: Int16Array;
  /** 紧贴石头外沿的一圈格子：落在已有石头/地面上就算一次接触 */
  ring: Int16Array;
}

export function hashSeed(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function rng(seed: number): () => number {
  let a = seed | 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * 不规则石头：随机取 4～8 个顶点，角度间隔和半径都带随机，再整体随机旋转。
 * 顶点按角度递增排列、且每个角度间隔都小于 180°，所以一定是包含原点的简单多边形。
 */
function shape(r: number, seed: number, rot: number, jag: number): Pt[] {
  const R = rng(seed);
  // 4～8 个顶点，边数少的多一些
  const u = R();
  const n = u < 0.24 ? 4 : u < 0.5 ? 5 : u < 0.72 ? 6 : u < 0.88 ? 7 : 8;
  const asp = 0.78 + R() * 0.44;
  const off = R() * TAU;
  // 顶点越多，半径起伏要收一点，免得边一多就变成尖刺星形
  const jg = n <= 5 ? jag : jag * (n === 6 ? 0.7 : 0.5);
  const c = Math.cos(rot);
  const s = Math.sin(rot);
  const p: Pt[] = [];
  for (let i = 0; i < n; i++) {
    const a = off + ((i + (R() - 0.5) * 0.6) / n) * TAU;
    const k = r * (1 - jg * R());
    const x = Math.cos(a) * k * asp;
    const y = (Math.sin(a) * k) / asp;
    p.push([x * c - y * s, x * s + y * c]);
  }
  return p;
}

function verts(p: Pt[], cx: number, cy: number, sc: number): Pt[] {
  return p.map((q): Pt => [cx + q[0] * sc, cy + q[1] * sc]);
}

const f1 = (v: number): string => v.toFixed(1);

function toPath(v: Pt[]): string {
  const first = v[0] as Pt;
  let d = `M${f1(first[0])} ${f1(first[1])}`;
  for (let i = 1; i < v.length; i++) {
    const q = v[i] as Pt;
    d += `L${f1(q[0])} ${f1(q[1])}`;
  }
  return `${d}Z`;
}

/** 多边形 → 占位格（扫描线填充，顶点稍向外胀 GAP/2，作为石头间的最小缝隙） */
function raster(p: Pt[], sc: number): Mask {
  let m = 0;
  for (const q of p) m = Math.max(m, Math.abs(q[0]), Math.abs(q[1]));
  const S = Math.ceil(((m * sc + GAP + 3) * 2) / CELL) + 2;
  const half = (S * CELL) / 2;
  const poly: Pt[] = p.map((q): Pt => [(q[0] * sc + half) / CELL, (q[1] * sc + half) / CELL]);
  // 保守栅格化：格中心在多边形内，或离多边形不超过半个格对角线，就整格算占用。
  // 这样多边形上的任何一点都落在占用格里，两块石头的占位格不相交，石头就一定不会重叠。
  const reach = Math.SQRT1_2 + 1e-6;
  const reach2 = reach * reach;
  const cells = new Uint8Array(S * S);
  for (let y = 0; y < S; y++) {
    for (let c = 0; c < S; c++) {
      const cx = c + 0.5;
      const cy = y + 0.5;
      let inside = false;
      let near = false;
      for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
        const a = poly[i] as Pt;
        const b = poly[j] as Pt;
        if (a[1] > cy !== b[1] > cy && cx < ((b[0] - a[0]) * (cy - a[1])) / (b[1] - a[1]) + a[0]) inside = !inside;
        const dx = b[0] - a[0];
        const dy = b[1] - a[1];
        const len2 = dx * dx + dy * dy || 1;
        const u = Math.max(0, Math.min(1, ((cx - a[0]) * dx + (cy - a[1]) * dy) / len2));
        const ex = a[0] + u * dx - cx;
        const ey = a[1] + u * dy - cy;
        if (ex * ex + ey * ey <= reach2) near = true;
      }
      if (inside || near) cells[y * S + c] = 1;
    }
  }
  const body: number[] = [];
  const ring: number[] = [];
  for (let y = 0; y < S; y++) {
    for (let c = 0; c < S; c++) {
      const k = y * S + c;
      const left = c > 0 && cells[k - 1] === 1;
      const right = c < S - 1 && cells[k + 1] === 1;
      const up = y > 0 && cells[k - S] === 1;
      const down = y < S - 1 && cells[k + S] === 1;
      if (cells[k] === 1) {
        if (!(left && right && up && down) || (c + y) % 3 === 0) body.push(c, y);
      } else if (left || right || up || down) {
        ring.push(c, y);
      }
    }
  }
  return { S, cells, body: Int16Array.from(body), ring: Int16Array.from(ring) };
}

interface Cand {
  p: Pt[];
  m: Mask;
  px: number;
  py: number;
  s: number;
}

/** 单块石头的轮廓（SVG path）：4～8 边随机，由 seed 决定，相同输入形状不变；用于图谱里代替圆点。r 是大致半径 */
export function brickPath(cx: number, cy: number, r: number, seed: number): string {
  const R = rng(Math.imul(seed, 31) + 11);
  return toPath(verts(shape(r * 1.15, seed, R() * TAU, 0.3), cx, cy, 1));
}

export function layoutPile(inputs: PileInput[], width: number): Pile {
  const NC = Math.round(width / CELL);
  const NR = Math.round(FLOOR / CELL);
  const G = new Uint8Array(NC * NR);
  let pileTop = NR;
  // 单块最宽约 2.5 r，别让它比整个画布还宽
  const maxR = (width - 12) / 2.6;
  const sorted = [...inputs].sort((a, b) => b.r - a.r || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  const shapes: PlacedShape[] = [];

  sorted.forEach((it, order) => {
    const r = Math.min(it.r, maxR);
    const R = rng(Math.imul(it.seed, 31) + 7);
    const sc = it.ring ? 1 + 5 / r : 1;

    /** 返回接触数；与已有石头重叠或出界返回 -1 */
    const contact = (m: Mask, px: number, py: number): number => {
      const b = m.body;
      for (let i = 0; i < b.length; i += 2) {
        const c = px + (b[i] as number);
        const y = py + (b[i + 1] as number);
        if (c < 0 || c >= NC || y >= NR) return -1;
        if (y >= 0 && G[y * NC + c] === 1) return -1;
      }
      const q = m.ring;
      let ct = 0;
      for (let i = 0; i < q.length; i += 2) {
        const c = px + (q[i] as number);
        const y = py + (q[i + 1] as number);
        if (y >= NR || (c >= 0 && c < NC && y >= 0 && G[y * NC + c] === 1)) ct++;
      }
      return ct;
    };
    const score = (m: Mask, px: number, py: number, ct: number): number =>
      -CW * ct + HA * (NR - (py + m.S * 0.85)) + DX * Math.abs(px + m.S / 2 - NC / 2);

    const cands: { p: Pt[]; m: Mask }[] = [];
    for (let t = 0; t < NROT; t++) {
      const p = shape(r, it.seed, R() * TAU, it.jag);
      cands.push({ p, m: raster(p, sc) });
    }

    let best: Cand | null = null;
    const search = (minContact: number) => {
      for (const c of cands) {
        const m = c.m;
        const y1 = NR - m.S + 4;
        const y0 = Math.max(-m.S, pileTop - m.S - 2);
        for (let py = y1; py >= y0; py -= py > NR - m.S - 5 ? 1 : STRIDE) {
          for (let px = -3; px <= NC - m.S + 3; px += STRIDE) {
            const ct = contact(m, px, py);
            if (ct < 0 || ct < minContact) continue;
            const s = score(m, px, py, ct);
            if (!best || s < best.s) best = { p: c.p, m, px, py, s };
          }
        }
      }
    };
    search(MIN_CONTACT);
    if (!best) search(0);

    let chosen: Cand;
    if (best) {
      chosen = best;
      // 在落点附近再爬几步，找接触更多、位置更低的格子
      for (let i = 0; i < REFINE; i++) {
        let bs = chosen.s;
        let bx = chosen.px;
        let by = chosen.py;
        for (let dy = -3; dy <= 3; dy++) {
          for (let dx = -3; dx <= 3; dx++) {
            const ct = contact(chosen.m, chosen.px + dx, chosen.py + dy);
            if (ct < 0) continue;
            const s = score(chosen.m, chosen.px + dx, chosen.py + dy, ct);
            if (s < bs - 1e-9) {
              bs = s;
              bx = chosen.px + dx;
              by = chosen.py + dy;
            }
          }
        }
        if (bx === chosen.px && by === chosen.py) break;
        chosen = { ...chosen, px: bx, py: by, s: bs };
      }
    } else {
      // 实在没有合法落点（画布被占满）：放在堆顶正中，宁可叠一点也不丢石头
      const c = cands[0] as { p: Pt[]; m: Mask };
      chosen = { p: c.p, m: c.m, px: Math.round((NC - c.m.S) / 2), py: Math.max(-c.m.S, pileTop - c.m.S), s: 0 };
    }

    const { m, p, px, py } = chosen;
    for (let yy = 0; yy < m.S; yy++) {
      for (let c = 0; c < m.S; c++) {
        if (m.cells[yy * m.S + c] !== 1) continue;
        const y = py + yy;
        const x = px + c;
        if (y >= 0 && y < NR && x >= 0 && x < NC) {
          G[y * NC + x] = 1;
          if (y < pileTop) pileTop = y;
        }
      }
    }

    const x = (px + m.S / 2) * CELL;
    const y = (py + m.S / 2) * CELL;
    let mnx = Infinity;
    let mxx = -Infinity;
    let mny = Infinity;
    let mxy = -Infinity;
    for (const q of p) {
      mnx = Math.min(mnx, q[0]);
      mxx = Math.max(mxx, q[0]);
      mny = Math.min(mny, q[1]);
      mxy = Math.max(mxy, q[1]);
    }
    shapes.push({
      key: it.key,
      order,
      x,
      y,
      d: toPath(verts(p, x, y, 1)),
      ringD: it.ring ? toPath(verts(p, x, y, sc)) : null,
      box: { x0: x + mnx * sc, y0: y + mny * sc, x1: x + mxx * sc, y1: y + mxy * sc },
    });
  });

  if (shapes.length === 0) return { shapes, width, top: 0, height: 0 };
  const top = Math.min(...shapes.map((s) => s.box.y0)) - 6;
  const bottom = Math.max(...shapes.map((s) => s.box.y1)) + 4;
  return { shapes, width, top, height: bottom - top };
}
