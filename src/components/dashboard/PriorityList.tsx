import type { PriorityItem } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { cssVars } from '../common/cssVars';

interface Props {
  items: PriorityItem[];
  /** 当前悬浮的那一项（id） */
  active: string | null;
  /** 悬浮/聚焦某一项时通知外面，离开时传 null：左侧石堆里与它有关的石头会亮起 */
  onHover: (id: string | null) => void;
}

/** 优先处理：风险最高的几个 skill，每个 skill 只出现一次 */
export function PriorityList({ items, active, onHover }: Props) {
  const { t } = useI18n();
  return (
    <div className="c span4 fillc" style={cssVars({ '--d': 8 })}>
      <h3>{t('att.h')}</h3>
      <p className="sub">{t('att.sub')}</p>
      <ol className="plist">
        {items.map((p, i) => (
          <li
            key={p.id}
            className={`pr t-${p.tone}${active === p.id ? ' on' : ''}`}
            tabIndex={0}
            onMouseEnter={() => onHover(p.id)}
            onMouseLeave={() => onHover(null)}
            onFocus={() => onHover(p.id)}
            onBlur={() => onHover(null)}
          >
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
