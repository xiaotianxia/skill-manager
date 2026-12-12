import { describe, expect, it } from 'vitest';
import type { ScanIssue, ScanSkill } from '../api/types';
import { buildPlans } from './plans';
import { fixIds, fixRules, initialChoices } from './wizard';

const skill = (id: string): ScanSkill => ({
  id,
  name: id,
  path: `/skills/${id}`,
  source: 'test',
  description: '',
  version: null,
  file_count: 1,
});

const issue = (rule: string, id: string): ScanIssue => ({
  rule,
  severity: 'warn',
  message: rule,
  skills: [id],
  skill_ids: [id],
  data: { chain: ['/mid/x', '/real/x'], target: '/real/x' },
});

describe('软链方案', () => {
  it('只有软链类方案才带 rules，其他方案不带（引擎只补 version）', () => {
    expect(fixRules('brk')).toEqual(['broken-symlink', 'double-hop-symlink']);
    expect(fixRules('weak')).toBeUndefined();
    expect(fixRules('sec')).toBeUndefined();
  });

  it('双跳默认选「修复」，断链默认选「跳过」，两者都可写', () => {
    const plan = buildPlans(
      [issue('double-hop-symlink', 'a'), issue('broken-symlink', 'b')],
      [skill('a'), skill('b')],
    ).brk!;
    expect(plan.writable).toBe(true);
    expect(plan.items.every((i) => i.fixable)).toBe(true);
    expect(initialChoices(plan)).toEqual([0, 1]);
    // 默认只提交双跳，断链要用户主动选「移除」才会提交
    expect(fixIds(plan, initialChoices(plan))).toEqual(['a']);
  });
});
