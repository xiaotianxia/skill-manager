import { describe, expect, it } from 'vitest';
import type { HealthSnapshot, ScanResult } from '../api/types';
import { buildTrend, scoreSigs, sigsOfScan, type Sig } from './health';

describe('scoreSigs', () => {
  it('分数和扣分构成：各项相加等于 100 减分数，不在 6 类里的规则不扣分', () => {
    const sigs: Sig[] = [
      [[['security-risk', 'critical']], 3],
      [[['duplicate-description', 'info'], ['missing-version', 'warn']], 5],
      [[['sibling-overlap', 'info']], 2],
    ];
    const b = scoreSigs(sigs, 20);
    expect(b.health).toBe(75);
    expect(b.deductions).toEqual([
      { kind: 'sec', points: 15, skills: 3 },
      { kind: 'unk', points: 10, skills: 5 },
    ]);
  });

  it('同样严重时归到靠前的类别；没有 skill 记 100', () => {
    const b = scoreSigs([[[['duplicate-description', 'warn'], ['vague-description', 'warn']], 1]], 1);
    expect(b.health).toBe(60);
    expect(b.deductions[0].kind).toBe('weak');
    expect(scoreSigs([], 0).health).toBe(100);
  });

  it('四舍五入的差补到最大一项', () => {
    const b = scoreSigs([[[['security-risk', 'warn']], 1], [[['outdated', 'warn']], 1], [[['broken-symlink', 'warn']], 1]], 7);
    expect(b.deductions.reduce((s, d) => s + d.points, 0)).toBe(100 - b.health);
  });
});

describe('sigsOfScan', () => {
  it('按问题组合归组，忽略不在扫描结果里的 skill', () => {
    const scan = {
      total: 3,
      issue_count: 2,
      issues: [
        { rule: 'security-risk', severity: 'critical', message: '', skills: [], skill_ids: ['a', 'b'] },
        { rule: 'missing-version', severity: 'warn', message: '', skills: [], skill_ids: ['b', 'ghost'] },
      ],
      skills: [{ id: 'a' }, { id: 'b' }, { id: 'c' }],
    } as unknown as ScanResult;
    const sigs = sigsOfScan(scan);
    expect(sigs).toHaveLength(2);
    expect(sigs.reduce((s, [, n]) => s + n, 0)).toBe(2);
    expect(scoreSigs(sigs, 3).health).toBe(Math.round((100 * (1 + 0 + 0)) / 3));
  });
});

describe('buildTrend', () => {
  const now = new Date(2026, 11, 8, 15);
  const at = (d: number, h = 10) => new Date(2026, 11, d, h).toISOString();
  const snap = (when: string, sigs: Sig[], reason: HealthSnapshot['reason'] = 'scan', rules = 'r1'): HealthSnapshot => ({
    at: when, reason, rules, total: 10, sigs,
  });
  const crit = (n: number): Sig[] => [[[['security-risk', 'critical']], n]];

  it('每条记录一个点，带治理事件和规则更新；环比基准是今天之前最后一次', () => {
    const t = buildTrend([snap(at(1), []), snap(at(5), crit(1)), snap(at(7), [], 'fix'), snap(at(8), crit(2), 'scan', 'r2')], now)!;
    expect(t.points.map((p) => [p.day, p.score])).toEqual([
      ['2026-12-01', 100],
      ['2026-12-05', 90],
      ['2026-12-07', 100],
      ['2026-12-08', 80],
    ]);
    expect(t.points[2].events).toEqual(['fix']);
    expect(t.points[3].rule).toBe(true);
    expect(t.prev?.day).toBe('2026-12-07');
    expect(t.prev?.breakdown.health).toBe(100);
    expect(t.ruleChanged).toBe(true);
  });

  it('30 天前的记录不进趋势，但可以当环比基准；没有历史返回 null', () => {
    const old = new Date(2026, 10, 1, 9).toISOString();
    const t = buildTrend([snap(old, crit(1)), snap(at(8), [])], now)!;
    expect(t.points).toHaveLength(1);
    expect(t.prev?.breakdown.health).toBe(90);
    expect(t.ruleChanged).toBe(false);
    expect(buildTrend(undefined, now)).toBeNull();
    expect(buildTrend([], now)).toBeNull();
  });

  it('按次数：同一天的多次记录各算一个点，只留最近 20 次，并统计治理次数', () => {
    const list = Array.from({ length: 22 }, (_, i) =>
      snap(new Date(2026, 11, 8, 8, i).toISOString(), crit(i % 3), i % 4 === 0 ? 'fix' : 'scan'),
    );
    const t = buildTrend(list, now)!;
    expect(t.points).toHaveLength(20);
    expect(t.points[0].at).toBe(list[2].at);
    expect(t.points[19].at).toBe(list[21].at);
    expect(t.govCount).toBe(6);
    expect(t.points.filter((p) => p.events.length).map((p) => p.at)).toEqual([4, 8, 12, 16, 20].map((i) => list[i].at));
  });

  it('今天有治理动作：和最近一次治理之前的那条记录比，之后的普通扫描不改基准', () => {
    const t = buildTrend(
      [snap(at(7), crit(3)), snap(at(8, 9), crit(2)), snap(at(8, 11), crit(1), 'fix'), snap(at(8, 13), crit(1))],
      now,
    )!;
    expect(t.prev?.basis).toBe('gov');
    expect(t.prev?.at).toBe(at(8, 9));
    expect(t.prev?.breakdown.health).toBe(80);
  });

  it('今天第一条就是治理：和它之前那条（昨天）比；今天没有治理还是和昨天比', () => {
    const g = buildTrend([snap(at(7), crit(3)), snap(at(8, 11), crit(1), 'hub')], now)!;
    expect(g.prev?.basis).toBe('gov');
    expect(g.prev?.day).toBe('2026-12-07');
    const d = buildTrend([snap(at(7), crit(3)), snap(at(8, 9), crit(2)), snap(at(8, 11), crit(1))], now)!;
    expect(d.prev?.basis).toBe('day');
    expect(d.prev?.day).toBe('2026-12-07');
  });
});
