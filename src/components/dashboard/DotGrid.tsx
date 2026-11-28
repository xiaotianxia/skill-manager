import type { SkillView } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { cssVars } from '../common/cssVars';

/** 每个 skill 一个点：亮 = 没问题，红 = 有安全风险 */
export function DotGrid({ skills, lit, flagged, risky }: { skills: SkillView[]; lit: number; flagged: number; risky: number }) {
  const { t } = useI18n();
  return (
    <div className="c span4" style={cssVars({ '--d': 6 })}>
      <div className="dh">
        <div>
          <h3>{t('dots.h', { total: skills.length })}</h3>
          <p className="sub">{t('dots.sub')}</p>
        </div>
        <div className="legend">
          <span>
            <i className="l1" />
            <span>{t('lg1', { lit })}</span>
          </span>
          <span>
            <i className="l2" />
            <span>{t('lg2', { dark: flagged })}</span>
          </span>
          <span>
            <i className="l3" />
            <span>{t('lg3', { risk: risky })}</span>
          </span>
        </div>
      </div>
      <div className="dotgrid">
        {skills.map((s, i) => {
          const cls = [s.kinds.length ? '' : 'lit', s.kinds.includes('sec') ? 'risk' : ''].filter(Boolean).join(' ');
          return <i key={s.id} className={cls} style={cssVars({ '--i': i })} title={s.name} />;
        })}
      </div>
    </div>
  );
}
