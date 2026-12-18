import { useEffect, useState } from 'react';
import type { Category, SkillLocation, SkillView } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { sourceLabel, sourceTailLabel } from '../../i18n/guides';
import { splitPathTail } from '../../domain/pathTail';
import { ChevronIcon } from '../common/Icons';
import { SkillCard } from './SkillCard';

/** 每组一次最多渲染的卡片数；其余点「显示更多」再挂 */
const PAGE = 30;
/** 「在其他分组」列表一次最多列出的条数 */
const ALSO_PAGE = 40;
/** 与 .cab 的收起过渡时长一致：收起动画走完才卸载卡片 */
const CLOSE_MS = 420;

/** 在这个目录里、但卡片放在别的分组的 skill（软链，或同内容副本被归并到了别处） */
export interface AlsoItem {
  skill: SkillView;
  /** 它在这个目录里的位置 */
  loc: SkillLocation;
}

interface Props {
  category: Category;
  /** 已按搜索词和状态过滤后的 skill */
  skills: SkillView[];
  /** 已按搜索词和状态过滤后的「在其他分组」的 skill */
  also: AlsoItem[];
  open: boolean;
  /** 要定位的 skill：它在分页之外时，自动多显示到它为止 */
  focusId?: string | null;
  onToggle: () => void;
  onShowUsage: (skill: SkillView) => void;
  onShowCaps: (skill: SkillView) => void;
  /** 跳到某个 skill 的卡片 */
  onLocate: (id: string) => void;
}

const baseName = (p: string): string => p.replace(/\/+$/, '').split('/').pop() ?? p;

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
export function CategorySection({ category, skills, also, open, focusId, onToggle, onShowUsage, onShowCaps, onLocate }: Props) {
  const { lang, t } = useI18n();
  const mounted = useMounted(open);
  const [limit, setLimit] = useState(PAGE);
  const [alsoLimit, setAlsoLimit] = useState(ALSO_PAGE);
  const attention = skills.filter((s) => s.status !== 'ok').length;
  const fullLabel = sourceLabel(category.key, lang);
  const cut = splitPathTail(fullLabel);

  useEffect(() => {
    if (!focusId) return;
    const idx = skills.findIndex((s) => s.id === focusId);
    if (idx >= 0) setLimit((cur) => Math.max(cur, idx + 1));
  }, [focusId, skills]);

  const shown = mounted ? skills.slice(0, limit) : [];
  const rest = skills.length - shown.length;

  return (
    <section className={`cat t-${category.tone}${open ? ' open' : ''}${skills.length === 0 ? ' zero' : ''}`}>
      <button type="button" className="cah" aria-expanded={open} onClick={onToggle}>
        <span className="cb" />
        {/* 展示完整路径；放不下时省略中间部分，保留最后两段目录名。完整路径也放在 title 里悬浮查看 */}
        <h3 className="mell" title={fullLabel}>
          {cut ? (
            <>
              <span className="mell-h">{cut[0]}</span>
              <span className="mell-t">{cut[1]}</span>
            </>
          ) : (
            <span className="mell-h">{fullLabel}</span>
          )}
        </h3>
        <em>{category.count}</em>
        {category.elsewhere > 0 && (
          <span className="cx" title={t('inv.alsoTip')}>
            {t('inv.also', { n: category.elsewhere })}
          </span>
        )}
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
              <SkillCard key={s.id} skill={s} index={i} onShowUsage={onShowUsage} onShowCaps={onShowCaps} />
            ))}
          </div>
          {mounted && rest > 0 && (
            <button type="button" className="sk-more" onClick={() => setLimit((cur) => cur + PAGE * 2)}>
              {t('inv.more', { n: rest })}
            </button>
          )}
          {mounted && also.length > 0 && (
            <div className="also">
              <p>{t('inv.alsoLead', { n: also.length })}</p>
              <div className="also-l">
                {also.slice(0, alsoLimit).map(({ skill, loc }) => {
                  // 卡片上的名字来自 frontmatter；目录名不一样时一起标出来，方便和 Finder 对上
                  const dir = baseName(loc.path);
                  return (
                    <button
                      key={skill.id}
                      type="button"
                      className="also-i"
                      title={loc.path}
                      onClick={() => onLocate(skill.id)}
                    >
                      <b>{skill.name}</b>
                      {dir !== skill.name && <code>{dir}/</code>}
                      {loc.link && <i>{t('inv.alsoLink')}</i>}
                      <span>→ {sourceTailLabel(skill.source, lang)}</span>
                    </button>
                  );
                })}
              </div>
              {also.length > alsoLimit && (
                <button type="button" className="sk-more" onClick={() => setAlsoLimit((cur) => cur + ALSO_PAGE * 2)}>
                  {t('inv.more', { n: also.length - alsoLimit })}
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
