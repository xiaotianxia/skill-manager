import type { ScanResult } from "../api/types";
import { KINDS, KIND_TONE, RULE_KIND, SEVERITY_RANK, type Kind, type Tone } from "./kinds";
import { buildPlans, type WizardPlan } from "./plans";

/** 把引擎的扫描结果整理成界面直接可用的视图模型。纯函数，不碰 DOM。 */

export type SkillStatus = "ok" | "warn" | "bad";
export type HealthLevel = "good" | "mid" | "bad";

/** 来源登记：谁装的、repo、安装时间、来源类型等 */
export interface SkillOrigin {
  kind?: string;
  ref?: string;
  source?: string;
  source_type?: string;
  installed_at?: string;
  hash?: string;
  [k: string]: unknown;
}

/** 单次调用明细 */
export interface UsageEvent {
  at: string;
  project: string;
  entrypoint: string;
}

/** 历史调用记录 */
export interface SkillUsage {
  count: number;
  last_at: string | null;
  history: UsageEvent[];
}

export interface SkillView {
  id: string;
  name: string;
  description: string;
  status: SkillStatus;
  kinds: Kind[];
  files: number;
  version: string | null;
  source: string;
  origin: SkillOrigin;
  usage: SkillUsage | null;
}

export interface Category {
  key: string;
  count: number;
  tone: Tone;
}

export interface KindSummary {
  kind: Kind;
  tone: Tone;
  count: number;
}

export interface PriorityItem {
  skillName: string;
  kind: Kind;
  tone: Tone;
  message: string;
}

export interface Stats {
  total: number;
  findings: number;
  roots: number;
  clean: number;
  flagged: number;
  risky: number;
  unknownSource: number;
}

export interface Model {
  skills: SkillView[];
  categories: Category[];
  kinds: KindSummary[];
  priority: PriorityItem[];
  stats: Stats;
  health: number;
  level: HealthLevel;
  plans: Partial<Record<Kind, WizardPlan>>;
}

/** 某个 skill 最严重的问题决定它的扣分：critical 全扣，info 只扣一点 */
const CLEAN_WEIGHT = [0, 0.3, 0.6, 0.85];
const CATEGORY_TONES: Tone[] = ["blue", "lilac", "sun", "mint"];
const STATUS_ORDER: Record<SkillStatus, number> = { bad: 0, warn: 1, ok: 2 };
const PRIORITY_LIMIT = 4;

const dirname = (p: string): string => p.slice(0, Math.max(p.lastIndexOf("/"), 0));

export function levelOf(health: number): HealthLevel {
  return health >= 80 ? "good" : health >= 50 ? "mid" : "bad";
}

/** 把引擎返回的 usage 原始对象规整成 SkillUsage；没有调用记录返回 null。 */
function normalizeUsage(raw: Record<string, unknown> | undefined): SkillUsage | null {
  if (!raw || typeof raw.count !== "number" || raw.count <= 0) return null;
  const history = Array.isArray(raw.history)
    ? (raw.history as UsageEvent[]).filter((e) => e && typeof e.at === "string")
    : [];
  return {
    count: raw.count,
    last_at: typeof raw.last_at === "string" ? raw.last_at : null,
    history,
  };
}

export function buildModel(scan: ScanResult): Model {
  const issues = scan.issues.filter((i) => i.rule in RULE_KIND);

  const worst = new Map<string, number>();
  const kindsOf = new Map<string, Set<Kind>>();
  for (const issue of issues) {
    const kind = RULE_KIND[issue.rule];
    const rank = SEVERITY_RANK[issue.severity] ?? 3;
    for (const id of issue.skill_ids) {
      worst.set(id, Math.min(worst.get(id) ?? 9, rank));
      const set = kindsOf.get(id) ?? new Set<Kind>();
      set.add(kind);
      kindsOf.set(id, set);
    }
  }

  const skills: SkillView[] = scan.skills.map((s) => {
    const rank = worst.get(s.id) ?? 9;
    const kinds = KINDS.filter((k) => kindsOf.get(s.id)?.has(k));
    const status: SkillStatus =
      rank <= 1 ? "bad" : rank === 2 || kinds.includes("weak") ? "warn" : "ok";
    return {
      id: s.id,
      name: s.name,
      description: (s.description ?? "").replace(/\s+/g, " ").trim(),
      status,
      kinds,
      files: s.file_count ?? 0,
      version: s.version,
      source: s.source,
      origin: (s.origin ?? {}) as SkillOrigin,
      usage: normalizeUsage(s.usage),
    };
  });
  skills.sort((a, b) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status] || a.name.localeCompare(b.name));

  const counts = new Map<string, number>();
  for (const s of skills) counts.set(s.source, (counts.get(s.source) ?? 0) + 1);
  const sources = [...counts.keys()].sort();
  const categories: Category[] = sources.map((key, i) => ({
    key,
    count: counts.get(key) ?? 0,
    tone: CATEGORY_TONES[i % CATEGORY_TONES.length],
  }));

  const kinds: KindSummary[] = KINDS.map((kind) => ({
    kind,
    tone: KIND_TONE[kind],
    count: issues.filter((i) => RULE_KIND[i.rule] === kind).length,
  })).filter((k) => k.count > 0);

  const ranked = issues
    .map((issue) => ({ issue, kind: RULE_KIND[issue.rule] }))
    .sort(
      (a, b) =>
        SEVERITY_RANK[a.issue.severity] - SEVERITY_RANK[b.issue.severity] ||
        KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind),
    );
  const seen = new Set<string>();
  const priority: PriorityItem[] = [];
  for (const { issue, kind } of ranked) {
    const name = issue.skills[0];
    if (!name || seen.has(name)) continue;
    seen.add(name);
    priority.push({ skillName: name, kind, tone: KIND_TONE[kind], message: issue.message });
    if (priority.length >= PRIORITY_LIMIT) break;
  }

  const total = skills.length;
  const score = scan.skills.reduce((sum, s) => {
    const rank = worst.get(s.id);
    return sum + (rank === undefined ? 1 : CLEAN_WEIGHT[Math.min(rank, 3)]);
  }, 0);
  const health = total ? Math.round((100 * score) / total) : 100;

  const unknown = new Set<string>();
  for (const issue of issues) {
    if (issue.rule === "unknown-source") issue.skill_ids.forEach((id) => unknown.add(id));
  }

  return {
    skills,
    categories,
    kinds,
    priority,
    stats: {
      total,
      findings: scan.issue_count ?? issues.length,
      roots: new Set(scan.skills.map((s) => dirname(s.path))).size,
      clean: skills.filter((s) => s.kinds.length === 0).length,
      flagged: skills.filter((s) => s.kinds.length > 0).length,
      risky: skills.filter((s) => s.kinds.includes("sec")).length,
      unknownSource: unknown.size,
    },
    health,
    level: levelOf(health),
    plans: buildPlans(issues, scan.skills),
  };
}
