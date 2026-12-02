import type { Category, SkillView } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { sourceLabel } from '../../i18n/guides';
import { ChevronIcon } from '../common/Icons';
import { SkillCard } from './SkillCard';

interface Props {
  category: Category;
  /** 已按搜索词和状态过滤后的 skill */
  skills: SkillView[];
  open: boolean;
  onToggle: () => void;
  onShowUsage: (skill: SkillView) => void;
}

/** 按来源分组的可折叠区块 */
export function CategorySection({ category, skills, open, onToggle, onShowUsage }: Props) {
  const { lang, t } = useI18n();
  const attention = skills.filter((s) => s.status !== 'ok').length;

  return (
    <section className={`cat t-${category.tone}${open ? ' open' : ''}`}>
      <button type="button" className="cah" aria-expanded={open} onClick={onToggle}>
        <span className="cb" />
        <h3>{sourceLabel(category.key, lang)}</h3>
        <em>{category.count}</em>
        <span className="cl" />
        {attention > 0 && (
          <span className="cw">
            {attention} {t('attn')}
          </span>
        )}
        <span className="cv">
          <ChevronIcon />
        </span>
      </button>
      <div className="cab">
        <div className="cabi">
          <div className="sgrid">
            {skills.map((s, i) => (
              <SkillCard key={s.id} skill={s} index={i} onShowUsage={onShowUsage} />
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
