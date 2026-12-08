import type { HealthReason, HealthSnapshot, ScanResult } from '../api/types';
import { KINDS, RULE_KIND, SEVERITY_RANK, type Kind } from './kinds';

/** 健康度的唯一算法：当前扫描和历史快照都走这里，保证分数、扣分构成、趋势口径一致。纯函数。 */

/** 某个 skill 最严重的问题决定它的得分：critical 记 0，info 记 0.85，没有问题记 1 */
export const CLEAN_WEIGHT = [0, 0.3, 0.6, 0.85];
/** 近 30 天里至少有这么多次治理（修复 / 收拢 / 恢复备份）才显示趋势 */
export const TREND_MIN_GOV = 2;
/** 趋势最多画最近这么多次记录 */
export const TREND_MAX_POINTS = 20;
const TREND_DAYS = 30;

/** [这个 skill 的全部 (rule, severity)，有几个 skill 是这种组合] */
export type Sig = [Array<[string, string]>, number];
export type TrendEvent = Exclude<HealthReason, 'scan'>;

export interface KindDeduction {
  kind: Kind;
  /** 扣掉的分（整数，各项相加 = 100 - health） */
  points: number;
  /** 最严重的问题属于这一类的 skill 数 */
  skills: number;
}

export interface Breakdown {
  health: number;
  total: number;
  /** 按扣分从多到少 */
  deductions: KindDeduction[];
}

export interface TrendPoint {
  /** 本地日期 YYYY-MM-DD */
  day: string;
  /** 这次记录的时间（ISO） */
  at: string;
  /** 这次记录的分数 */
  score: number;
  events: TrendEvent[];
  /** 和上一条记录比，检查规则变过 */
  rule: boolean;
}

export interface HealthTrend {
  /** 按次数：每条记录一个点，最多最近 TREND_MAX_POINTS 次 */
  points: TrendPoint[];
  /** 近 30 天的治理次数，满 TREND_MIN_GOV 次才显示趋势 */
  govCount: number;
  /**
   * 环比基准。basis=day：今天之前最后一次记录；
   * basis=gov：今天有治理动作（修复 / 收拢 / 恢复备份）时，最近一次治理之前的那条记录，治理完马上能看到效果。
   */
  prev: { day: string; at: string; basis: 'day' | 'gov'; breakdown: Breakdown; rules: string } | null;
  /** 基准和最新一次记录的检查规则不同 */
  ruleChanged: boolean;
}

const rankOf = (sev: string): number => (SEVERITY_RANK as Record<string, number>)[sev] ?? 3;

export const dayKey = (d: Date): string =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

/** 把扫描结果压成和引擎快照同样的「问题组合」 */
export function sigsOfScan(scan: ScanResult): Sig[] {
  const pairs = new Map<string, Map<string, [string, string]>>();
  for (const issue of scan.issues) {
    for (const id of issue.skill_ids) {
      const m = pairs.get(id) ?? new Map<string, [string, string]>();
      m.set(`${issue.rule}|${issue.severity}`, [issue.rule, issue.severity]);
      pairs.set(id, m);
    }
  }
  const groups = new Map<string, Sig>();
  for (const s of scan.skills) {
    const m = pairs.get(s.id);
    if (!m) continue;
    const list = [...m.entries()].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)).map(([, p]) => p);
    const key = JSON.stringify(list);
    const g = groups.get(key);
    if (g) g[1] += 1;
    else groups.set(key, [list, 1]);
  }
  return [...groups.values()];
}

/** 只看治理页的 6 类问题；同样严重时归到 KINDS 里靠前的那类 */
function worstOf(pairs: Array<[string, string]>): { rank: number; kind: Kind } | null {
  let best: { rank: number; kind: Kind } | null = null;
  for (const [rule, sev] of pairs) {
    const kind = RULE_KIND[rule];
    if (!kind) continue;
    const rank = rankOf(sev);
    if (!best || rank < best.rank || (rank === best.rank && KINDS.indexOf(kind) < KINDS.indexOf(best.kind))) {
      best = { rank, kind };
    }
  }
  return best;
}

export function scoreSigs(sigs: Sig[], total: number): Breakdown {
  if (total <= 0) return { health: 100, total: 0, deductions: [] };
  const lost = new Map<Kind, { exact: number; skills: number }>();
  let flagged = 0;
  let partial = 0;
  for (const [pairs, n] of sigs) {
    const w = worstOf(pairs);
    if (!w) continue;
    const weight = CLEAN_WEIGHT[Math.min(w.rank, 3)];
    flagged += n;
    partial += n * weight;
    const e = lost.get(w.kind) ?? { exact: 0, skills: 0 };
    e.exact += (100 * n * (1 - weight)) / total;
    e.skills += n;
    lost.set(w.kind, e);
  }
  const health = Math.round((100 * (total - flagged + partial)) / total);
  const rows = [...lost]
    .map(([kind, e]) => ({ kind, exact: e.exact, points: Math.round(e.exact), skills: e.skills }))
    .sort((a, b) => b.exact - a.exact || KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind));
  // 四舍五入差出来的 1 分补到最大一项，保证各项相加正好等于 100 - health
  const diff = 100 - health - rows.reduce((s, r) => s + r.points, 0);
  if (rows.length && diff) rows[0].points += diff;
  return { health, total, deductions: rows.map(({ kind, points, skills }) => ({ kind, points, skills })) };
}

/** 引擎带回的快照 → 近 30 天按次数的趋势点（最多 20 次）+ 环比基准 */
export function buildTrend(history: HealthSnapshot[] | undefined, now: Date = new Date()): HealthTrend | null {
  const entries = (history ?? [])
    .filter((e) => e && typeof e.at === 'string' && !Number.isNaN(Date.parse(e.at)) && Array.isArray(e.sigs))
    .sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  if (entries.length === 0) return null;
  const today = dayKey(now);
  const start = new Date(now);
  start.setDate(start.getDate() - (TREND_DAYS - 1));
  const from = dayKey(start);

  const points: TrendPoint[] = [];
  let govCount = 0;
  let prev: HealthTrend['prev'] = null;
  for (let i = 0; i < entries.length; i++) {
    const e = entries[i];
    const day = dayKey(new Date(e.at));
    const breakdown = scoreSigs(e.sigs, e.total);
    if (day < today) prev = { day, at: e.at, basis: 'day', breakdown, rules: e.rules };
    if (day < from) continue;
    if (e.reason !== 'scan') govCount += 1;
    points.push({
      day,
      at: e.at,
      score: breakdown.health,
      events: e.reason !== 'scan' ? [e.reason] : [],
      rule: i > 0 && e.rules !== entries[i - 1].rules,
    });
  }
  // 今天有治理动作：改为和最近一次治理之前的那条记录比
  for (let i = entries.length - 1; i > 0; i--) {
    const e = entries[i];
    if (dayKey(new Date(e.at)) !== today) break;
    if (e.reason === 'scan') continue;
    const b = entries[i - 1];
    prev = { day: dayKey(new Date(b.at)), at: b.at, basis: 'gov', breakdown: scoreSigs(b.sigs, b.total), rules: b.rules };
    break;
  }
  const last = entries[entries.length - 1];
  return { points: points.slice(-TREND_MAX_POINTS), govCount, prev, ruleChanged: prev !== null && prev.rules !== last.rules };
}
