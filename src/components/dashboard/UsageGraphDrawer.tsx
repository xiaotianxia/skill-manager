import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useDialog } from '../../hooks/useDialog';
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
import { lynxApi } from '../../api/client';
import { errorText } from '../../utils/errorText';
import { useToast } from '../common/Toast';
import { FolderIcon as LocFolderIcon } from '../wizard/Locs';

interface Props {
  skills: SkillView[];
  onClose: () => void;
  /** 跳到「待处理」里的多份安装卡片，并定位到这个技能 */
  onGoHub?: (name: string) => void;
}

type TabKey = 'graph' | 'matrix';

/** 最多画这么多组，按安装份数降序取 */
/** 图谱最多按这么多行撑满画布高度；超过后每行高度不再缩小，改为纵向滚动 */
const FIT_ROWS = 3;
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
  /** 属于 versions 里的第几个版本 */
  vi: number;
}

interface ClusterVersion {
  /** v1.4.0；没写版本号就用 #内容hash前4位 */
  label: string;
  count: number;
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
  /** 同名但内容不同的版本数 > 1 */
  conflict: boolean;
  shared: boolean;
  /** 同名的各个版本（建议保留的排最前） */
  versions: ClusterVersion[];
  /** 建议保留的依据：version 版本号最高 / mtime 修改最新 / 空 = 没有建议 */
  rec: 'version' | 'mtime' | '';
}

/** 把 /api/hub/plan 的分组摆成「柔光分组 + 散落节点」布局：同名的分组（多份安装 + 同名不同内容的各个版本）合成一组，
 * 按格子摆分组中心，组内节点均匀撒在一个圆上（同一版本的节点挨在一起），用分组名做种子让布局稳定可复现。 */
function layoutClusters(groups: HubGroup[], only?: ReadonlySet<string>): Cluster[] {
  const byName = new Map<string, HubGroup[]>();
  for (const g of groups) {
    if (g.writable.length === 0) continue;
    byName.set(g.name, [...(byName.get(g.name) ?? []), g]);
  }
  const size = (vs: HubGroup[]) => vs.reduce((n, g) => n + g.writable.length, 0);
  const all = [...byName.entries()].sort((a, b) => size(b[1]) - size(a[1]));
  const toneOf = new Map(all.map(([name], i) => [name, i] as const));
  const picked = only ? all.filter(([name]) => only.has(name)) : all;
  if (picked.length === 0) return [];

  const { cols, cellW, cellH } = gridShape(picked.length);

  return picked.map(([name, found], i) => {
    // 建议保留的版本排最前，其余按修改时间新的在前
    const vs = [...found].sort((a, b) => Number(b.recommended) - Number(a.recommended) || b.mtime - a.mtime);
    const labels = vs.map((g) => (g.version ? `v${g.version}` : `#${g.content_hash.slice(0, 4)}`));
    const versions: ClusterVersion[] = vs.map((g, k) => ({
      label: labels.filter((l) => l === labels[k]).length > 1 ? `${labels[k]} #${g.content_hash.slice(0, 4)}` : labels[k],
      count: g.writable.length,
    }));
    const copies = vs.flatMap((g, vi) => g.writable.map((c) => ({ c, vi })));
    const n = copies.length;
    const col = i % cols;
    const row = Math.floor(i / cols);
    const cx = cellW * col + cellW / 2;
    const cy = cellH * row + cellH / 2;
    const haloR = Math.min(cellW, cellH) * 0.46;
    const nodeR = haloR * 0.58;
    const seed = hashSeed(name);
    const nodes: ClusterNode[] = copies.map(({ c, vi }, k) => {
      const jitter = ((seed + k * 97) % 1000) / 1000;
      const a = (k / n) * Math.PI * 2 + jitter * 0.5;
      return { x: cx + Math.cos(a) * nodeR, y: cy + Math.sin(a) * nodeR, path: c.path, agent: c.agent, vi };
    });
    const rec = vs.find((g) => g.recommended)?.reason ?? '';
    return {
      key: name,
      name,
      tone: TONE_CYCLE[(toneOf.get(name) ?? i) % TONE_CYCLE.length],
      nodes,
      cx,
      cy,
      haloR,
      nodeR,
      keep: vs[0].target,
      conflict: vs.length > 1,
      shared: vs[0].shared,
      versions,
      rec,
    };
  });
}

