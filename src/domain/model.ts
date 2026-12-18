import type { ScanCapabilities, ScanResult } from "../api/types";
import { KINDS, KIND_TONE, RULE_KIND, SECURITY_KINDS, SEVERITY_RANK, type Kind, type Tone } from "./kinds";
import { buildTrend, scoreSigs, sigsOfScan, type Breakdown, type HealthTrend } from "./health";
import { buildPlans, type WizardPlan } from "./plans";
import { installationCount } from "./installations";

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
  /** 哪个应用的调用记录（claude-code / doubao / codex …） */
  agent?: string;
  /** 记录来自的会话文件（Hermes 是它的数据库文件），可以在 Finder 里显示 */
  file?: string;
  /** confirmed：结构化记录；suspected：从命令文本推测 */
  confidence?: string;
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
  /** 同一内容被安装到的位置数（归并后） */
  installCount: number;
  /** frontmatter 的 allowed-tools；null 表示没有声明 */
  allowedTools?: string[] | null;
  /** 能力清单；引擎没带回来时为 null */
  caps?: ScanCapabilities | null;
  origin: SkillOrigin;
  usage: SkillUsage | null;
  /** 卡片之外它还在哪些位置（软链、同内容副本） */
  also: SkillLocation[];
}

export interface SkillLocation {
  path: string;
  source: string;
  /** 这个位置是软链 */
  link: boolean;
}

export interface Category {
  key: string;
  count: number;
  /** 在这个目录里、但卡片放在别的分组的 skill 数 */
  elsewhere: number;
  tone: Tone;
}

export interface KindSummary {
  kind: Kind;
  tone: Tone;
  count: number;
}

export interface PriorityItem {
  /** 这一项对应的 skill id（去重、联动高亮都按它，skillName 可能重名） */
  id: string;
  skillName: string;
  /** 所在来源目录：不同目录下有同名 skill 时用来区分 */
  source: string;
  /** 这条问题涉及的全部 skill id（含 skillName 对应的）：悬浮时在石堆里亮起 */
  skillIds: string[];
  kind: Kind;
  tone: Tone;
  /** 规则 id：界面按它把引擎的中文原文换成当前语言 */
  rule: string;
  message: string;
}

export interface Stats {
  total: number;
  findings: number;
  roots: number;
  clean: number;
  flagged: number;
  /** 状态为「正常」的 skill 数（与全部技能页的筛选一致） */
  ok: number;
  risky: number;
  unknownSource: number;
}

export interface IgnoredView {
  key: string;
  rule: string;
  /** 归在哪一类；不在治理类别里的规则为 null */
  kind: Kind | null;
  skillIds: string[];
  skills: string[];
  reason: string;
  at: number | null;
}

export interface Model {
  installationCount: number;
  scannedAt?: number;
  skills: SkillView[];
  categories: Category[];
  kinds: KindSummary[];
  priority: PriorityItem[];
  stats: Stats;
  health: number;
  level: HealthLevel;
  /** 分数构成：每类问题扣了多少分 */
  breakdown: Breakdown;
  /** 环比与近 30 天趋势；没有历史时为 null */
  trend: HealthTrend | null;
  plans: Partial<Record<Kind, WizardPlan>>;
  /** 用户标为「不是问题」、还生效的条目 */
  ignored: IgnoredView[];
}

