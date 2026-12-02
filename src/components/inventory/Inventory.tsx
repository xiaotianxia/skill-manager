import { useEffect, useMemo, useState } from 'react';
import type { Category, SkillStatus, SkillView } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { SearchIcon } from '../common/Icons';
import { CategorySection } from './CategorySection';

type Filter = 'all' | SkillStatus;
const FILTERS: Filter[] = ['all', 'ok', 'warn', 'bad'];

interface Props {
  skills: SkillView[];
  categories: Category[];
  active: boolean;
  /** 从别处跳进来要定位的 skill */
  focus?: { id: string; n: number } | null;
  onShowUsage: (skill: SkillView) => void;
}

/** 总览页：搜索 + 状态筛选 + 按来源分组。分组默认全部展开，记录的是被收起的来源。 */
export function Inventory({ skills, categories, active, focus, onShowUsage }: Props) {
  const { t } = useI18n();
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<Filter>('all');
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase();
    return categories
      .map((category) => ({
        category,
        skills: skills.filter(
          (s) =>
            s.source === category.key &&
            (filter === 'all' || s.status === filter) &&
            (!q || s.name.toLowerCase().includes(q) || s.description.toLowerCase().includes(q)),
        ),
      }))
      .filter((g) => g.skills.length > 0);
  }, [skills, categories, query, filter]);

  // 定位：先清掉搜索和筛选、展开所在分组，等分组展开动画走完再滚动并闪一下轮廓
  useEffect(() => {
    if (!focus) return;
    const target = skills.find((s) => s.id === focus.id);
    if (!target) return;
    setQuery('');
    setFilter('all');
    setCollapsed((prev) => {
      if (!prev.has(target.source)) return prev;
      const next = new Set(prev);
      next.delete(target.source);
      return next;
    });
    const timer = window.setTimeout(() => {
      const el = Array.from(document.querySelectorAll<HTMLElement>('[data-skill-id]')).find(
        (e) => e.dataset.skillId === focus.id,
      );
      if (!el) return;
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      el.classList.add('flash');
      window.setTimeout(() => el.classList.remove('flash'), 2000);
    }, 350);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focus]);

  const allOpen = groups.length > 0 && groups.every((g) => !collapsed.has(g.category.key));

  const toggle = (key: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (!next.delete(key)) next.add(key);
      return next;
    });

  const toggleAll = () =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      for (const g of groups) {
        if (allOpen) next.add(g.category.key);
        else next.delete(g.category.key);
      }
      return next;
    });

  return (
    <section className={active ? 'view on' : 'view'} id="v-inv">
      <div className="page-h">
        <h2>{t('inv.h')}</h2>
        <p>{t('inv.lead')}</p>
      </div>

      <div className="tools">
        <label className="search">
          <SearchIcon />
          <input type="text" value={query} placeholder={t('inv.search')} onChange={(e) => setQuery(e.target.value)} />
        </label>
        <div className="chips">
          {FILTERS.map((f) => (
            <button key={f} type="button" className={`chip ${f}${filter === f ? ' on' : ''}`} onClick={() => setFilter(f)}>
              {f !== 'all' && <i />}
              {t(`f.${f}`)}
            </button>
          ))}
        </div>
        <button type="button" className="chip x" onClick={toggleAll}>
          {t(allOpen ? 'xall.c' : 'xall.o')}
        </button>
      </div>

      {groups.length === 0 ? (
        <div className="empty">{t('inv.empty')}</div>
      ) : (
        groups.map((g) => (
          <CategorySection
            key={g.category.key}
            category={g.category}
            skills={g.skills}
            open={!collapsed.has(g.category.key)}
            onToggle={() => toggle(g.category.key)}
            onShowUsage={onShowUsage}
          />
        ))
      )}
    </section>
  );
}
