import type { PlanItem } from '../../domain/plans';
import { localizeEvidence } from '../../i18n/issueText';
import type { UiKey } from '../../i18n/ui';

type T = (key: UiKey, vars?: Record<string, string | number>) => string;

/** 同名 / 版本冲突的原文末尾带「（来源：a、b）」；向导里每份的位置已经逐行列出来了（A / B …），再写一遍是重复 */
const NAME_RULES = new Set(['same-name', 'version-conflict']);
export const dropWhere = (s: string): string =>
  s.replace(/（来源：[^；]*?）(?=；|$)/, '').replace(/ \(sources: [^;]*?\)(?=;|$)/, '');

/** 证据文案 + 调用次数对比（按当前语言拼）。plans 里只存引擎原文和结构化数据，不在这里写死语言 */
export function evidenceText(item: PlanItem, t: T): string {
  let base = localizeEvidence(item.evidence, item.msg, t);
  if (item.locs?.length && item.msg && NAME_RULES.has(item.msg.rule)) base = dropWhere(base);
  const h = item.hint;
  if (!h) return base;
  return base + t(h.nl ? 'w.usageHint' : 'w.usageHint0', { hi: h.hi, nh: h.nh, lo: h.lo, nl: h.nl });
}