const CATEGORY_TONES: Tone[] = ["blue", "lilac", "sun", "mint"];
const STATUS_ORDER: Record<SkillStatus, number> = { bad: 0, warn: 1, ok: 2 };
/** 优先处理至少列这么多条（安全风险不够时用其他类型补齐） */
const PRIORITY_MIN = 4;
/** 上限：安全风险全部列出，但别让列表无限长 */
const PRIORITY_MAX = 40;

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
  // 安全类问题单独记：只有安全风险 / 夹带行为（error 及以上）才算「有风险」，同名冲突再严重也只是「需整理」
  const secWorst = new Map<string, number>();
  const kindsOf = new Map<string, Set<Kind>>();
  for (const issue of issues) {
    const kind = RULE_KIND[issue.rule];
    const rank = SEVERITY_RANK[issue.severity] ?? 3;
    for (const id of issue.skill_ids) {
      worst.set(id, Math.min(worst.get(id) ?? 9, rank));
      if (SECURITY_KINDS.has(kind)) secWorst.set(id, Math.min(secWorst.get(id) ?? 9, rank));
      const set = kindsOf.get(id) ?? new Set<Kind>();
      set.add(kind);
      kindsOf.set(id, set);
    }
  }

  const skills: SkillView[] = scan.skills.map((s) => {
    const rank = worst.get(s.id) ?? 9;
    const kinds = KINDS.filter((k) => kindsOf.get(s.id)?.has(k));
    const status: SkillStatus =
      (secWorst.get(s.id) ?? 9) <= 1 ? "bad" : rank <= 2 || kinds.includes("weak") ? "warn" : "ok";
    return {
      id: s.id,
      name: s.name,
      description: (s.description ?? "").replace(/\s+/g, " ").trim(),
      status,
      kinds,
      files: s.file_count ?? 0,
      version: s.version,
      source: s.source,
      installCount: s.install_count ?? 1,
      allowedTools: s.allowed_tools ?? null,
      caps: s.capabilities?.summary ? s.capabilities : null,
      origin: (s.origin ?? {}) as SkillOrigin,
      usage: normalizeUsage(s.usage),
      also: (s.also ?? []).map((l) => ({ path: l.path, source: l.source, link: !!l.link })),
    };
  });
  skills.sort((a, b) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status] || a.name.localeCompare(b.name));

  const counts = new Map<string, number>();
  for (const s of skills) counts.set(s.source, (counts.get(s.source) ?? 0) + 1);
  // 同一个 skill 软链或装在多处时只有一张卡片；它出现过的其他目录也要有分组，并提示「另有 N 个在其他分组」
  const elsewhere = new Map<string, Set<string>>();
  for (const s of skills) {
    for (const l of s.also) {
      if (l.source === s.source) continue;
      const set = elsewhere.get(l.source) ?? new Set<string>();
      set.add(s.id);
      elsewhere.set(l.source, set);
    }
  }
  const sources = [...new Set([...counts.keys(), ...elsewhere.keys()])].sort();
  const categories: Category[] = sources.map((key, i) => ({
    key,
    count: counts.get(key) ?? 0,
    elsewhere: elsewhere.get(key)?.size ?? 0,
    tone: CATEGORY_TONES[i % CATEGORY_TONES.length],
  }));

  // 每类的数 = 向导里要逐项处理的条数（来源未知按 skill 合并）：看板、问题分布、待处理页、向导四处才对得上
  const plans = buildPlans(issues, scan.skills);
  const kinds: KindSummary[] = KINDS.map((kind) => ({
    kind,
    tone: KIND_TONE[kind],
    count: plans[kind]?.items.length ?? issues.filter((i) => RULE_KIND[i.rule] === kind).length,
  })).filter((k) => k.count > 0);

  // 描述过弱、而且从没被调用过（很可能正是因为描述不行才触发不了）：排序时提到「警告」一档
  const usedIds = new Set(scan.skills.filter((s) => s.usage && Object.keys(s.usage).length > 0).map((s) => s.id));
  const priorityRank = (x: { issue: ScanResult["issues"][number]; kind: Kind }): number => {
    const r = SEVERITY_RANK[x.issue.severity] ?? 3;
    return x.kind === "weak" && !x.issue.skill_ids.some((id) => usedIds.has(id)) ? Math.min(r, 2) : r;
  };
  const ranked = issues
    .map((issue) => ({ issue, kind: RULE_KIND[issue.rule] }))
    .sort(
      (a, b) =>
        priorityRank(a) - priorityRank(b) ||
        KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind),
    );
  const srcOf = new Map(scan.skills.map((s) => [s.id, s.source] as const));
  const seen = new Set<string>();
  const priority: PriorityItem[] = [];
  for (const { issue, kind } of ranked) {
    const id = issue.skill_ids[0];
    const name = issue.skills[0];
    if (!id || !name || seen.has(id)) continue;
    // 安全风险全部列出（与使用情况里的红环数一致）；其他类型只补到 PRIORITY_MIN 条
    if (kind !== "sec" && kind !== "hid" && priority.length >= PRIORITY_MIN) continue;
    if (priority.length >= PRIORITY_MAX) break;
    seen.add(id);
    priority.push({
      id,
      skillName: name,
      source: srcOf.get(id) ?? "",
      skillIds: [...issue.skill_ids],
      kind,
      tone: KIND_TONE[kind],
      rule: issue.rule,
      message: issue.message,
    });
  }

  const total = skills.length;
  // 分数和历史快照走同一套算法（domain/health.ts），环比、趋势、扣分构成才对得上
  const breakdown = scoreSigs(sigsOfScan(scan), total);
  const health = breakdown.health;


  return {
    installationCount: installationCount(scan.skills, new Set(issues.filter((issue) => issue.rule === 'broken-symlink').flatMap((issue) => issue.skill_ids))),
    scannedAt: scan.scanned_at,
    skills,
    categories,
    kinds,
    priority,
    stats: {
      total,
      // 只数界面上归了类的问题；sibling-overlap 等只在扫描报告里提示的不算
      findings: kinds.reduce((n, k) => n + k.count, 0),
      roots: new Set(scan.skills.map((s) => dirname(s.path))).size,
      clean: skills.filter((s) => s.kinds.length === 0).length,
      flagged: skills.filter((s) => s.kinds.length > 0).length,
      risky: skills.filter((s) => s.kinds.includes("sec")).length,
      ok: skills.filter((s) => s.status === "ok").length,
      // 来源未知只作提示，不进待处理：按原始问题数 skill
      unknownSource: new Set(scan.issues.filter((i) => i.rule === "unknown-source").flatMap((i) => i.skill_ids)).size,
    },
    health,
    level: levelOf(health),
    breakdown,
    trend: buildTrend(scan.history),
    plans,
    ignored: (scan.ignored ?? []).map((e) => ({
      key: e.key,
      rule: e.rule,
      kind: RULE_KIND[e.rule] ?? null,
      skillIds: e.skill_ids,
      skills: e.skills,
      reason: e.reason,
      at: e.at,
    })),
  };
}
