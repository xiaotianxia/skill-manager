import { describe, expect, it } from 'vitest';
import type { PlanItem, WizardPlan } from './plans';
import { summarize } from './wizard';

const item = (over: Partial<PlanItem>): PlanItem => ({
  skillId: 'a',
  name: 'a',
  evidence: '',
  diff: [],
  defaultChoice: 0,
  fixable: true,
  locked: false,
  ...over,
});

const five = ['a', 'b', 'c', 'd', 'e'];

describe('summarize：按项计数', () => {
  it('同名 5 份保留一份算 1 项，跳过数不会变成负数', () => {
    const p: WizardPlan = { kind: 'name', writable: true, items: [item({ defaultChoice: 1, group: { ids: five, names: five, rec: 0 } })] };
    expect(summarize(p, [0], [0], new Set())).toEqual({ changes: 1, skips: 0, disables: 4, changed: [true] });
    expect(summarize(p, [1], [0], new Set())).toEqual({ changes: 0, skips: 1, disables: 0, changed: [false] });
  });

  it('标为「不是问题」的项算改动；锁定、跳过的不算', () => {
    const p: WizardPlan = {
      kind: 'weak',
      writable: true,
      items: [item({ skillId: 'x' }), item({ skillId: 'y', locked: true }), item({ skillId: 'z' })],
    };
    expect(summarize(p, [1, 0, 1], undefined, new Set([2]))).toMatchObject({ changes: 1, skips: 2, changed: [false, false, true] });
  });

  it('夹带行为：删除被禁用的项选了删除也不算改动；信任算', () => {
    const p: WizardPlan = {
      kind: 'hid',
      writable: true,
      items: [item({ skillId: 'x', disabled: [1] }), item({ skillId: 'y' })],
    };
    expect(summarize(p, [1, 2], undefined, new Set()).changed).toEqual([false, true]);
  });
});
