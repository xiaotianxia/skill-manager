import type { Kind } from './kinds';
import type { PlanItem, WizardPlan } from './plans';

/** 软链类方案提交给引擎时要带的规则；其他方案不传，引擎只补 version */
export const LINK_RULES = ['broken-symlink', 'double-hop-symlink'] as const;

export const fixRules = (kind: Kind): string[] | undefined =>
  kind === 'brk'
    ? [...LINK_RULES]
    : kind === 'dup'
      ? ['duplicate-description']
      : kind === 'name'
        ? ['same-name', 'version-conflict']
        : kind === 'hid'
          ? ['hidden-behavior']
          : kind === 'use'
            ? ['unused']
            : undefined;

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

/** 同名组保留的那份下标：用户点选过就用点选的，否则用推荐，都没有取第一份 */
export const keepOf = (item: PlanItem, i: number, keeps?: readonly number[]): number =>
  keeps?.[i] ?? item.group?.rec ?? 0;

/** 只有引擎真能写入、且用户选了第一个动作的项才会提交；被锁定的项永远不提交 */
export function fixIds(plan: WizardPlan, choices: readonly number[], keeps?: readonly number[]): string[] {
  const ids: string[] = [];
  plan.items.forEach((item, i) => {
    if (!item.fixable || item.locked) return;
    const c = choices[i];
    if (item.group) {
      // 同名组提交的是「要停用的那些」：选 0（保留一份）停用保留那份以外的全部；选 1 都保留
      if (c === 0) {
        const k = keepOf(item, i, keeps);
        ids.push(...item.group.ids.filter((_, j) => j !== k));
      }
    } else if (item.pair) {
      // 重复组提交的是「要停用的那个」：选 0 保留前者、停用后者；选 1 反过来；选 2 都保留
      if (c === 0) ids.push(item.pair.ids[1]);
      else if (c === 1) ids.push(item.pair.ids[0]);
    } else if (c === 0 && item.skillId) {
      ids.push(item.skillId);
    }
  });
  return [...new Set(ids)];
}

/** 重复组的矛盾选择：某个 skill 在一组里被保留、在另一组里又被停用。引擎会拒绝，界面提前拦下 */
export function hasConflict(plan: WizardPlan, choices: readonly number[], keeps?: readonly number[]): boolean {
  const drop = new Set(fixIds(plan, choices, keeps));
  const kept = plan.items.flatMap((item, i) => {
    if (item.locked) return [];
    const c = choices[i] ?? 0;
    if (item.group) return c === 0 ? [item.group.ids[keepOf(item, i, keeps)] ?? ''] : [];
    if (item.pair) return c <= 1 ? [item.pair.ids[c]] : [];
    return [];
  });
  return kept.some((id) => drop.has(id));
}

/** 每项的动作文案：重复组把「保留前者/后者」换成具体的 skill 名 */
export function actionLabels(
  item: PlanItem,
  base: readonly string[],
  keep: (name: string) => string,
  keepIdx?: number,
): string[] {
  if (item.group) return [keep(item.group.names[keepIdx ?? item.group.rec ?? 0] ?? ''), ...base.slice(1)];
  if (!item.pair) return [...base];
  return [keep(item.pair.names[0]), keep(item.pair.names[1]), ...base.slice(2)];
}

/** 夹带行为：选「标记为信任」（下标 2）的项单独提交，引擎记下内容哈希，内容一变或命中新规则会重新提示 */
export function trustIds(plan: WizardPlan, choices: readonly number[]): string[] {
  if (plan.kind !== 'hid') return [];
  const ids = plan.items.flatMap((it, i) => (it.fixable && !it.locked && choices[i] === 2 && it.skillId ? [it.skillId] : []));
  return [...new Set(ids)];
}

/** 夹带行为：选「删除涉嫌语句」（下标 1）的项。引擎只删 SKILL.md 里的指令类语句和隐形字符，先备份 */
export function stripIds(plan: WizardPlan, choices: readonly number[]): string[] {
  if (plan.kind !== 'hid') return [];
  const ids = plan.items.flatMap((it, i) =>
    it.fixable && !it.locked && choices[i] === 1 && !it.disabled?.includes(1) && it.skillId ? [it.skillId] : [],
  );
  return [...new Set(ids)];
}

/**
 * 按「项」统计改动和跳过。同名组「保留一份」会停用 N-1 个 skill，但只算 1 项；
 * 一项算改动 = 它会向引擎提交至少一个动作，或被标为「不是问题」。和确认页每行的状态共用这个判定。
 * disables 是会被停用的 skill 个数，只作说明用。
 */
export function summarize(
  plan: WizardPlan,
  choices: readonly number[],
  keeps: readonly number[] | undefined,
  ignored: ReadonlySet<number>,
): { changes: number; skips: number; disables: number; changed: boolean[] } {
  const changed = plan.items.map((it, i) => {
    if (ignored.has(i)) return true;
    const one: WizardPlan = { ...plan, items: [it] };
    const c = [choices[i] ?? 0];
    const k = [keepOf(it, i, keeps)];
    return fixIds(one, c, k).length + trustIds(one, c).length + stripIds(one, c).length > 0;
  });
  const changes = changed.filter(Boolean).length;
  return { changes, skips: plan.items.length - changes, disables: fixIds(plan, choices, keeps).length, changed };
}
