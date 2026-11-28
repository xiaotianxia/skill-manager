import { describe, expect, it } from 'vitest';
import type { PlanItem, WizardPlan } from './plans';
import { fixIds, initialChoices, isSkip, tally } from './wizard';

const item = (over: Partial<PlanItem>): PlanItem => ({
  skillId: 'a',
  name: 'a',
  evidence: '',
  diff: [],
  defaultChoice: 0,
  fixable: false,
  locked: false,
  ...over,
});

const plan = (items: PlanItem[]): WizardPlan => ({ kind: 'unk', items, writable: items.some((i) => i.fixable) });

describe('wizard logic', () => {
  it('默认选择取自方案', () => {
    const p = plan([item({ defaultChoice: 0 }), item({ defaultChoice: 1, locked: true })]);
    expect(initialChoices(p)).toEqual([0, 1]);
  });

  it('最后一个动作是跳过', () => {
    expect(isSkip(1, 2)).toBe(true);
    expect(isSkip(0, 2)).toBe(false);
    expect(isSkip(2, 3)).toBe(true);
  });

  it('统计改动和跳过', () => {
    expect(tally([0, 1, 1, 0], 2)).toEqual({ changes: 2, skips: 2 });
    expect(tally([], 2)).toEqual({ changes: 0, skips: 0 });
  });

  it('只提交可写入且选了写入动作的项', () => {
    const p = plan([
      item({ skillId: 'x', fixable: true }),
      item({ skillId: 'y', fixable: true }),
      item({ skillId: 'z', fixable: false, locked: true, defaultChoice: 1 }),
    ]);
    expect(fixIds(p, [0, 1, 1])).toEqual(['x']);
    expect(fixIds(p, [0, 0, 0])).toEqual(['x', 'y']);
  });

  it('被锁定的项即使选了写入也不提交', () => {
    const p = plan([item({ skillId: 'z', fixable: true, locked: true })]);
    expect(fixIds(p, [0])).toEqual([]);
  });
});
