import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Category, SkillStatus, SkillView } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { SearchIcon } from '../common/Icons';
import { CategorySection, type AlsoItem } from './CategorySection';

export type Filter = 'all' | SkillStatus;
const FILTERS: Filter[] = ['all', 'ok', 'warn', 'bad'];

/** 搜索/筛选命中不超过这个数，就自动展开所有命中的分组；超过了仍按用户手动展开的来 */
const AUTO_OPEN_MAX = 200;
const SEARCH_DELAY = 150;

interface Props {
  skills: SkillView[];
  categories: Category[];
  active: boolean;
  /** 从别处跳进来要定位的 skill */
  focus?: { id: string; n: number } | null;
  /** 从概览的指标卡跳进来时带的状态筛选；n 递增，同一个筛选再点一次也生效 */
  preset?: { filter: Filter; n: number } | null;
  onShowUsage: (skill: SkillView) => void;
  onShowCaps: (skill: SkillView) => void;
}

/** 默认只展开最需要关注的两个分组：几百个分组全展开会一次挂上几千张卡片 */
function initialExpanded(skills: SkillView[], categories: Category[]): Set<string> {
  const attn = new Map<string, number>();
  for (const s of skills) if (s.status !== 'ok') attn.set(s.source, (attn.get(s.source) ?? 0) + 1);
  const ranked = [...categories].sort((a, b) => (attn.get(b.key) ?? 0) - (attn.get(a.key) ?? 0));
  return new Set(ranked.slice(0, 2).map((c) => c.key));
}

/** 总览页：搜索 + 状态筛选 + 按来源分组。分组默认只展开最需要关注的两个，卡片分页渲染。 */
export function Inventory({ skills, categories, active, focus, preset, onShowUsage, onShowCaps }: Props) {
  const { t } = useI18n();
  const [query, setQuery] = useState('');
  const [debounced, setDebounced] = useState('');
  const [filter, setFilter] = useState<Filter>('all');
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => initialExpanded(skills, categories));
  // 搜索/筛选命中很少时自动全部展开；这里记录用户在这种状态下手动收起的分组
  const [searchClosed, setSearchClosed] = useState<ReadonlySet<string>>(new Set());
  const [pendingFocus, setPendingFocus] = useState<string | null>(null);

  // 防抖：每敲一个字不再立刻重算。清空搜索框立即生效
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(query), SEARCH_DELAY);
    return () => window.clearTimeout(timer);
  }, [query]);
  const q = query === '' ? '' : debounced.trim().toLowerCase();

  // 预先把名称和描述转成小写，搜索时不用每次对几千条重复 toLowerCase
  const haystack = useMemo(() => skills.map((s) => `${s.name}\n${s.description}`.toLowerCase()), [skills]);

  // 筛选按钮上的数：按当前搜索词算，切换筛选时数字不跟着变
  const statusCounts = useMemo(() => {
    const c: Record<Filter, number> = { all: 0, ok: 0, warn: 0, bad: 0 };
    skills.forEach((s, i) => {
      if (q && !haystack[i].includes(q)) return;
      c.all += 1;
      c[s.status] += 1;
    });
    return c;
  }, [skills, haystack, q]);

  // 一次遍历按来源分桶；以前是每个分组各自把全部 skill 过滤一遍（分组数 × 总条数）
  const { groups, matched } = useMemo(() => {
    const bySource = new Map<string, SkillView[]>();
    // 卡片在别的分组、但也出现在这个目录里的 skill（软链、同内容副本）
    const alsoBy = new Map<string, AlsoItem[]>();
    let count = 0;
    skills.forEach((s, i) => {
      if (filter !== 'all' && s.status !== filter) return;
      if (q && !haystack[i].includes(q)) return;
      const list = bySource.get(s.source);
      if (list) list.push(s);
      else bySource.set(s.source, [s]);
      count += 1;
      const placed = new Set<string>();
      for (const loc of s.also) {
        if (loc.source === s.source || placed.has(loc.source)) continue;
        placed.add(loc.source);
        const arr = alsoBy.get(loc.source);
        if (arr) arr.push({ skill: s, loc });
        else alsoBy.set(loc.source, [{ skill: s, loc }]);
      }
    });
    return {
      groups: categories
        .filter((c) => bySource.has(c.key) || alsoBy.has(c.key))
        .map((category) => ({
          category,
          skills: bySource.get(category.key) ?? [],
          also: alsoBy.get(category.key) ?? [],
        }))
        // 自己一个都没有、只是「另有 N 个在其他分组」的目录排到最后
        .sort((a, b) => Number(a.skills.length === 0) - Number(b.skills.length === 0)),
      matched: count,
    };
  }, [skills, haystack, categories, q, filter]);

  const narrowed = (q !== '' || filter !== 'all') && matched <= AUTO_OPEN_MAX;

  useEffect(() => {
    setSearchClosed(new Set());
  }, [q, filter]);

  const isOpen = (key: string) => (narrowed ? !searchClosed.has(key) : expanded.has(key));

  // 定位：先清掉搜索和筛选、展开所在分组，等分组挂载后再滚动并闪一下轮廓。
  // 从别处跳进来，或者点「在其他分组」列表里的 skill，都走这里
  const locateTimer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(locateTimer.current), []);
  const locate = useCallback(
    (id: string) => {
      const target = skills.find((s) => s.id === id);
      if (!target) return;
      setQuery('');
      setFilter('all');
      setExpanded((prev) => (prev.has(target.source) ? prev : new Set(prev).add(target.source)));
      setPendingFocus(target.id);
      window.clearTimeout(locateTimer.current);
      locateTimer.current = window.setTimeout(() => {
        const el = Array.from(document.querySelectorAll<HTMLElement>('[data-skill-id]')).find(
          (e) => e.dataset.skillId === id,
        );
        setPendingFocus(null);
        if (!el) return;
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        el.classList.add('flash');
        window.setTimeout(() => el.classList.remove('flash'), 2000);
      }, 450);
    },
    [skills],
  );
  useEffect(() => {
    if (focus) locate(focus.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focus]);

  useEffect(() => {
    if (!preset) return;
    setQuery('');
    setFilter(preset.filter);
  }, [preset]);

  const allOpen = groups.length > 0 && groups.every((g) => isOpen(g.category.key));

  const toggle = (key: string) => {
    const flip = (prev: ReadonlySet<string>) => {
      const next = new Set(prev);
      if (!next.delete(key)) next.add(key);
      return next;
    };
    if (narrowed) setSearchClosed(flip);
    else setExpanded(flip);
  };

  const toggleAll = () => {
    const keys = groups.map((g) => g.category.key);
    if (narrowed) setSearchClosed(allOpen ? new Set(keys) : new Set());
    else setExpanded(allOpen ? new Set() : new Set(keys));
  };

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
              <span className="n">{statusCounts[f]}</span>
            </button>
          ))}
        </div>
        <button type="button" className="xall" onClick={toggleAll}>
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
            also={g.also}
            onLocate={locate}
            open={isOpen(g.category.key)}
            focusId={pendingFocus}
            onToggle={() => toggle(g.category.key)}
            onShowUsage={onShowUsage}
            onShowCaps={onShowCaps}
          />
        ))
      )}
    </section>
  );
}
