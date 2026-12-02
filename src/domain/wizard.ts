import type { Kind } from './kinds';
import type { WizardPlan } from './plans';

/** 软链类方案提交给引擎时要带的规则；其他方案不传，引擎只补 version */
export const LINK_RULES = ['broken-symlink', 'double-hop-symlink'] as const;

export const fixRules = (kind: Kind): string[] | undefined => (kind === 'brk' ? [...LINK_RULES] : undefined);

/** 治理向导的纯逻辑：默认选择、统计、要提交给引擎的 skill。不碰 DOM，方便单测。 */

export const initialChoices = (plan: WizardPlan): number[] => plan.items.map((i) => i.defaultChoice);

/** 动作列表里最后一项永远是「跳过 / 保留」 */
export const isSkip = (choice: number, optionCount: number): boolean => choice === optionCount - 1;

export function tally(choices: readonly number[], optionCount: number): { changes: number; skips: number } {
  let changes = 0;
  let skips = 0;
  for (const c of choices) {
    if (isSkip(c, optionCount)) skips += 1;
    else changes += 1;
  }
  return { changes, skips };
}

/** 只有引擎真能写入、且用户选了第一个动作的项才会提交；被锁定的项永远不提交 */
export function fixIds(plan: WizardPlan, choices: readonly number[]): string[] {
  const ids: string[] = [];
  plan.items.forEach((item, i) => {
    if (item.fixable && !item.locked && choices[i] === 0 && item.skillId) ids.push(item.skillId);
  });
  return ids;
}
