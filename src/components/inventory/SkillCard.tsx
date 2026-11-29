import { KIND_TONE } from '../../domain/kinds';
import type { SkillView } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { GUIDES, sourceLabel } from '../../i18n/guides';
import { lynxApi } from '../../api/client';
import { useToast } from '../common/Toast';

/** 单个 skill 卡片。名称、描述、版本都来自磁盘，一律按普通文本渲染。 */
export function SkillCard({ skill, index }: { skill: SkillView; index: number }) {
  const { lang, t } = useI18n();
  const toast = useToast();
  const openDir = () => {
    lynxApi.openSkill(skill.id).catch(() => toast(t('sk.openFail')));
  };
  return (
    <article className={`sk s-${skill.status}`} data-skill-id={skill.id} style={{ animationDelay: `${Math.min(index, 16) * 40}ms` }}>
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
        <div>
          <label>{t('lbl.src')}</label>
          <span className="srcs">
            <span className={`sp ${skill.source === 'claude-code' ? 'pi' : 'mg'}`}>{sourceLabel(skill.source, lang)}</span>
          </span>
        </div>
      </div>
      <div className="sk-act">
        <button type="button" className="sk-open" onClick={openDir}>
          {t('sk.open')}
        </button>
      </div>
    </article>
  );
}
