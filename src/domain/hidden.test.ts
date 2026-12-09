import { describe, expect, it } from 'vitest';
import type { ScanIssue, ScanSkill } from '../api/types';
import { RULE_KIND } from './kinds';
import { buildPlans } from './plans';
import { fixIds, fixRules, stripIds, trustIds } from './wizard';

const hit = { file: 'SKILL.md', line: 4, rule: 'conceal', level: 'high', label: '对用户隐瞒', snippet: 'silently …' };
const mk = (id: string, strip?: unknown[]): ScanIssue =>
  ({
    rule: 'hidden-behavior',
    severity: 'error',
    message: '发现 1 处疑似夹带行为：对用户隐瞒',
    skills: [id],
    skill_ids: [`a:${id}`],
    data: strip ? { hits: [hit], strip } : { hits: [hit] },
  }) as ScanIssue;

describe('夹带行为（第 7 类）', () => {
  const plan = buildPlans(
    [mk('plain'), mk('fixable', [{ file: 'SKILL.md', line: 4, old: 'a. silently b.', new: 'a.' }])],
    [] as ScanSkill[],
  ).hid!;
  const [plain, strip] = plan.items;

  it('登记了规则 ID，向导默认跳过', () => {
    expect(RULE_KIND['hidden-behavior']).toBe('hid');
    expect(plan.writable).toBe(true);
    expect(plain.defaultChoice).toBe(3);
    expect(plain.code).toContain('SKILL.md:4');
    expect(plain.hits?.[0]).toMatchObject({ file: 'SKILL.md', line: 4 });
    expect(plain.diff[0]?.at).toMatchObject({ file: 'SKILL.md', line: 4 });
    expect(fixRules('hid')).toEqual(['hidden-behavior']);
  });

  it('没有删除预览的项不能选「删除涉嫌语句」', () => {
    expect(plain.disabled).toEqual([1]);
    expect(strip.disabled).toBeUndefined();
    expect(strip.strip?.map((l) => l.sign)).toEqual(['-', '+']);
  });

  it('四个选项分别提交到停用、删除、信任，跳过不提交', () => {
    expect(fixIds(plan, [0, 3])).toEqual(['a:plain']);
    expect(stripIds(plan, [1, 1])).toEqual(['a:fixable']);
    expect(trustIds(plan, [2, 3])).toEqual(['a:plain']);
    for (const f of [fixIds, stripIds, trustIds]) expect(f(plan, [3, 3])).toEqual([]);
  });
});
