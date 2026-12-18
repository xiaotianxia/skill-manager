import { memo } from 'react';
import { capTags } from '../../domain/caps';
import { KIND_TONE } from '../../domain/kinds';
import type { SkillView } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { GUIDES, originKindLabel } from '../../i18n/guides';
import { lynxApi } from '../../api/client';
import { useToast } from '../common/Toast';
import { relTime } from '../../utils/reltime';

interface Props {
  skill: SkillView;
  index: number;
  onShowUsage: (skill: SkillView) => void;
  onShowCaps: (skill: SkillView) => void;
}

/** 单个 skill 卡片。名称、描述、版本都来自磁盘，一律按普通文本渲染。来源就是所在分组，卡片上不再重复。 */
function SkillCardInner({ skill, index, onShowUsage, onShowCaps }: Props) {
  const { lang, t } = useI18n();
  const toast = useToast();
  const openDir = () => {
    lynxApi.openSkill(skill.id).catch(() => toast(t('sk.openFail')));
  };

  const o = skill.origin ?? {};
  const kindLabel = originKindLabel(o.kind as string | undefined, lang);
  const ref = typeof o.ref === 'string' && o.ref ? o.ref : null;
  const installedAt = typeof o.installed_at === 'string' && o.installed_at ? o.installed_at : null;
  const hasOriginDetail = Boolean(kindLabel || ref || installedAt);
  const caps = capTags(skill.caps);
  const ver = skill.version ? (/^v\d/i.test(skill.version) ? skill.version : `v${skill.version}`) : null;

  return (
    <article className={`sk s-${skill.status}${index >= 12 ? ' still' : ''}`} data-skill-id={skill.id} style={index < 12 ? { animationDelay: `${index * 40}ms` } : undefined}>
      <div className="sk1">
        <b>{skill.name}</b>
        <span className="pill">
          <i />
          {t(`f.${skill.status}`)}
        </span>
      </div>
      <p>{skill.description || t('desc.none')}</p>
      {skill.kinds.length > 0 && (
        <div className="sk-t">
          {skill.kinds.map((k) => (
            <span key={k} className={`tag t-${KIND_TONE[k]}`}>
              <i />
              {GUIDES[k][lang].title}
            </span>
          ))}
        </div>
      )}
      {caps.length > 0 && (
        <div className="sk-cap" aria-label={t('cap.lbl')}>
          {caps.map((c) => (
            <em key={c.key} className={`c-${c.tone}`}>
              {t(c.key, c.vars)}
            </em>
          ))}
          <button type="button" onClick={() => onShowCaps(skill)}>
            {t('cap.more')}
          </button>
        </div>
      )}
      {hasOriginDetail && (
        <div className="sk-origin">
          <label>{t('lbl.install')}</label>
          {kindLabel && <em className="sdk">{kindLabel}</em>}
          {installedAt && <em className="sdt">{relTime(installedAt, lang)}</em>}
          {ref && (
            <em className="sdr" title={ref}>
              {ref}
            </em>
          )}
        </div>
      )}
      <div className="sk-f">
        <span className="sk-meta">
          {t('sk.files', { n: skill.files })}
          {' · '}
          <span className={ver ? undefined : 'z'}>{ver ?? t('sk.nover')}</span>
        </span>
        <div className="sk-act">
          <button type="button" className="sk-open" onClick={openDir}>
            {t('sk.open')}
          </button>
          {skill.usage && (
            <button type="button" className="sk-usage" onClick={() => onShowUsage(skill)}>
              {t('usage.calls', { n: skill.usage.count })}
            </button>
          )}
        </div>
      </div>
    </article>
  );
}

export const SkillCard = memo(SkillCardInner);
