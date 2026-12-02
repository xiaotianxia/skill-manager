import type { WizardPlan } from '../../domain/plans';
import { useI18n } from '../../i18n/I18nProvider';
import { useProgressive } from '../../hooks/useProgressive';
import { cssVars } from '../common/cssVars';
import { MoreButton } from '../common/MoreButton';
import { Rich } from '../common/Rich';

/** 第 1 步：逐项列出证据。证据和代码片段来自磁盘，按纯文本渲染。 */
export function ReviewStep({ plan, lead }: { plan: WizardPlan; lead: string }) {
  const { t } = useI18n();
  const { shown, rest, more } = useProgressive(plan.items, 40);
  return (
    <>
      <Rich as="p" className="wlead" html={lead} />
      <div className="dry">{t('w.dry')}</div>
      {shown.map((it, i) => (
        <div className="wi" key={`${i}-${it.skillId}`} style={cssVars({ '--i': i })}>
          <div className="r1">
            <b className="nm">{it.name}</b>
          </div>
          <em>{it.evidence}</em>
          {it.code && <pre className="code">{it.code}</pre>}
        </div>
      ))}
      <MoreButton rest={rest} onMore={more} />
    </>
  );
}
