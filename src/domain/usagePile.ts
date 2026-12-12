import type { SkillView } from './model';
import { hashSeed } from './rockpile';

/** 把 skill 整理成石堆要画的石头：一块石头一个 skill，最多 MAX_STONES 块。纯函数。 */

export const WINDOW_DAYS = 30;
/** 石堆最多画多少块：太少没有堆的感觉，太多就看不清 */
export const MAX_STONES = 60;
/** 为「优先处理」涉及的 skill 预留的石头上限 */
export const MAX_PINNED = 16;
/** 为有安全风险的 skill 预留的石头上限（不含已被优先处理占了的） */
export const MAX_RISK = 12;
/** 超过上限时，至少留给「30 天内没触发」的比例，免得整个堆全是蓝的 */
const IDLE_SHARE = 0.25;

const DAY = 86_400_000;

export interface Stone {
  id: string;
  name: string;
  source: string;
  /** 30 天内触发次数，0 = 未触发 */
  n: number;
  /** 最近一次调用（毫秒时间戳），没有记录是 0 */
  last: number;
  /** 有调用记录吗（哪怕不在 30 天窗口内）：区分「更早用过」和「没有调用记录」 */
  hasRec: boolean;
  risk: boolean;
}

export interface UsagePile {
  stones: Stone[];
  /** 全部 skill 数（石头可能只是其中一部分） */
  total: number;
  /** 全部 skill 里 30 天内触发过的个数 */
  usedN: number;
  /** 有调用记录、但近 30 天都没有触发的个数（「更早用过」） */
  olderN: number;
  /** 一条调用记录都没有的个数（含能读到历史的应用里「从没用过」的和读不到历史的应用的） */
  noRecN: number;
  /** 全部 skill 里有安全风险的个数 */
  riskN: number;
}

interface Row {
  s: SkillView;
  n: number;
  risk: boolean;
}

/** 30 天内的触发次数；只有 last_at 落在窗口内（没有明细）算 1 次 */
function recentCount(s: SkillView, since: number): number {
  const u = s.usage;
  if (!u) return 0;
  let n = 0;
  for (const e of u.history) if (Date.parse(e.at) >= since) n++;
  if (n === 0 && u.last_at && Date.parse(u.last_at) >= since) n = 1;
  return n;
}

function lastOf(s: SkillView): number {
  const t = s.usage?.last_at ? Date.parse(s.usage.last_at) : Number.NaN;
  return Number.isNaN(t) ? 0 : t;
}

const toStone = ({ s, n, risk }: Row): Stone => ({
  id: s.id,
  name: s.name,
  source: s.source,
  n,
  last: lastOf(s),
  hasRec: s.usage != null,
  risk,
});

/**
 * 不超过 MAX_STONES 个：全部成石。
 * 超过：先放「优先处理」涉及的（pinIds），再放有风险的，再按 30 天触发次数从高到低放在用的，
 * 并给未触发的留出约 1/4 的位置（按 id 哈希均匀抽取，结果稳定）。
 */
export function buildUsagePile(skills: SkillView[], pinIds: readonly string[] = [], now: number = Date.now()): UsagePile {
  const since = now - WINDOW_DAYS * DAY;
  const rows: Row[] = skills.map((s) => ({ s, n: recentCount(s, since), risk: s.kinds.includes('sec') }));
  const total = rows.length;
  const usedN = rows.reduce((a, r) => a + (r.n > 0 ? 1 : 0), 0);
  const olderN = rows.reduce((a, r) => a + (r.s.usage != null && r.n === 0 ? 1 : 0), 0);
  const noRecN = rows.reduce((a, r) => a + (r.s.usage == null ? 1 : 0), 0);
  const riskN = rows.reduce((a, r) => a + (r.risk ? 1 : 0), 0);
  if (total <= MAX_STONES) return { stones: rows.map(toStone), total, usedN, olderN, noRecN, riskN };

  const picked = new Map<string, Row>();
  const add = (r: Row) => {
    if (picked.size < MAX_STONES) picked.set(r.s.id, r);
  };
  const byId = new Map(rows.map((r) => [r.s.id, r] as const));
  let pinned = 0;
  for (const id of pinIds) {
    const r = byId.get(id);
    if (!r || picked.has(id)) continue;
    if (pinned >= MAX_PINNED) break;
    add(r);
    pinned++;
  }
  const rank = (a: Row, b: Row) => b.n - a.n || a.s.name.localeCompare(b.s.name);
  rows
    .filter((r) => r.risk && !picked.has(r.s.id))
    .sort(rank)
    .slice(0, MAX_RISK)
    .forEach(add);

  const left = MAX_STONES - picked.size;
  const idle = rows
    .filter((r) => r.n === 0 && !picked.has(r.s.id))
    .sort((a, b) => hashSeed(a.s.id) - hashSeed(b.s.id));
  const idleQuota = Math.min(idle.length, Math.ceil(left * IDLE_SHARE));
  rows
    .filter((r) => r.n > 0 && !picked.has(r.s.id))
    .sort(rank)
    .slice(0, left - idleQuota)
    .forEach(add);
  idle.filter((r) => !picked.has(r.s.id)).forEach(add);

  return { stones: [...picked.values()].map(toStone), total, usedN, olderN, noRecN, riskN };
}
