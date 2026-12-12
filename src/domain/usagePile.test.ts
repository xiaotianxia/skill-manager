import { describe, expect, it } from 'vitest';
import type { Kind } from './kinds';
import type { SkillView } from './model';
import { buildUsagePile, MAX_PINNED, MAX_STONES } from './usagePile';

const NOW = Date.parse('2026-12-03T12:00:00Z');
const DAY = 86_400_000;

function skill(i: number, o: { source?: string; daysAgo?: number[]; risk?: boolean } = {}): SkillView {
  const history = (o.daysAgo ?? []).map((d) => ({ at: new Date(NOW - d * DAY).toISOString(), project: 'p', entrypoint: 'e' }));
  return {
    id: `s${i}`,
    name: `skill-${i}`,
    description: '',
    status: 'ok',
    kinds: o.risk ? (['sec'] as Kind[]) : [],
    files: 1,
    version: null,
    source: o.source ?? 'a',
    origin: {},
    usage: history.length ? { count: history.length, last_at: history[0]?.at ?? null, history } : null,
    installCount: 1,
    also: [],
  };
}

const many = (n: number, f: (i: number) => Parameters<typeof skill>[1]) =>
  Array.from({ length: n }, (_, i) => skill(i, f(i)));

describe('buildUsagePile', () => {
  it('不超过 60 个：每个 skill 一块石头', () => {
    const p = buildUsagePile(many(24, (i) => ({ daysAgo: i < 5 ? [1, 2] : [] })), [], NOW);
    expect(p.stones).toHaveLength(24);
    expect(p.total).toBe(24);
    expect(p.usedN).toBe(5);
    expect(p.stones[0]?.n).toBe(2);
    expect(p.stones[0]?.last).toBe(NOW - 1 * DAY);
  });

  it('窗口外的调用不算；只有 last_at 在窗口内算 1 次', () => {
    const old = skill(0, { daysAgo: [45] });
    const onlyLast: SkillView = { ...skill(1), usage: { count: 9, last_at: new Date(NOW - 3 * DAY).toISOString(), history: [] } };
    const p = buildUsagePile([old, onlyLast], [], NOW);
    expect(p.stones.map((s) => s.n)).toEqual([0, 1]);
  });

  it('超过 60 个：只取 60 块，指定的和有风险的一定在，总数不丢', () => {
    const skills = many(150, (i) => ({ source: `src${i % 3}`, daysAgo: i < 100 ? [1] : [], risk: i % 25 === 0 }));
    const p = buildUsagePile(skills, ['s149', 's148'], NOW);
    const ids = new Set(p.stones.map((s) => s.id));
    expect(p.stones).toHaveLength(MAX_STONES);
    expect(ids.size).toBe(MAX_STONES);
    expect(ids.has('s149') && ids.has('s148')).toBe(true);
    for (let i = 0; i < 150; i += 25) expect(ids.has(`s${i}`)).toBe(true);
    expect(p.total).toBe(150);
    expect(p.usedN).toBe(100);
    expect(p.riskN).toBe(6);
  });

  it('在用的多时也给没触发的留位置', () => {
    const p = buildUsagePile(many(200, (i) => ({ daysAgo: i < 150 ? [1] : [] })), [], NOW);
    expect(p.stones.filter((s) => s.n === 0).length).toBeGreaterThanOrEqual(10);
    expect(p.stones.filter((s) => s.n > 0).length).toBeGreaterThanOrEqual(40);
  });

  it('指定的 skill 太多时有上限，不会把石堆占满', () => {
    const skills = many(100, (i) => ({ daysAgo: i < 80 ? [1] : [] }));
    const pins = Array.from({ length: 40 }, (_, i) => `s${99 - i}`);
    const p = buildUsagePile(skills, pins, NOW);
    const pinnedIn = pins.filter((id) => p.stones.some((s) => s.id === id));
    expect(p.stones).toHaveLength(MAX_STONES);
    expect(pinnedIn.length).toBeGreaterThanOrEqual(MAX_PINNED);
    expect(pinnedIn.length).toBeLessThan(40);
  });

  it('空列表不报错', () => {
    expect(buildUsagePile([], [], NOW)).toEqual({ stones: [], total: 0, usedN: 0, olderN: 0, noRecN: 0, riskN: 0 });
  });

  it('三态计数：在用 / 更早用过 / 没有调用记录，加起来等于总数', () => {
    // 2 个 30 天内触发、1 个只有 45 天前的记录（更早用过）、2 个完全没有记录
    const p = buildUsagePile(
      [skill(0, { daysAgo: [1] }), skill(1, { daysAgo: [2, 3] }), skill(2, { daysAgo: [45] }), skill(3), skill(4)],
      [],
      NOW,
    );
    expect(p.usedN).toBe(2);
    expect(p.olderN).toBe(1);
    expect(p.noRecN).toBe(2);
    expect(p.usedN + p.olderN + p.noRecN).toBe(p.total);
    // 石头也带上 hasRec：更早用过的描边，没记录的不描
    expect(p.stones.find((s) => s.id === 's2')?.hasRec).toBe(true);
    expect(p.stones.find((s) => s.id === 's3')?.hasRec).toBe(false);
  });
});
