import { useEffect, useState } from 'react';
import type { Category, SkillView } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { sourceLabel, sourceTailLabel } from '../../i18n/guides';
import { ChevronIcon } from '../common/Icons';
import { SkillCard } from './SkillCard';

/** 每组一次最多渲染的卡片数；其余点「显示更多」再挂 */
const PAGE = 30;
/** 与 .cab 的收起过渡时长一致：收起动画走完才卸载卡片 */
const CLOSE_MS = 420;

interface Props {
  category: Category;
  /** 已按搜索词和状态过滤后的 skill */
  skills: SkillView[];
  open: boolean;
  /** 要定位的 skill：它在分页之外时，自动多显示到它为止 */
  focusId?: string | null;
  onToggle: () => void;
  onShowUsage: (skill: SkillView) => void;
}

/** 展开时才挂载内容；收起后等过渡结束再卸载。几百个折叠分组不再各自渲染一整排卡片。 */
function useMounted(open: boolean): boolean {
  const [mounted, setMounted] = useState(open);
  useEffect(() => {
    if (open) {
      setMounted(true);
      return;
    }
    const timer = window.setTimeout(() => setMounted(false), CLOSE_MS);
    return () => window.clearTimeout(timer);
  }, [open]);
  return open || mounted;
}

/** 按来源分组的可折叠区块 */
export function CategorySection({ category, skills, open, focusId, onToggle, onShowUsage }: Props) {
  const { lang, t } = useI18n();
  const mounted = useMounted(open);
  const [limit, setLimit] = useState(PAGE);
  const attention = skills.filter((s) => s.status !== 'ok').length;
  const fullLabel = sourceLabel(category.key, lang);
  const label = sourceTailLabel(category.key, lang);

  useEffect(() => {
    if (!focusId) return;
    const idx = skills.findIndex((s) => s.id === focusId);
    if (idx >= 0) setLimit((cur) => Math.max(cur, idx + 1));
  }, [focusId, skills]);

  const shown = mounted ? skills.slice(0, limit) : [];
  const rest = skills.length - shown.length;

  return (
    <section className={`cat t-${category.tone}${open ? ' open' : ''}`}>
      <button type="button" className="cah" aria-expanded={open} onClick={onToggle}>
        <span className="cb" />
        {/* 全局发现模式下来源可能是很长的真实路径；展示最后一段关键目录名，完整路径放 title 里悬浮查看 */}
        <h3 title={fullLabel}>{label}</h3>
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
            {shown.map((s, i) => (
              <SkillCard key={s.id} skill={s} index={i} onShowUsage={onShowUsage} />
            ))}
          </div>
          {mounted && rest > 0 && (
            <button type="button" className="sk-more" onClick={() => setLimit((cur) => cur + PAGE * 2)}>
              {t('inv.more', { n: rest })}
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
