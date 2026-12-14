import type { PriorityItem } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { sourceTailLabel } from '../../i18n/guides';
import { issueMessage } from '../../i18n/issueText';
import { cssVars } from '../common/cssVars';

interface Props {
  items: PriorityItem[];
  /** 当前悬浮的那一项（id） */
  active: string | null;
  /** 悬浮/聚焦某一项时通知外面，离开时传 null：左侧石堆里与它有关的石头会亮起 */
  onHover: (id: string | null) => void;
  /** 点一项：跳到「全部技能」里这个 skill 的卡片 */
  onPick: (id: string) => void;
}

/** 优先处理：风险最高的几个 skill，每个 skill 只出现一次。不同目录下的同名 skill 带上来源区分 */
export function PriorityList({ items, active, onHover, onPick }: Props) {
  const { lang, t } = useI18n();
  const names = new Map<string, number>();
  for (const p of items) names.set(p.skillName, (names.get(p.skillName) ?? 0) + 1);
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
            onClick={() => onPick(p.id)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onPick(p.id);
              }
            }}
            onMouseEnter={() => onHover(p.id)}
            onMouseLeave={() => onHover(null)}
            onFocus={() => onHover(p.id)}
            onBlur={() => onHover(null)}
          >
            <span className="rk">{String(i + 1).padStart(2, '0')}</span>
            <div>
              <b>
                {p.skillName}
                {(names.get(p.skillName) ?? 0) > 1 && p.source && <small>{sourceTailLabel(p.source, lang)}</small>}
              </b>
              <em>{issueMessage({ rule: p.rule, message: p.message }, t)}</em>
            </div>
            <span className="tg">{t(`tag.${p.kind}`)}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}
