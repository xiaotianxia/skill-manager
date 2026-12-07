import { memo } from 'react';
import { KIND_TONE } from '../../domain/kinds';
import type { SkillView } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { GUIDES, originKindLabel, sourceLabel, sourceTailLabel } from '../../i18n/guides';
import { lynxApi } from '../../api/client';
import { useToast } from '../common/Toast';
import { relTime } from '../../utils/reltime';

interface Props {
  skill: SkillView;
  index: number;
  onShowUsage: (skill: SkillView) => void;
}

/** 单个 skill 卡片。名称、描述、版本都来自磁盘，一律按普通文本渲染。 */
function SkillCardInner({ skill, index, onShowUsage }: Props) {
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
  const srcFull = sourceLabel(skill.source, lang);
  const srcLabel = sourceTailLabel(skill.source, lang);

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
      <div className="sk-m">
        <div>
          <label>{t('lbl.files')}</label>
          <b>{skill.files}</b>
        </div>
        <div>
          <label>{t('lbl.ver')}</label>
          <b className={skill.version ? 'v2' : 'v2 z'}>{skill.version || t('none')}</b>
        </div>
        <div className="sk-src">
          <label>{t('lbl.src')}</label>
          <span className="srcs">
            {/* 全局发现模式下来源可能是很长的真实路径；展示最后一段关键目录名，完整路径放 title 里悬浮查看 */}
            <span className={`src-tag ${skill.source === 'claude-code' ? 'pi' : 'mg'}`} title={srcFull}>
              {srcLabel}
            </span>
          </span>
        </div>
      </div>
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
    </article>
  );
}

export const SkillCard = memo(SkillCardInner);
