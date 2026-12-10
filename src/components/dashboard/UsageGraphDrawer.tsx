import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { MouseEvent as ReactMouseEvent } from 'react';
import { createPortal } from 'react-dom';
import { loadHubPlan, peekHubPlan } from '../../api/hubPlanCache';
import type { HubGroup } from '../../api/types';
import type { Kind, Tone } from '../../domain/kinds';
import { KINDS } from '../../domain/kinds';
import { brickPath, hashSeed } from '../../domain/rockpile';
import type { SkillView } from '../../domain/model';
import { useEntered } from '../../hooks/useEntered';
import { useI18n } from '../../i18n/I18nProvider';
import { GUIDES } from '../../i18n/guides';
import { CloseIcon } from '../common/Icons';

interface Props {
  skills: SkillView[];
  onClose: () => void;
}

type TabKey = 'graph' | 'matrix';

/** 最多画这么多组，按安装份数降序取 */
const MAX_CLUSTERS = 12;
const W = 1000;
const H = 640;
/** 画布底部多留的空白：最后一行分组的名字胶囊画在格子底边，不留白会被裁掉 */
const PAD_B = 36;
const TONE_CYCLE: Tone[] = ['coral', 'blue', 'mint', 'lilac', 'orange', 'sun', 'slate'];

/** tooltip 里最多列几处副本，其余折叠成「另 N 处」 */
const TIP_ROWS = 6;

/** /Users/xxx/... 缩成 ~/... */
function shortHome(p: string): string {
  const m = p.split('/');
  return (m[1] === 'Users' || m[1] === 'home') && m.length > 3 ? ['~', ...m.slice(3)].join('/') : p;
}

/** 路径太长时在中间用省略号，头（哪个目录）和尾（哪个 skill）都保留，让整条链接看得出来 */
function midEllipsis(p: string, max = 46): string {
  if (p.length <= max) return p;
  const keep = max - 1;
  const head = Math.ceil(keep * 0.45);
  return `${p.slice(0, head)}…${p.slice(p.length - (keep - head))}`;
}

interface ClusterNode {
  x: number;
  y: number;
  path: string;
  agent: string;
}

interface Cluster {
  key: string;
  name: string;
  tone: Tone;
  nodes: ClusterNode[];
  cx: number;
  cy: number;
  haloR: number;
  nodeR: number;
  keep: string;
}

/** 把 /api/hub/plan 的分组摆成「柔光分组 + 散落节点」布局：按格子摆分组中心，组内节点均匀撒在一个圆上，用分组名做种子让布局稳定可复现。 */
function layoutClusters(groups: HubGroup[]): Cluster[] {
  const picked = groups
    .filter((g) => g.writable.length + g.readonly.length > 1)
    .sort((a, b) => b.writable.length + b.readonly.length - (a.writable.length + a.readonly.length))
    .slice(0, MAX_CLUSTERS);
  if (picked.length === 0) return [];

  const cols = Math.min(4, Math.max(1, Math.ceil(Math.sqrt(picked.length))));
  const rows = Math.ceil(picked.length / cols);
  const cellW = W / cols;
  const cellH = H / rows;

  return picked.map((g, i) => {
    const copies = [...g.writable, ...g.readonly];
    const n = copies.length;
    const col = i % cols;
    const row = Math.floor(i / cols);
    const cx = cellW * col + cellW / 2;
    const cy = cellH * row + cellH / 2;
    const haloR = Math.min(cellW, cellH) * 0.46;
    const nodeR = haloR * 0.58;
    const seed = hashSeed(g.name);
    const nodes: ClusterNode[] = copies.map((c, k) => {
      const jitter = ((seed + k * 97) % 1000) / 1000;
      const a = (k / n) * Math.PI * 2 + jitter * 0.5;
      return { x: cx + Math.cos(a) * nodeR, y: cy + Math.sin(a) * nodeR, path: c.path, agent: c.agent };
    });
    return { key: g.name, name: g.name, tone: TONE_CYCLE[i % TONE_CYCLE.length], nodes, cx, cy, haloR, nodeR, keep: g.target };
  });
}

/** 把 skills 按来源目录分组，统计各目录下每类问题 + 健康的数量，取合计最高的若干目录。 */
function buildMatrix(skills: SkillView[]) {
  const bySource = new Map<string, SkillView[]>();
  skills.forEach((s) => {
    const list = bySource.get(s.source) ?? [];
    list.push(s);
    bySource.set(s.source, list);
  });
  const rows = [...bySource.entries()].map(([source, list]) => {
    const counts = KINDS.map((k) => list.filter((s) => s.kinds.includes(k)).length);
    const healthy = list.filter((s) => s.kinds.length === 0).length;
    return { source, counts: [...counts, healthy], total: list.length };
  });
  rows.sort((a, b) => b.total - a.total);
  return rows.slice(0, 12);
}

