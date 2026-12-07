import { describe, expect, it } from 'vitest';
import { brickPath, hashSeed, layoutPile, type PileInput } from './rockpile';

const make = (n: number): PileInput[] =>
  Array.from({ length: n }, (_, i) => ({
    key: `k${i}`,
    r: 12 + ((i * 7) % 5) * 5,
    seed: hashSeed(`k${i}`),
    jag: 0.4,
    ring: i % 9 === 0,
  }));

type P = [number, number];
const points = (d: string): P[] => [...d.matchAll(/[ML](-?[\d.]+) (-?[\d.]+)/g)].map((m) => [Number(m[1]), Number(m[2])] as P);
const ccw = (a: P, b: P, c: P) => (c[1] - a[1]) * (b[0] - a[0]) - (b[1] - a[1]) * (c[0] - a[0]);
const cross = (a: P, b: P, c: P, d: P) => ccw(a, c, d) * ccw(b, c, d) < 0 && ccw(a, b, c) * ccw(a, b, d) < 0;
function inside(pt: P, poly: P[]): boolean {
  let o = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const a = poly[i] as P;
    const b = poly[j] as P;
    if (a[1] > pt[1] !== b[1] > pt[1] && pt[0] < ((b[0] - a[0]) * (pt[1] - a[1])) / (b[1] - a[1]) + a[0]) o = !o;
  }
  return o;
}
function overlap(a: P[], b: P[]): boolean {
  for (let i = 0; i < a.length; i++) {
    for (let j = 0; j < b.length; j++) {
      if (cross(a[i] as P, a[(i + 1) % a.length] as P, b[j] as P, b[(j + 1) % b.length] as P)) return true;
    }
  }
  return a.some((p) => inside(p, b)) || b.some((p) => inside(p, a));
}

describe('layoutPile', () => {
  it('每块石头都放下，且都在宽度之内', () => {
    const pile = layoutPile(make(30), 480);
    expect(pile.shapes).toHaveLength(30);
    expect(new Set(pile.shapes.map((s) => s.key)).size).toBe(30);
    for (const s of pile.shapes) {
      expect(s.box.x0).toBeGreaterThanOrEqual(-1);
      expect(s.box.x1).toBeLessThanOrEqual(481);
    }
  });

  it('相同输入得到相同结果', () => {
    const a = layoutPile(make(20), 480);
    const b = layoutPile(make(20), 480);
    expect(a.shapes.map((s) => s.d)).toEqual(b.shapes.map((s) => s.d));
    expect(a.top).toBe(b.top);
  });

  it('每块石头都是四到八边形，各种边数都有', () => {
    const pile = layoutPile(make(60), 480);
    const counts = pile.shapes.map((s) => points(s.d).length);
    expect(counts.every((n) => n >= 4 && n <= 8)).toBe(true);
    for (const n of [4, 5, 6, 7, 8]) expect(counts.includes(n), `${n} 边形`).toBe(true);
  });

  it('石头之间不重叠（60 块）', () => {
    const pile = layoutPile(make(60), 480);
    const polys = pile.shapes.map((s) => points(s.d));
    for (let i = 0; i < polys.length; i++) {
      for (let j = i + 1; j < polys.length; j++) {
        const a = pile.shapes[i]?.box;
        const b = pile.shapes[j]?.box;
        if (!a || !b || a.x1 < b.x0 || b.x1 < a.x0 || a.y1 < b.y0 || b.y1 < a.y0) continue;
        expect(overlap(polys[i] as P[], polys[j] as P[]), `${pile.shapes[i]?.key} × ${pile.shapes[j]?.key}`).toBe(false);
      }
    }
  });

  it('只有带红环的石头才有 ringD', () => {
    const pile = layoutPile(make(10), 480);
    for (const s of pile.shapes) {
      const i = Number(s.key.slice(1));
      expect(s.ringD === null).toBe(i % 9 !== 0);
    }
  });

  it('堆得紧凑：60 块的高度不超过宽度的两倍', () => {
    const pile = layoutPile(make(60), 480);
    expect(pile.height).toBeGreaterThan(0);
    expect(pile.height).toBeLessThan(480 * 2);
  });

  it('brickPath：4～8 边，相同输入形状不变，不同 seed 形状不同', () => {
    const counts = new Set<number>();
    for (let i = 0; i < 60; i++) {
      const n = points(brickPath(0, 0, 14, hashSeed(`b${i}`))).length;
      expect(n).toBeGreaterThanOrEqual(4);
      expect(n).toBeLessThanOrEqual(8);
      counts.add(n);
    }
    expect(counts.size).toBeGreaterThanOrEqual(4);
    expect(brickPath(5, 5, 14, 7)).toBe(brickPath(5, 5, 14, 7));
    expect(brickPath(5, 5, 14, 7)).not.toBe(brickPath(5, 5, 14, 8));
  });

  it('空输入不报错', () => {
    expect(layoutPile([], 480)).toEqual({ shapes: [], width: 480, top: 0, height: 0 });
  });
});
