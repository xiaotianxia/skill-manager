import type { Kind } from '../../domain/kinds';
import type { KindSummary } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { GUIDES } from '../../i18n/guides';
import { cssVars } from '../common/cssVars';

/** 问题分布：一条按数量分段的色条 + 一份可点击的分类清单 */
export function IssueSpread({ kinds, onGo }: { kinds: KindSummary[]; onGo: (kind: Kind) => void }) {
  const { lang, t } = useI18n();
  return (
    <div className="c span4" style={cssVars({ '--d': 7 })}>
      <h3>{t('iss.h')}</h3>
      <p className="sub">{t('iss.sub')}</p>
      <div className="spec">
        {kinds.map((k, i) => (
          <i
            key={k.kind}
            className={`t-${k.tone}`}
            style={cssVars({ flex: k.count, '--j': i })}
            title={`${GUIDES[k.kind][lang].title} ${k.count}`}
          />
        ))}
      </div>
      <div className="ilist">
        {kinds.map((k) => {
          const g = GUIDES[k.kind][lang];
          return (
            <button key={k.kind} type="button" className={`ir t-${k.tone}`} onClick={() => onGo(k.kind)}>
              <span className="dc" />
              <span className="tx">
                <b>{g.title}</b>
                <em>{g.why}</em>
              </span>
              <span className="cnt">{k.count}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
