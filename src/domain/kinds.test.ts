import { describe, expect, it } from 'vitest';
import type { ScanResult } from '../api/types';
import { buildModel } from './model';
import { fixIds, fixRules } from './wizard';

const scan: ScanResult = {
  total: 3,
  issue_count: 2,
  skills: [
    { id: 'a:tool', name: 'tool', path: '/a/tool', source: 'a', description: 'one', version: '1.0.0', file_count: 1 },
    { id: 'b:tool', name: 'tool', path: '/b/tool', source: 'b', description: 'two', version: '2.0.0', file_count: 1 },
    { id: 'c:bad', name: 'bad', path: '/c/bad', source: 'c', description: '', version: null, file_count: 1 },
  ],
  issues: [
    { rule: 'version-conflict', severity: 'critical', message: '版本冲突', skills: ['tool', 'tool'], skill_ids: ['a:tool', 'b:tool'] },
    { rule: 'invalid-frontmatter', severity: 'error', message: 'YAML 解析失败', skills: ['bad'], skill_ids: ['c:bad'] },
  ],
};

describe('同名冲突 / 无法解析两类', () => {
  const m = buildModel(scan);

  it('归进新类别，并计入总数', () => {
    expect(m.kinds.map((k) => [k.kind, k.count])).toEqual([
      ['fm', 1],
      ['name', 1],
    ]);
    expect(m.stats.findings).toBe(2);
    // 同名冲突是 critical，但属于可用性问题：标「需整理」，不算「有风险」
    expect(m.skills.find((s) => s.id === 'a:tool')?.status).toBe('warn');
    expect(m.stats.risky).toBe(0);
  });

  it('同名冲突是可选保留哪份的成对项，默认都保留', () => {
    const [item] = m.plans.name!.items;
    expect(item.group?.ids).toEqual(['a:tool', 'b:tool']);
    expect(item.group?.names[1]).toContain('v2.0.0');
    expect(item.defaultChoice).toBe(1);
    expect(fixIds(m.plans.name!, [0])).toEqual(['b:tool']);
    expect(fixRules('name')).toEqual(['same-name', 'version-conflict']);
  });

  it('无法解析只能手动修，不提交给引擎', () => {
    const [item] = m.plans.fm!.items;
    expect(item.locked).toBe(true);
    expect(m.plans.fm!.writable).toBe(false);
  });
});