/** 估算一段文字的宽度（SVG 里没法自动撑开背景）：拉丁字符和 CJK 各取经验宽度 */
function textW(s: string, latin: number, cjk: number): number {
  let w = 0;
  for (const ch of s) w += ch.charCodeAt(0) > 255 ? cjk : latin;
  return w;
}

/** 名字超过这个长度就截断；完整名字在悬浮提示里 */
const CHIP_NAME_MAX = 26;

/** 图谱里每组下面的名字胶囊：宽度按文字估算，名字靠左、计数靠右，避免文字溢出胶囊 */
function Chip({ name, count }: { name: string; count: string }) {
  const label = name.length > CHIP_NAME_MAX ? `${name.slice(0, CHIP_NAME_MAX - 1)}\u2026` : name;
  const nameW = textW(label, 6.8, 11.5);
  const countW = textW(count, 6.4, 6.4);
  const pad = 14;
  const gap = 8;
  const w = pad * 2 + nameW + gap + countW;
  const x0 = -w / 2;
  return (
    <>
      <rect className="ugd-chip-bg" x={x0} y={-15} width={w} height={30} rx={14} />
      <text className="ugd-chip-tx" x={x0 + pad} y={4} textAnchor="start">
        {label}
      </text>
      <text className="ugd-chip-n" x={x0 + w - pad} y={4} textAnchor="end">
        {count}
      </text>
    </>
  );
}

const HEALTH_TONE_C = 'var(--mint)';
const HEALTH_TONE_S = 'var(--mint-s)';
const TONE_VAR: Record<Kind, [string, string]> = {
  sec: ['var(--coral)', 'var(--coral-s)'],
  hid: ['var(--rose)', 'var(--rose-s)'],
  fm: ['var(--teal)', 'var(--teal-s)'],
  name: ['var(--indigo)', 'var(--indigo-s)'],
  brk: ['var(--orange)', 'var(--orange-s)'],
  weak: ['var(--blue)', 'var(--blue-s)'],
  unk: ['var(--slate)', 'var(--slate-s)'],
  out: ['var(--sun)', 'var(--sun-s)'],
  dup: ['var(--lilac)', 'var(--lilac-s)'],
};

