import { useEffect, useMemo, useRef, useState } from 'react';
import type { MouseEvent as ReactMouseEvent } from 'react';
import { lynxApi } from '../../api/client';
import type { HubGroup } from '../../api/types';
import type { Kind, Tone } from '../../domain/kinds';
import { KINDS } from '../../domain/kinds';
import { hashSeed } from '../../domain/rockpile';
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
const W = 820;
const H = 420;
const TONE_CYCLE: Tone[] = ['coral', 'blue', 'mint', 'lilac', 'orange', 'sun', 'slate'];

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

const HEALTH_TONE_C = 'var(--mint)';
const HEALTH_TONE_S = 'var(--mint-s)';
const TONE_VAR: Record<Kind, [string, string]> = {
  sec: ['var(--coral)', 'var(--coral-s)'],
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

  const [tab, setTab] = useState<TabKey>('graph');
  const [groups, setGroups] = useState<HubGroup[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [showAfter, setShowAfter] = useState(false);
  const [hoverKey, setHoverKey] = useState<string | null>(null);
  const [tip, setTip] = useState<{ x: number; y: number; cluster: Cluster } | null>(null);

  useEffect(() => {
    panel.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    let alive = true;
    lynxApi
      .hubPlan()
      .then((plan) => {
        if (alive) setGroups(plan.groups);
      })
      .catch(() => {
        if (alive) setFailed(true);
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

  const clusters = useMemo(() => layoutClusters(groups ?? []), [groups]);
  const matrix = useMemo(() => buildMatrix(skills), [skills]);

  const onGraphMove = (e: ReactMouseEvent<SVGSVGElement>) => {
    const box = graphWrap.current?.getBoundingClientRect();
    const target = (e.target as Element).closest('[data-c]');
    const key = target?.getAttribute('data-c') ?? null;
    setHoverKey(key);
    if (!box || !key) {
      setTip(null);
      return;
    }
    const cluster = clusters.find((c) => c.key === key);
    if (!cluster) {
      setTip(null);
      return;
    }
    setTip({ x: e.clientX - box.left, y: e.clientY - box.top, cluster });
  };

  return (
    <>
      <div className={entered ? 'scrim on' : 'scrim'} onClick={onClose} />
      <aside
        ref={panel}
        className={`ugd${entered ? ' on' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="ugdT"
        tabIndex={-1}
      >
        <header className="ugd-head">
          <h3 id="ugdT">{t('ugd.title')}</h3>
          <button type="button" className="ugd-x" aria-label={t('usage.close')} onClick={onClose}>
            <CloseIcon />
          </button>
        </header>

        <div className="ugd-tabs">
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
                  <div className="ugd-wseg">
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
                    viewBox={`0 0 ${W} ${H}`}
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
                      const dim = hoverKey !== null && hoverKey !== c.key;
                      return (
                        <g key={c.key} data-c={c.key} className={`ugd-cluster${dim ? ' dim' : ''}`}>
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
                                <circle
                                  key={i}
                                  className="ugd-node-src"
                                  cx={p.x}
                                  cy={p.y}
                                  r={13}
                                  fill={`var(--${c.tone}-s)`}
                                  stroke={`var(--${c.tone})`}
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
                                <circle
                                  key={i}
                                  className="ugd-node-src"
                                  cx={p.x}
                                  cy={p.y}
                                  r={7}
                                  fill={`var(--${c.tone}-s)`}
                                  stroke={`var(--${c.tone})`}
                                />
                              ))}
                              <circle
                                className="ugd-node-main"
                                cx={c.cx}
                                cy={c.cy}
                                r={Math.max(18, c.nodeR * 0.5)}
                                fill={`var(--${c.tone})`}
                                stroke={`var(--${c.tone})`}
                              />
                              <text className="ugd-node-main-txt" x={c.cx} y={c.cy + 1}>
                                {t('ugd.canonical')}
                              </text>
                            </>
                          )}
                          <g transform={`translate(${c.cx},${c.cy + c.haloR * 0.72 + 22})`}>
                            <rect className="ugd-chip-bg" x={-56} y={-15} width={112} height={30} rx={14} />
                            <text className="ugd-chip-tx" x={-10} y={4} textAnchor="middle">
                              {c.name}
                            </text>
                            <text className="ugd-chip-n" x={38} y={4} textAnchor="middle">
                              {showAfter ? `${c.nodes.length}\u21921` : `\u00d7${c.nodes.length}`}
                            </text>
                          </g>
                        </g>
                      );
                    })}
                  </svg>
                  {tip && (
                    <div className="ugd-tip show" style={{ left: Math.min(tip.x + 14, W - 250), top: Math.min(tip.y + 14, H - 140) }}>
                      <h4>
                        <i style={{ background: `var(--${tip.cluster.tone})` }} />
                        {tip.cluster.name}
                      </h4>
                      <div className="ugd-tip-tc">
                        {showAfter ? t('ugd.tip.keep', { path: tip.cluster.keep }) : t('ugd.tip.count', { n: tip.cluster.nodes.length })}
                      </div>
                      <ul>
                        {showAfter ? (
                          <li>{tip.cluster.keep}</li>
                        ) : (
                          tip.cluster.nodes.map((n, i) => (
                            <li key={i}>
                              {n.path} · {n.agent}
                            </li>
                          ))
                        )}
                      </ul>
                      <div className="ugd-tip-suggest">
                        <b>{showAfter ? t('ugd.tip.doneLabel') : t('ugd.tip.suggestLabel')}</b>
                        {showAfter
                          ? t('ugd.tip.doneText', { n: tip.cluster.nodes.length - 1 })
                          : t('ugd.tip.suggestText', { path: tip.cluster.keep, n: tip.cluster.nodes.length - 1 })}
                      </div>
                    </div>
                  )}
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
    </>
  );
}