/** 同一版本的节点首尾相连成一圈；不同版本之间不连线 */
function ringSegs(c: Cluster): [ClusterNode, ClusterNode][] {
  const segs: [ClusterNode, ClusterNode][] = [];
  c.versions.forEach((_, vi) => {
    const ns = c.nodes.filter((x) => x.vi === vi);
    if (ns.length < 2) return;
    ns.forEach((p, i) => {
      if (ns.length === 2 && i === 1) return;
      segs.push([p, ns[(i + 1) % ns.length]]);
    });
  });
  return segs;
}

/** 分组网格的形状：最多 4 列；不超过 FIT_ROWS 行时撑满画布高度，更多行时每行高度固定，总高度随行数增长（外层滚动） */
function gridShape(n: number) {
  const cols = Math.min(4, Math.max(1, Math.ceil(Math.sqrt(n))));
  const rows = Math.max(1, Math.ceil(n / cols));
  const cellW = W / cols;
  const cellH = H / Math.min(rows, FIT_ROWS);
  return { cols, rows, cellW, cellH, height: cellH * rows };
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
function Chip({ name, count, tag }: { name: string; count: string; tag?: string }) {
  const label = name.length > CHIP_NAME_MAX ? `${name.slice(0, CHIP_NAME_MAX - 1)}\u2026` : name;
  const full = tag ? `${label} #${tag}` : label;
  const nameW = textW(full, 6.8, 11.5);
  const countW = textW(count, 6.4, 6.4);
  const pad = 14;
  const gap = 8;
  const w = pad * 2 + nameW + gap + countW;
  const x0 = -w / 2;
  return (
    <g className="ugd-chip">
      <rect className="ugd-chip-bg" x={x0} y={-15} width={w} height={30} rx={14} />
      <text className="ugd-chip-tx" x={x0 + pad} y={4} textAnchor="start">
        {full}
      </text>
      <text className="ugd-chip-n" x={x0 + w - pad} y={4} textAnchor="end">
        {count}
      </text>
    </g>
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
  use: ['var(--sand)', 'var(--sand-s)'],
  out: ['var(--sun)', 'var(--sun-s)'],
  dup: ['var(--lilac)', 'var(--lilac-s)'],
};

/** 「419 个技能使用情况」卡片展开抽屉：关系图谱（多份安装的柔光分组图，治理前/治理后切换，悬停高亮、点击分组弹出治理建议）+ 矩阵图（来源 x 问题矩阵）。 */
export function UsageGraphDrawer({ skills, onClose, onGoHub }: Props) {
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
  // 按技能名搜索：匹配的分组保持高亮，其余变淡
  const [query, setQuery] = useState('');
  const cursor = useRef(0);
  // 悬浮中的组：只高亮它自己，其他组保持原样（不变灰）
  const [hoverKey, setHoverKey] = useState<string | null>(null);
  const [tip, setTip] = useState<{ x: number; y: number; cluster: Cluster } | null>(null);
  const toast = useToast();
  // 正在打开的副本路径：防止连点
  const [opening, setOpening] = useState<string | null>(null);
  /** 在文件管理器里打开某处副本：引擎只放行收拢候选里出现过的安装位置 */
  const openPath = (path: string) => {
    if (opening) return;
    setOpening(path);
    lynxApi
      .hubOpen(path)
      .catch((err) => toast(t('hm.tip.fail', { why: errorText(err, t) })))
      .finally(() => setOpening(null));
  };

  // Esc：详情卡片开着时先收卡片，再按一次才关抽屉
  useDialog(panel, () => {
    if (tip) setTip(null);
    else onClose();
  });

  // 详情卡片按点击位置固定：点卡片和分组以外的地方、窗口缩放、内容滚动都收起（滚动后位置会对不上）
  useEffect(() => {
    if (!tip) return;
    const close = () => setTip(null);
    const onDown = (e: MouseEvent) => {
      const el = e.target instanceof Element ? e.target : null;
      if (!el || tipRef.current?.contains(el) || el.closest('[data-c]')) return;
      close();
    };
    const onScroll = (e: Event) => {
      if (tipRef.current && e.target instanceof Node && tipRef.current.contains(e.target)) return;
      close();
    };
    document.addEventListener('mousedown', onDown, true);
    window.addEventListener('resize', close);
    window.addEventListener('scroll', onScroll, true);
    return () => {
      document.removeEventListener('mousedown', onDown, true);
      window.removeEventListener('resize', close);
      window.removeEventListener('scroll', onScroll, true);
    };
  }, [tip]);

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


  // tooltip 挂在 body 下，按实际尺寸定位：默认在指针左上角，放不下才翻到右边/下方，不出屏
  useLayoutEffect(() => {
    const el = tipRef.current;
    if (!tip || !el) return;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    const m = 8;
    const g = 12;
    // 固定出现在指针左上角，不挡指针右下方向的操作；左边 / 上边放不下时才翻到右边 / 下方
    let left = tip.x - g - w;
    if (left < m) left = tip.x + g;
    let top = tip.y - g - h;
    if (top < m) top = tip.y + g;
    left = Math.min(Math.max(m, left), window.innerWidth - w - m);
    top = Math.min(Math.max(m, top), window.innerHeight - h - m);
    el.style.left = `${left}px`;
    el.style.top = `${top}px`;
  }, [tip]);

  const clusters = useMemo(() => layoutClusters(groups ?? []), [groups]);
  const q = query.trim().toLowerCase();
  const matches = useMemo(
    () => (q ? clusters.filter((c) => c.name.toLowerCase().includes(q)).map((c) => c.key) : []),
    [clusters, q],
  );
  // 搜索时只留命中的分组，并按命中数量重新排布铺满画布；没有搜索词就是完整图谱
  const visible = useMemo(() => (q ? layoutClusters(groups ?? [], new Set(matches)) : clusters), [groups, q, matches, clusters]);

  /** 分组多到图谱区域出现滚动条时，把某一组滚到可视区中间 */
  const scrollToCluster = (key: string) => {
    const wrap = graphWrap.current;
    const svg = wrap?.querySelector('svg');
    const c = visible.find((x) => x.key === key);
    if (!wrap || !svg || !c) return;
    const k = svg.getBoundingClientRect().width / W;
    wrap.scrollTo({ top: Math.max(0, c.cy * k - wrap.clientHeight / 2), behavior: 'smooth' });
  };
  const onSearch = (value: string) => {
    setQuery(value);
    setTip(null);
    cursor.current = 0;
    setHoverKey(null);
    graphWrap.current?.scrollTo({ top: 0 });
  };
  /** Enter 跳到下一个匹配项，Shift+Enter 跳到上一个 */
  const jumpMatch = (dir: 1 | -1) => {
    if (matches.length === 0) return;
    cursor.current = (cursor.current + dir + matches.length) % matches.length;
    scrollToCluster(matches[cursor.current]);
  };
  const matrix = useMemo(() => buildMatrix(skills), [skills]);

  const clusterAt = (e: ReactMouseEvent<SVGSVGElement>) => {
    const key = (e.target as Element).closest('[data-c]')?.getAttribute('data-c');
    return key ? visible.find((c) => c.key === key) : undefined;
  };
  // 悬停只高亮分组（名字胶囊稍放大），不弹任何东西，鼠标怎么移都不挡
  const onGraphMove = (e: ReactMouseEvent<SVGSVGElement>) => setHoverKey(clusterAt(e)?.key ?? null);
  // 点分组才弹出详情卡片，固定在点击位置；再点同一组或点空白处收起，点别的组换成那一组
  const onGraphClick = (e: ReactMouseEvent<SVGSVGElement>) => {
    const cluster = clusterAt(e);
    setTip((prev) => (!cluster || prev?.cluster === cluster ? null : { x: e.clientX, y: e.clientY, cluster }));
  };

  const tc = tip?.cluster;
  const rows = tc ? tc.nodes.map((n) => midEllipsis(shortHome(n.path))) : [];
  const extra = tc ? Math.max(0, tc.nodes.length - TIP_ROWS) : 0;
  const advice = tc ? (tc.rec === 'version' ? t('ugd.tip.keepHigh') : tc.rec === 'mtime' ? t('ugd.tip.keepNewest') : t('ugd.tip.keepManual')) : '';
  const tipNode =
    tip && tc
      ? createPortal(
          <div
            ref={tipRef}
            role="dialog"
            aria-label={tc.name}
            className={`tip on sk-tip is-hint kv-tip kv-card t-${tc.tone}`}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="tn">
              <i className="dc" />
              {tc.name}
              {tc.conflict && <small className="kv-var">{tc.versions.map((v) => v.label).join(' · ')}</small>}
            </div>
            <div className="ts">{showAfter ? `${tc.nodes.length} \u2192 1` : t('ugd.tip.count', { n: tc.nodes.length })}</div>
            {!showAfter && (
              <ul className="tl">
                {tc.nodes.slice(0, TIP_ROWS).map((n, i) => (
                  <li key={i}>
                    <button
                      type="button"
                      className="kv-o"
                      title={t('hm.tip.open')}
                      aria-label={`${t('hm.tip.open')}: ${n.path}`}
                      disabled={opening === n.path}
                      onClick={() => openPath(n.path)}
                    >
                      <LocFolderIcon />
                    </button>
                    <span title={n.path}>{rows[i]}</span>
                    <em>{tc.conflict ? tc.versions[n.vi].label : n.agent}</em>
                  </li>
                ))}
                {extra > 0 && <li className="more">{t('ugd.tip.more', { n: extra })}</li>}
              </ul>
            )}
            <div className="tf">
              <div className="th">{showAfter ? t('ugd.tip.doneH') : t('ugd.tip.adviceH')}</div>
              {tc.shared ? <p className="tc">{t('hm.shared')}</p> : tc.conflict ? (
                <p className="tc">{advice}</p>
              ) : (
                <>
                  <label>{showAfter ? t('ugd.tip.canonL') : t('ugd.tip.keepL')}</label>
                  <em>{midEllipsis(shortHome(tc.keep), 40)}</em>
                  <label>{showAfter ? t('ugd.tip.linkedL') : t('ugd.tip.linkL')}</label>
                  <em>{t('ugd.tip.linkVal', { n: tc.nodes.length - 1 })}</em>
                </>
              )}
              {onGoHub && (
                <button type="button" className="kv-go" onClick={() => onGoHub(tc.name)}>
                  {t('ugd.tip.goHub')}
                </button>
              )}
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
                  <b>
                    {t('ugd.graph.h', { n: clusters.length })}
                    <small className="ugd-hint">{t('ugd.graph.hint')}</small>
                  </b>
                  <div className="ugd-search">
                    <input
                      type="search"
                      value={query}
                      placeholder={t('ugd.search.ph')}
                      aria-label={t('ugd.search.ph')}
                      onChange={(e) => onSearch(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          jumpMatch(e.shiftKey ? -1 : 1);
                        } else if (e.key === 'Escape' && query) {
                          // 有搜索词时 Esc 只清空搜索，不关抽屉
                          e.preventDefault();
                          e.stopPropagation();
                          onSearch('');
                        }
                      }}
                    />
                    {q && <em>{matches.length ? t('ugd.search.count', { n: matches.length }) : t('ugd.search.none')}</em>}
                  </div>
                  <div className="wseg">
                    <button type="button" className={showAfter ? '' : 'on'} onClick={() => setShowAfter(false)}>
                      {t('ugd.before')}
                    </button>
                    <button type="button" className={showAfter ? 'on' : ''} onClick={() => setShowAfter(true)}>
                      {t('ugd.after')}
                    </button>
                  </div>
                </div>
                <div className={`ugd-graph-wrap${visible.length > FIT_ROWS * 4 ? ' is-scroll' : ''}`} ref={graphWrap}>
                  <svg
                    viewBox={`0 0 ${W} ${gridShape(visible.length).height + PAD_B}`}
                    onMouseMove={onGraphMove}
                    onMouseLeave={() => setHoverKey(null)}
                    onClick={onGraphClick}
                  >
                    <defs>
                      {TONE_CYCLE.map((tn) => (
                        <radialGradient key={tn} id={`ugd-halo-${tn}`} cx="50%" cy="50%" r="55%">
                          <stop offset="0%" stopColor={`var(--${tn})`} stopOpacity=".3" />
                          <stop offset="100%" stopColor={`var(--${tn})`} stopOpacity="0" />
                        </radialGradient>
                      ))}
                    </defs>
                    {visible.map((c) => {
                      return (
                        <g key={c.key} data-c={c.key} className={`ugd-cluster${hoverKey === c.key || tip?.cluster.key === c.key ? ' hot' : ''}`}>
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
                                {ringSegs(c).map(([p, q], i) => (
                                  <path key={i} className="ugd-link" stroke={`var(--${c.tone})`} opacity={0.5} d={`M${p.x},${p.y} L${q.x},${q.y}`} />
                                ))}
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
                  {visible.length === 0 && <div className="ugd-empty">{t('ugd.search.none')}</div>}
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
