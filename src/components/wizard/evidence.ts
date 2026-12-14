import type { PlanItem } from '../../domain/plans';
import { localizeEvidence } from '../../i18n/issueText';
import type { UiKey } from '../../i18n/ui';

type T = (key: UiKey, vars?: Record<string, string | number>) => string;

/** 证据文案 + 调用次数对比（按当前语言拼）。plans 里只存引擎原文和结构化数据，不在这里写死语言 */
export function evidenceText(item: PlanItem, t: T): string {
  const base = localizeEvidence(item.evidence, item.msg, t);
  const h = item.hint;
  if (!h) return base;
  return base + t(h.nl ? 'w.usageHint' : 'w.usageHint0', { hi: h.hi, nh: h.nh, lo: h.lo, nl: h.nl });
}
