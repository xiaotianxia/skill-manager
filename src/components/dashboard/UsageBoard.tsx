import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type { MouseEvent } from 'react';
import type { PriorityItem, SkillView } from '../../domain/model';
import { hashSeed, layoutPile, type Pile, type PileInput } from '../../domain/rockpile';
import { buildUsagePile } from '../../domain/usagePile';
import { useI18n } from '../../i18n/I18nProvider';
import { sourceLabel } from '../../i18n/guides';
import { cssVars } from '../common/cssVars';
import { loadHubPlan } from '../../api/hubPlanCache';
import { UsageGraphDrawer } from './UsageGraphDrawer';

interface Props {
  skills: SkillView[];
  priority: PriorityItem[];
  /** 正在悬浮的「优先处理」项（id）：与它有关的石头亮起 */
  activePriority: string | null;
  /** 「从没用过」问题条数（KPI 卡同口径）：图例「无调用记录」的悬浮说明引用它，和问题分布对得上 */
  unusedN: number;
  /** 图谱里点「在待处理中查看」：跳到治理页的多份安装卡片并定位到这个技能 */
  onGoHub: (name: string) => void;
}

/** 画布宽度固定；填满卡片靠放大/缩小石头，而不是改画布宽度 */
const WIDTH = 400;
/** 石头缩放系数的范围：太小看不清，太大几块就占满 */
const MIN_K = 0.6;
const MAX_K = 2.4;
/** 堆的高度略低于目标，免得比容器还高被整体缩小、两侧留白 */
const FILL = 0.97;
/** 窗口缩放停下多久后再重排（排一遍要几百毫秒） */
const RELAYOUT_MS = 180;

/** 石头按来源配色：取主题里已有的色相，红色留给「安全风险」红环 */
const TONES = ['blue', 'lilac', 'mint', 'sun', 'orange'] as const;
type ToneName = (typeof TONES)[number];
/** 在用的石头用渐变；没触发的用 var(--tone-s) 浅底，随深浅主题自动切换 */
const GRAD: Record<ToneName, [string, string]> = {
  blue: ['#2F6BFF', '#00C2FF'],
  lilac: ['#8B6BFF', '#C7B3FF'],
  mint: ['#14C99A', '#7BEBC9'],
  sun: ['#FFB72B', '#FFE07A'],
  orange: ['#FF7A3D', '#FFB878'],
};
/** 石头整体放大倍数 */
const STONE_SCALE = 1.35;
/** 动画延迟只排前这么多块，其余同时落下 */
const MAX_DELAY_STEPS = 70;

interface Hover {
  id: string;
  x: number;
  y: number;
  cx: number;
  cy: number;
}

