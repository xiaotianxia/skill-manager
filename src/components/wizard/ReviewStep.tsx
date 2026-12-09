import type { PlanItem, WizardPlan } from '../../domain/plans';
import { lynxApi } from '../../api/client';
import { useI18n } from '../../i18n/I18nProvider';
import { useProgressive } from '../../hooks/useProgressive';
import { cssVars } from '../common/cssVars';
import { MoreButton } from '../common/MoreButton';
import { Rich } from '../common/Rich';
import { useToast } from '../common/Toast';

type Hit = NonNullable<PlanItem['hits']>[number];

/** 第 1 步：逐项列出证据。证据和代码片段来自磁盘，按纯文本渲染。命中行的「文件:行号」可以点，用编辑器打开并定位 */
export function ReviewStep({ plan, lead }: { plan: WizardPlan; lead: string }) {
  const { t } = useI18n();
  const toast = useToast();
  const { shown, rest, more } = useProgressive(plan.items, 40);

  const openAt = (skillId: string, h: Hit) => {
    lynxApi
      .openFile(skillId, h.file, h.line)
      .then((r) => {
        if (!r.located) toast(t('w.openNoLine'));
      })
      .catch(() => toast(t('w.openFail')));
  };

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
          {it.hits?.length && it.skillId ? (
            <pre className="code">
              {it.hits.map((h, j) => (
                <span className="hl" key={j}>
                  <button type="button" className="hl-a" title={t('w.openAt')} onClick={() => openAt(it.skillId, h)}>
                    {h.file}:{h.line}
                  </button>
                  {'  '}
                  {h.snippet}
                </span>
              ))}
            </pre>
          ) : (
            it.code && <pre className="code">{it.code}</pre>
          )}
        </div>
      ))}
      <MoreButton rest={rest} onMore={more} />
    </>
  );
}
