import type { PlanItem } from '../../domain/plans';
import type { UiKey } from '../../i18n/ui';

type T = (key: UiKey, vars?: Record<string, string | number>) => string;

/** 证据文案 + 调用次数对比（按当前语言拼）。plans 里只存结构化数据，不写死中文 */
export function evidenceText(item: PlanItem, t: T): string {
  const h = item.hint;
  if (!h) return item.evidence;
  return item.evidence + t(h.nl ? 'w.usageHint' : 'w.usageHint0', { hi: h.hi, nh: h.nh, lo: h.lo, nl: h.nl });
}