/** 使用情况：石堆。一块石头一个 skill，大小 = 近 30 天触发次数；悬浮看详情，与「优先处理」联动。 */
export function UsageBoard({ skills, priority, activePriority, unusedN, onGoHub }: Props) {
  const { lang, t } = useI18n();
  const wrapRef = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<Hover | null>(null);
  const [graphOpen, setGraphOpen] = useState(false);
  const tipRef = useRef<HTMLDivElement>(null);
  // 石堆容器的高宽比（取到 0.1）：undefined = 还没量到；用它决定石堆排多宽，让堆正好铺满卡片
  const [aspect, setAspect] = useState<number | undefined>(undefined);

  // tip 挂在 body 下（和应用里其他 tip 一致），按实际尺寸定位：默认在鼠标右下，放不下就翻到左边/上移，不出屏
  useLayoutEffect(() => {
    const el = tipRef.current;
    if (!hover || !el) return;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    const m = 8;
    const g = 16;
    let left = hover.cx + g;
    if (left + w > window.innerWidth - m) left = hover.cx - g - w;
    let top = hover.cy + g;
    if (top + h > window.innerHeight - m) top = window.innerHeight - h - m;
    el.style.left = `${Math.max(m, left)}px`;
    el.style.top = `${Math.max(m, top)}px`;
  }, [hover]);

  const view = useMemo(() => {
    const up = buildUsagePile(
      skills,
      priority.flatMap((p) => p.skillIds),
    );
    const inputs: PileInput[] = up.stones.map((s) => {
      const seed = hashSeed(s.id);
      const r = (s.n > 0 ? 14 + Math.sqrt(s.n) * 3.4 : 12 + (seed % 4)) * STONE_SCALE;
      return { key: s.id, r, seed, jag: 0.4, ring: s.risk };
    });
    // 来源排序后依次分配色相：同一来源永远同色，相邻来源颜色不同
    const sources = [...new Set(up.stones.map((s) => s.source))].sort();
    const tone = new Map<string, ToneName>(sources.map((k, i) => [k, TONES[i % TONES.length] as ToneName]));
    return { up, inputs, tone, byId: new Map(up.stones.map((s) => [s.id, s] as const)) };
  }, [skills, priority]);

  const empty = view.up.total === 0;
  useEffect(() => {
    const el = wrapRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(([e]) => {
      if (!e) return;
      const { width, height } = e.contentRect;
      if (width < 80 || height < 80) return;
      const a = Math.round(Math.min(2.2, Math.max(0.4, height / width)) * 20) / 20;
      setAspect((p) => (p === a ? p : a));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [empty]);

  // 布局要几百毫秒：放到下一个宏任务里算，先让页面其余部分画出来
  const [done, setDone] = useState<{ src: typeof view; pile: Pile } | null>(null);
  const hasPile = useRef(false);
  // 后台预热收拢候选：点开「图谱」时直接用缓存，不必再等一轮全量扫描
  useEffect(() => {
    loadHubPlan().catch(() => undefined);
  }, []);

  useEffect(() => {
    // 还在等容器尺寸：先不排，免得首屏排两遍
    if (aspect === undefined && !empty && typeof ResizeObserver !== 'undefined') return;
    // 首次立刻排；之后多半是窗口在缩放，等停下来再排（期间沿用旧石堆）
    const delay = hasPile.current ? RELAYOUT_MS : 0;
    const timer = window.setTimeout(() => {
      const scaled = (k: number) => layoutPile(view.inputs.map((i) => ({ ...i, r: i.r * k })), WIDTH);
      let pile = scaled(1);
      if (aspect !== undefined && pile.height > 0) {
        // 堆高 ∝ 石头尺寸的平方：按目标高度反推缩放系数，最多再排两遍逼近
        const target = WIDTH * aspect * FILL;
        let k = 1;
        for (let i = 0; i < 2; i++) {
          const next = Math.min(MAX_K, Math.max(MIN_K, k * Math.sqrt(target / pile.height)));
          if (Math.abs(next - k) < 0.03) break;
          k = next;
          pile = scaled(k);
        }
      }
      hasPile.current = true;
      setDone({ src: view, pile });
    }, delay);
    return () => window.clearTimeout(timer);
  }, [view, aspect, empty]);
  const pile = done && done.src === view ? done.pile : null;

  const { up } = view;
  const sub = up.stones.length < up.total ? t('use.sub.part', { shown: up.stones.length, total: up.total }) : t('use.sub.all');

  // 亮起的石头：鼠标在某块石头上就是它自己；否则看是否悬浮在某个优先处理项上
  const hoverId = hover?.id ?? null;
  const lit = useMemo<ReadonlySet<string> | null>(() => {
    if (hoverId) return new Set([hoverId]);
    const p = activePriority ? priority.find((x) => x.id === activePriority) : undefined;
    return p ? new Set(p.skillIds) : null;
  }, [hoverId, activePriority, priority]);

  const onMove = (e: MouseEvent<SVGSVGElement>) => {
    const box = wrapRef.current?.getBoundingClientRect();
    const id = (e.target as Element).closest('[data-id]')?.getAttribute('data-id');
    if (!box || !id) {
      setHover(null);
      return;
    }
    const x = e.clientX - box.left;
    const y = e.clientY - box.top;
    setHover({ id, x, y, cx: e.clientX, cy: e.clientY });
  };

  const locale = lang === 'zh' ? 'zh-CN' : 'en-US';
  const fmt = (ms: number) => new Date(ms).toLocaleDateString(locale, { year: 'numeric', month: 'numeric', day: 'numeric' });
  const tipStone = hover ? view.byId.get(hover.id) : undefined;

  return (
    <div className="c span4 fillc ub-root" style={cssVars({ '--d': 6 })}>
      <button className="ub-expand" type="button" title={t('use.expand')} aria-label={t('use.expand')} onClick={() => setGraphOpen(true)}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M9 3H5a2 2 0 00-2 2v4M15 3h4a2 2 0 012 2v4M9 21H5a2 2 0 01-2-2v-4M15 21h4a2 2 0 002-2v-4" />
        </svg>
      </button>
      <div className="dh">
        <div>
          <h3>{t('use.h')}</h3>
        </div>
        <div className="legend ub-legend">
          <span>
            <i className="l1" />
            <span>{t('use.l1', { n: up.usedN })}</span>
          </span>
          <span>
            <i className="l2" />
            <span>{t('use.l2', { n: up.olderN })}</span>
          </span>
          <span>
            <i className="l4" />
            <span title={t('use.l4.tip', { n: unusedN })}>{t('use.l4', { n: up.noRecN })}</span>
          </span>
          <span>
            <i className="l3" />
            <span>{t('lg3', { risk: up.riskN })}</span>
          </span>
        </div>
      </div>

      {up.total === 0 ? (
        <p className="ub-empty">{t('use.none')}</p>
      ) : (
        <div className="ub-wrap" ref={wrapRef}>
          {pile && (
            <svg
              className={`ub-pile${lit && !hoverId ? ' lit-on' : ''}`}
              viewBox={`0 ${pile.top} ${pile.width} ${pile.height}`}
              preserveAspectRatio="xMidYMax meet"
              role="img"
              aria-label={sub}
              onMouseMove={onMove}
              onMouseLeave={() => setHover(null)}
            >
              <defs>
                {TONES.map((tn) => (
                  <linearGradient key={tn} id={`ub-g-${tn}`} x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0" stopColor={GRAD[tn][0]} />
                    <stop offset="1" stopColor={GRAD[tn][1]} />
                  </linearGradient>
                ))}
              </defs>
              {pile.shapes.map((sh) => {
                const s = view.byId.get(sh.key);
                if (!s) return null;
                const tn = view.tone.get(s.source) ?? 'blue';
                // 三态：在用=渐变实心；更早用过=浅底+来源色描边（空心观感）；没有调用记录=纯浅底
                const cls = `pb${s.n > 0 ? ' u' : ''}${lit?.has(sh.key) ? ' lit' : ''}`;
                return (
                  <g key={sh.key} data-id={sh.key} className={cls} style={{ animationDelay: `${Math.min(sh.order, MAX_DELAY_STEPS) * 16}ms` }}>
                    <path
                      d={sh.d}
                      fill={s.n > 0 ? `url(#ub-g-${tn})` : `var(--${tn}-s)`}
                      {...(s.n === 0 && s.hasRec ? { stroke: GRAD[tn][0], strokeWidth: 1.5, strokeLinejoin: 'round' } : {})}
                    />
                    {sh.ringD && <path d={sh.ringD} fill="none" stroke="#FF5A4E" strokeWidth="2.5" strokeLinejoin="round" />}
                  </g>
                );
              })}
            </svg>
          )}
          {hover && tipStone && createPortal(
            <div ref={tipRef} role='tooltip' className={`tip on sk-tip is-hint kv-tip ${tipStone.risk ? 't-coral' : 't-blue'}`}>
              <div className='tn'>
                <i className='dc' />
                {tipStone.name}
              </div>
              <div className='tf'>
                <label>{t('use.tip.srcL')}</label>
                <em>{sourceLabel(tipStone.source, lang)}</em>
                <label>{t('use.tip.hitL')}</label>
                <em>{tipStone.n > 0 ? t('use.tip.times', { n: tipStone.n }) : tipStone.hasRec ? t('use.tip.old') : t('use.tip.idle')}</em>
                {tipStone.last > 0 && (
                  <>
                    <label>{t('use.tip.lastL')}</label>
                    <em>{fmt(tipStone.last)}</em>
                  </>
                )}
                {tipStone.risk && (
                  <>
                    <label>{t('use.tip.riskL')}</label>
                    <em className='rk'>{t('use.tip.risk')}</em>
                  </>
                )}
              </div>
            </div>,
            document.body,
          )}
        </div>
      )}
      {graphOpen && <UsageGraphDrawer
          skills={skills}
          onClose={() => setGraphOpen(false)}
          onGoHub={(name) => {
            setGraphOpen(false);
            onGoHub(name);
          }}
        />}
    </div>
  );
}
