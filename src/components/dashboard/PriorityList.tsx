import type { PriorityItem } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { cssVars } from '../common/cssVars';

/** 优先处理：风险最高的几个 skill，每个 skill 只出现一次 */
export function PriorityList({ items }: { items: PriorityItem[] }) {
  const { t } = useI18n();
  return (
    <div className="c span4 fillc" style={cssVars({ '--d': 8 })}>
      <h3>{t('att.h')}</h3>
      <p className="sub">{t('att.sub')}</p>
      <ol className="plist">
        {items.map((p, i) => (
          <li key={p.skillName} className={`pr t-${p.tone}`}>
            <span className="rk">{`0${i + 1}`}</span>
            <div>
              <b>{p.skillName}</b>
              <em>{p.message}</em>
            </div>
            <span className="tg">{t(`tag.${p.kind}`)}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}
