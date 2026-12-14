import { hitTarget, type WizardPlan } from '../../domain/plans';
import { useI18n } from '../../i18n/I18nProvider';
import { useProgressive } from '../../hooks/useProgressive';
import { cssVars } from '../common/cssVars';
import { MoreButton } from '../common/MoreButton';
import { Rich } from '../common/Rich';
import { OpenAt } from './OpenAt';
import { LocInline, Locs } from './Locs';
import { evidenceText } from './evidence';

/** 第 1 步：逐项列出证据。证据和代码片段来自磁盘，按纯文本渲染。命中行的「文件:行号」可以点，用编辑器打开并定位 */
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
            <div className="wi-h">
              <b className="nm" title={it.name}>
                {it.name}
              </b>
              {it.locs?.length === 1 && <LocInline loc={it.locs[0]} />}
            </div>
          </div>
          <Locs locs={it.locs} />
          <em>{evidenceText(it, t)}</em>
          {it.hits?.length && it.skillId ? (
            <pre className="code">
              {it.hits.map((h, j) => (
                <span className="hl" key={j}>
                  <OpenAt skillId={it.skillId} at={hitTarget(h.file, h.line)}>
                    {h.file}:{h.line}
                  </OpenAt>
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
