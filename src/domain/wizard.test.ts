import { describe, expect, it } from 'vitest';
import type { PlanItem, WizardPlan } from './plans';
import { actionLabels, fixIds, hasConflict, initialChoices, isSkip, tally } from './wizard';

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

const plan = (items: PlanItem[]): WizardPlan => ({ kind: 'weak', items, writable: items.some((i) => i.fixable) });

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

describe('重复组：选保留其一', () => {
  const dup = (a: string, b: string, over: Partial<PlanItem> = {}) =>
    item({ skillId: a, fixable: true, defaultChoice: 2, pair: { ids: [a, b], names: [a, b] }, ...over });

  it('保留前者提交后者，保留后者提交前者，都保留不提交', () => {
    const p = plan([dup('a', 'b'), dup('c', 'd'), dup('e', 'f')]);
    expect(fixIds(p, [0, 1, 2])).toEqual(['b', 'c']);
  });

  it('默认选「都保留」，什么都不提交', () => {
    const p = plan([dup('a', 'b')]);
    expect(fixIds(p, initialChoices(p))).toEqual([]);
  });

  it('同套件相似（锁定）的项不提交', () => {
    const p = plan([dup('a', 'b', { locked: true, fixable: false })]);
    expect(fixIds(p, [0])).toEqual([]);
  });

  it('同一个 skill 一处保留、一处停用算矛盾', () => {
    const p = plan([dup('a', 'b'), dup('b', 'c')]);
    expect(hasConflict(p, [0, 0])).toBe(true); // 第一组保留 b? 不：保留 a 停用 b；第二组保留 b 停用 c → b 又被保留
    expect(hasConflict(p, [0, 1])).toBe(false);
    expect(hasConflict(p, [2, 2])).toBe(false);
  });

  it('动作文案换成具体名字，最后一项不变', () => {
    const labels = actionLabels(dup('a', 'b'), ['x', 'y', '都保留'], (n) => `保留 ${n}`);
    expect(labels).toEqual(['保留 a', '保留 b', '都保留']);
  });
});

describe('同名组：N 份选保留一份', () => {
  const grp = (ids: string[], rec: number | null = null, over: Partial<PlanItem> = {}) =>
    item({ skillId: ids[0], fixable: true, defaultChoice: 1, group: { ids, names: ids, rec }, ...over });
  const named = (items: PlanItem[]): WizardPlan => ({ kind: 'name', items, writable: true });

  it('保留一份停用其余，都保留不提交', () => {
    const p = named([grp(['a', 'b', 'c']), grp(['d', 'e'])]);
    expect(fixIds(p, [0, 1], [1, 0])).toEqual(['a', 'c']);
  });

  it('没点选时按推荐保留', () => {
    const p = named([grp(['a', 'b', 'c'], 2)]);
    expect(fixIds(p, [0])).toEqual(['a', 'b']);
  });

  it('默认都保留，什么都不提交', () => {
    const p = named([grp(['a', 'b', 'c'])]);
    expect(fixIds(p, initialChoices(p))).toEqual([]);
  });

  it('一组停用、另一组保留同一个 skill 算矛盾', () => {
    const p = named([grp(['a', 'b', 'c']), grp(['b', 'd'])]);
    expect(hasConflict(p, [0, 0], [0, 0])).toBe(true);
    expect(hasConflict(p, [0, 0], [1, 0])).toBe(false);
  });

  it('确认页文案用保留的那份', () => {
    expect(actionLabels(grp(['a', 'b', 'c']), ['保留一份', '都保留'], (n) => `保留 ${n}`, 2)).toEqual(['保留 c', '都保留']);
  });
});