/** 「419 个技能使用情况」卡片展开抽屉：关系图谱（多份安装的柔光分组图，治理前/治理后切换，悬浮显示治理建议）+ 矩阵图（来源 x 问题矩阵）。 */
export function UsageGraphDrawer({ skills, onClose }: Props) {
  const { t, lang } = useI18n();
  const entered = useEntered();
  const panel = useRef<HTMLElement>(null);
  const graphWrap = useRef<HTMLDivElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);

  const [tab, setTab] = useState<TabKey>('graph');
  // 有缓存就直接用（秒开），挂载后再静默刷新
  const [groups, setGroups] = useState<HubGroup[] | null>(() => peekHubPlan()?.groups ?? null);
  const [failed, setFailed] = useState(false);
  const [showAfter, setShowAfter] = useState(false);
  // 悬浮中的组：只高亮它自己，其他组保持原样（不变灰）
  const [hoverKey, setHoverKey] = useState<string | null>(null);
  const [tip, setTip] = useState<{ x: number; y: number; cluster: Cluster } | null>(null);

  useEffect(() => {
    panel.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    let alive = true;
    loadHubPlan()
      .then((plan) => {
        if (alive) setGroups(plan.groups);
      })
      .catch(() => {
        if (alive && !peekHubPlan()) setFailed(true);
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  // tooltip 挂在 body 下，按实际尺寸定位：默认在鼠标右下，放不下就翻到左边/上移，不出屏
  useLayoutEffect(() => {
    const el = tipRef.current;
    if (!tip || !el) return;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    const m = 8;
    const g = 16;
    let left = tip.x + g;
    if (left + w > window.innerWidth - m) left = tip.x - g - w;
    let top = tip.y + g;
    if (top + h > window.innerHeight - m) top = window.innerHeight - h - m;
    el.style.left = `${Math.max(m, left)}px`;
    el.style.top = `${Math.max(m, top)}px`;
  }, [tip]);

  const clusters = useMemo(() => layoutClusters(groups ?? []), [groups]);
  const matrix = useMemo(() => buildMatrix(skills), [skills]);

  const onGraphMove = (e: ReactMouseEvent<SVGSVGElement>) => {
    const target = (e.target as Element).closest('[data-c]');
    const key = target?.getAttribute('data-c') ?? null;
    setHoverKey(key);
    if (!key) {
      setTip(null);
      return;
    }
    const cluster = clusters.find((c) => c.key === key);
    if (!cluster) {
      setTip(null);
      return;
    }
    setTip({ x: e.clientX, y: e.clientY, cluster });
  };

  const tc = tip?.cluster;
  const rows = tc ? tc.nodes.map((n) => midEllipsis(shortHome(n.path))) : [];
  const extra = tc ? Math.max(0, tc.nodes.length - TIP_ROWS) : 0;
  const tipNode =
    tip && tc
      ? createPortal(
          <div ref={tipRef} role="tooltip" className={`tip on sk-tip is-hint kv-tip t-${tc.tone}`}>
            <div className="tn">
              <i className="dc" />
              {tc.name}
            </div>
            <div className="ts">{showAfter ? `${tc.nodes.length} \u2192 1` : t('ugd.tip.count', { n: tc.nodes.length })}</div>
            {!showAfter && (
              <ul className="tl">
                {tc.nodes.slice(0, TIP_ROWS).map((n, i) => (
                  <li key={i}>
                    <span>{rows[i]}</span>
                    <em>{n.agent}</em>
                  </li>
                ))}
                {extra > 0 && <li className="more">{t('ugd.tip.more', { n: extra })}</li>}
              </ul>
            )}
            <div className="tf">
              <div className="th">{showAfter ? t('ugd.tip.doneH') : t('ugd.tip.adviceH')}</div>
              <label>{showAfter ? t('ugd.tip.canonL') : t('ugd.tip.keepL')}</label>
              <em>{midEllipsis(shortHome(tc.keep), 40)}</em>
              <label>{showAfter ? t('ugd.tip.linkedL') : t('ugd.tip.linkL')}</label>
              <em>{t('ugd.tip.linkVal', { n: tc.nodes.length - 1 })}</em>
            </div>
          </div>,
          document.body,
        )
      : null;

  // 挂到 body：卡片带 pop 入场动画（transform），会让 position:fixed 的弹层只相对卡片定位
  return createPortal(
    <>
      <div className={entered ? 'scrim on' : 'scrim'} onClick={onClose} />
      <aside
        ref={panel}
        className={`ugd${entered ? ' on' : ''} t-blue`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="ugdT"
        tabIndex={-1}
      >
        <header className="wh">
          <div>
            <h3 id="ugdT">{t('ugd.title')}</h3>
          </div>
          <button type="button" className="wx" aria-label={t('usage.close')} onClick={onClose}>
            <CloseIcon />
          </button>
        </header>

        <div className="wseg ugd-tabs">
          <button type="button" className={tab === 'graph' ? 'on' : ''} onClick={() => setTab('graph')}>
            {t('ugd.tabGraph')}
          </button>
          <button type="button" className={tab === 'matrix' ? 'on' : ''} onClick={() => setTab('matrix')}>
            {t('ugd.tabMatrix')}
          </button>
        </div>

        <div className="ugd-body">
          {tab === 'graph' ? (
            !groups ? (
              <div className="ugd-empty">{failed ? t('ugd.loadFail') : t('ugd.loading')}</div>
            ) : clusters.length === 0 ? (
              <div className="ugd-empty">{t('ugd.empty.graph')}</div>
            ) : (
              <>
                <div className="ugd-gh">
                  <b>{t('ugd.graph.h', { n: clusters.length })}</b>
                  <div className="wseg">
                    <button type="button" className={showAfter ? '' : 'on'} onClick={() => setShowAfter(false)}>
                      {t('ugd.before')}
                    </button>
                    <button type="button" className={showAfter ? 'on' : ''} onClick={() => setShowAfter(true)}>
                      {t('ugd.after')}
                    </button>
                  </div>
                </div>
                <div className="ugd-graph-wrap" ref={graphWrap}>
                  <svg
                    viewBox={`0 0 ${W} ${H + PAD_B}`}
                    onMouseMove={onGraphMove}
                    onMouseLeave={() => {
                      setHoverKey(null);
                      setTip(null);
                    }}
                  >
                    <defs>
                      {TONE_CYCLE.map((tn) => (
                        <radialGradient key={tn} id={`ugd-halo-${tn}`} cx="50%" cy="50%" r="55%">
                          <stop offset="0%" stopColor={`var(--${tn})`} stopOpacity=".3" />
                          <stop offset="100%" stopColor={`var(--${tn})`} stopOpacity="0" />
                        </radialGradient>
                      ))}
                    </defs>
                    {clusters.map((c) => {
                      return (
                        <g key={c.key} data-c={c.key} className={`ugd-cluster${hoverKey === c.key ? ' hot' : ''}`}>
                          <ellipse
                            className="ugd-halo"
                            cx={c.cx}
                            cy={c.cy}
                            rx={c.haloR}
                            ry={c.haloR * 0.72}
                            fill={`url(#ugd-halo-${c.tone})`}
                            opacity={showAfter ? 0.4 : 0.55}
                          />
                          {!showAfter ? (
                            <>
                              <g className="ugd-link">
                                {c.nodes.map((p, i) => {
                                  const q = c.nodes[(i + 1) % c.nodes.length];
                                  return (
                                    <path
                                      key={i}
                                      className="ugd-link"
                                      stroke={`var(--${c.tone})`}
                                      opacity={0.5}
                                      d={`M${p.x},${p.y} L${q.x},${q.y}`}
                                    />
                                  );
                                })}
                              </g>
                              {c.nodes.map((p, i) => (
                                <path
                                  key={i}
                                  className="ugd-node-src"
                                  d={brickPath(p.x, p.y, 15, hashSeed(`${c.key}:${i}`))}
                                  fill={`var(--${c.tone}-s)`}
                                  stroke={`var(--${c.tone})`}
                                  strokeLinejoin="round"
                                />
                              ))}
                            </>
                          ) : (
                            <>
                              <g className="ugd-link">
                                {c.nodes.map((p, i) => (
                                  <path
                                    key={i}
                                    className="ugd-link"
                                    stroke={`var(--${c.tone})`}
                                    opacity={0.5}
                                    d={`M${p.x},${p.y} L${c.cx},${c.cy}`}
                                  />
                                ))}
                              </g>
                              {c.nodes.map((p, i) => (
                                <path
                                  key={i}
                                  className="ugd-node-src"
                                  d={brickPath(p.x, p.y, 8.5, hashSeed(`${c.key}:${i}`))}
                                  fill={`var(--${c.tone}-s)`}
                                  stroke={`var(--${c.tone})`}
                                  strokeLinejoin="round"
                                />
                              ))}
                              <path
                                className="ugd-node-main"
                                d={brickPath(c.cx, c.cy, Math.max(18, c.nodeR * 0.5) * 1.1, hashSeed(`${c.key}:main`))}
                                fill={`var(--${c.tone})`}
                                stroke={`var(--${c.tone})`}
                                strokeLinejoin="round"
                              />
                              <text className="ugd-node-main-txt" x={c.cx} y={c.cy + 1}>
                                {t('ugd.canonical')}
                              </text>
                            </>
                          )}
                          <g transform={`translate(${c.cx},${c.cy + c.haloR * 0.72 + 22})`}>
                            <Chip name={c.name} count={showAfter ? `${c.nodes.length}\u21921` : `\u00d7${c.nodes.length}`} />
                          </g>
                        </g>
                      );
                    })}
                  </svg>
                </div>
                <div className="ugd-legend">
                  <span>
                    <i style={{ background: 'var(--slate-s)', border: '1.4px solid var(--slate)' }} />
                    {t('ugd.legend.scattered')}
                  </span>
                  <span>{t('ugd.legend.link')}</span>
                  <span>
                    <i style={{ background: 'var(--blue)' }} />
                    {t('ugd.legend.main')}
                  </span>
                  <span>{t('ugd.legend.halo')}</span>
                </div>
              </>
            )
          ) : (
            <div className="ugd-mx">
              <div className="ugd-mx-h">
                <b>{t('ugd.matrix.h')}</b>
              </div>
              <table>
                <thead>
                  <tr>
                    <th className="row">{t('ugd.col.source')}</th>
                    {KINDS.map((k) => (
                      <th key={k} style={{ color: TONE_VAR[k][0] }}>
                        {GUIDES[k][lang].title}
                      </th>
                    ))}
                    <th style={{ color: HEALTH_TONE_C }}>{t('ugd.health')}</th>
                    <th>{t('ugd.col.total')}</th>
                  </tr>
                </thead>
                <tbody>
                  {matrix.map((row) => {
                    const mx = Math.max(...row.counts, 1);
                    return (
                      <tr key={row.source}>
                        <th className="row" title={row.source}>
                          {row.source}
                        </th>
                        {row.counts.map((v, i) => {
                          const isHealth = i === row.counts.length - 1;
                          const [, s] = isHealth ? [HEALTH_TONE_C, HEALTH_TONE_S] : TONE_VAR[KINDS[i] as Kind];
                          const bg = v === 0 ? 'var(--slate-s)' : s;
                          const alpha = v === 0 ? 1 : 0.25 + 0.75 * (v / mx);
                          return (
                            <td key={i} className={v === 0 ? 'zero' : ''} style={{ background: bg, opacity: alpha }}>
                              {v || '\u2014'}
                            </td>
                          );
                        })}
                        <td className="tot">{row.total}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </aside>
      {tipNode}
    </>,
    document.body,
  );
}
