import type { ScanIssue, ScanSkill } from "../api/types";
import { KINDS, RULE_KIND, type Kind } from "./kinds";

/** 治理向导的数据：每类问题一份方案，逐项列出证据、预览 diff 和默认动作 */

/** 一处可以在编辑器里打开的位置。file 是相对 skill 目录的路径，不传表示主文件（SKILL.md 或单文件 skill 本身）；
 * 不知道行号时用 anchor，让引擎在 frontmatter 里按字段找行 */
export interface OpenTarget {
  file?: string;
  line?: number;
  anchor?: "description" | "version";
  /** 行文本开头那段可点的文字 */
  label: string;
  /** 提示里显示的文件名 */
  name: string;
}

export interface DiffLine {
  sign: "+" | "-" | " ";
  text: string;
  at?: OpenTarget;
}

export const hitTarget = (file: string, line: number): OpenTarget => ({
  file,
  line,
  label: `${file}:${line}`,
  name: file,
});

/** 主文件名：单文件 skill 用它自己的文件名，目录型是 SKILL.md */
const mainFileName = (path?: string): string => {
  const base = (path ?? "").split("/").pop() ?? "";
  return base.toLowerCase().endsWith(".md") ? base : "SKILL.md";
};

/** 这一项对应的引擎问题：标为「不是问题」时按它提交 */
export interface IssueRef {
  rule: string;
  skill_ids: string[];
}

/** 两份调用次数的对比：hi 用得多（nh 次），lo 用得少（nl 次，0 表示没有调用记录） */
export interface UsageHint {
  hi: string;
  nh: number;
  lo: string;
  nl: number;
}

/** 抽屉里展示的目录位置。open=false（断开的软链，目录不存在）不给「打开」 */
export interface SkillLoc {
  id: string;
  path: string;
  open: boolean;
}

export interface PlanItem {
  /** 这一项涉及的各个 skill 在哪个目录（顺序和 skill_ids 一致） */
  locs?: SkillLoc[];
  /** 调用次数对比，界面按当前语言拼成「建议保留调用多的那份」 */
  hint?: UsageHint;
  /** 引擎原文（只有中文），界面按语言换成对应文案；evidence 以它开头 */
  msg?: { rule: string; message: string; suggestion?: string };
  skillId: string;
  name: string;
  evidence: string;
  code?: string;
  /** 安全风险 / 夹带行为的命中行：可以点开文件定位到这一行 */
  hits?: { file: string; line: number; snippet: string }[];
  diff: DiffLine[];
  /** 默认选中的动作下标 */
  defaultChoice: number;
  /** 引擎能真正写入的项（目前只有补 version） */
  fixable: boolean;
  /** 在可写方案里，引擎处理不了的项：动作锁定为「跳过」 */
  locked: boolean;
  /** 重复组：两个 skill 的 id 和名字。用户选保留其一，另一个由引擎停用 */
  pair?: { ids: [string, string]; names: [string, string] };
  /** 同名组（≥2 份）：各份的 id 和名字；rec 是推荐保留的那份下标，判断不了为 null。用户选「保留一份」后点选保留哪份，其余由引擎停用 */
  group?: { ids: string[]; names: string[]; rec: number | null };
  /** 夹带行为「删除涉嫌语句」的预览（引擎算好的删除前后对比） */
  strip?: DiffLine[];
  /** 这一项不可选的动作下标（比如有脚本命中，不能只删语句） */
  disabled?: number[];
  /** 这一项包含的引擎问题（来源未知按 skill 合并时可能有多条） */
  refs?: IssueRef[];
}

export interface WizardPlan {
  kind: Kind;
  items: PlanItem[];
  /** 方案里有项可以真正写入；否则整个向导只做预览 */
  writable: boolean;
}

const asList = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const asText = (v: unknown): string =>
  typeof v === "string" || typeof v === "number" ? String(v) : "";
const asRecord = (v: unknown): Record<string, unknown> =>
  typeof v === "object" && v !== null ? (v as Record<string, unknown>) : {};

const oneLine = (s: string, max: number): string => {
  const flat = s.replace(/\s+/g, " ").trim();
  return flat.length > max ? `${flat.slice(0, max)}…` : flat;
};

const nameOf = (issue: ScanIssue): string => issue.skills.join(" ≈ ") || "?";

const callsOf = (s?: ScanSkill): number => Number(asRecord(s?.usage).count) || 0;
const labelOf = (s?: ScanSkill): string => (s ? `${s.name} · ${s.source}` : "?");

/** 推荐保留哪份：引擎给了 keep 就用；否则按调用次数，最多的那份唯一时推荐它；都判断不了返回 null */
function recommend(ids: string[], group: ScanSkill[], keep: string): number | null {
  const k = keep ? ids.indexOf(keep) : -1;
  if (k >= 0) return k;
  const calls = group.map((s) => callsOf(s));
  const max = Math.max(...calls);
  if (max === 0 || calls.filter((c) => c === max).length > 1) return null;
  return calls.indexOf(max);
}

/** 两份用得不一样多：建议保留调用多的那份。只给结构化数据，文案由界面按语言拼；只是建议，默认仍然都保留 */
function usageHint(skills: Map<string, ScanSkill>, a?: string, b?: string): UsageHint | undefined {
  const sa = a ? skills.get(a) : undefined;
  const sb = b ? skills.get(b) : undefined;
  const na = callsOf(sa);
  const nb = callsOf(sb);
  if (na === nb) return undefined;
  const [hi, nh, lo, nl]: [ScanSkill | undefined, number, ScanSkill | undefined, number] =
    na > nb ? [sa, na, sb, nb] : [sb, nb, sa, na];
  return { hi: labelOf(hi), nh, lo: labelOf(lo), nl };
}

function baseItem(issue: ScanIssue): PlanItem {
  return {
    skillId: issue.skill_ids[0] ?? "",
    name: nameOf(issue),
    evidence: issue.message,
    diff: [],
    defaultChoice: 0,
    fixable: false,
    locked: false,
    refs: [{ rule: issue.rule, skill_ids: [...issue.skill_ids] }],
    msg: { rule: issue.rule, message: issue.message, suggestion: issue.suggestion },
  };
}

function itemFor(kind: Kind, issue: ScanIssue, skills: Map<string, ScanSkill>): PlanItem {
  const item = baseItem(issue);
  const data = issue.data ?? {};

  if (kind === "sec" || kind === "hid") {
    const hits = asList(data.hits).map(asRecord);
    if (hits.length) {
      item.code = hits
        .map((h) => `${asText(h.file)}:${asText(h.line)}  ${asText(h.snippet)}`)
        .join("\n");
      item.hits = hits.map((h) => ({
        file: asText(h.file),
        line: Math.max(1, Number(h.line) || 1),
        snippet: asText(h.snippet),
      }));
      item.diff = hits.map((h) => ({
        sign: "-" as const,
        text: `${asText(h.file)}:${asText(h.line)}  ${asText(h.label)}`,
        at: hitTarget(asText(h.file), Math.max(1, Number(h.line) || 1)),
      }));
    }
    if (kind === "hid") {
      // 引擎能停用（先备份，可恢复）、删除涉嫌语句、标记为信任；规则可能误报，默认「跳过」，由用户复核后主动选
      item.fixable = true;
      item.defaultChoice = 3;
      const strip = asList(data.strip).map(asRecord);
      if (strip.length) {
        item.strip = strip.flatMap((c) => {
          const at = `${asText(c.file)}:${asText(c.line)}  `;
          const target = hitTarget(asText(c.file), Math.max(1, Number(c.line) || 1));
          const lines: DiffLine[] = [{ sign: "-", text: at + asText(c.old), at: target }];
          if (asText(c.new)) lines.push({ sign: "+", text: at + asText(c.new), at: target });
          return lines;
        });
      } else {
        item.disabled = [1];
      }
    } else {
      item.defaultChoice = issue.severity === "critical" ? 0 : 1;
    }
  } else if (kind === "brk") {
    const chain = asList(data.chain).map(asText);
    const target = asText(data.target);
    const path = skills.get(issue.skill_ids[0] ?? "")?.path;
    const from = path ? `${path} -> ` : "-> ";
    if (chain.length) item.diff.push({ sign: "-", text: `${from}${chain.join(" -> ")}` });
    if (target) item.diff.push({ sign: "+", text: `${from}${target}` });
    // 引擎能处理：双跳改成直接指向真身；断链只移除软链（备份里记着原指向）。移除是删除动作，默认跳过，由用户主动选
    item.fixable = issue.rule === "double-hop-symlink" || issue.rule === "broken-symlink";
    item.defaultChoice = issue.rule === "broken-symlink" ? 1 : 0;
  } else if (kind === "weak") {
    const sk = skills.get(issue.skill_ids[0] ?? "");
    const desc = sk?.description ?? "";
    if (desc)
      item.diff.push({
        sign: "-",
        text: `description: ${oneLine(desc, 120)}`,
        at: { anchor: "description", label: "description", name: mainFileName(sk?.path) },
      });
  } else if (kind === "fm") {
    // 引擎不改写损坏的 frontmatter：只指出文件，由用户手动修
    item.locked = true;
    item.defaultChoice = 1;
    const sk = skills.get(issue.skill_ids[0] ?? "");
    const file = mainFileName(sk?.path);
    item.diff.push({ sign: "-", text: `${file}: ${issue.message}`, at: hitTarget(file, 1) });
  } else if (kind === "name") {
    // 同名冲突 / 版本冲突：同名的 N 份（≥2）选一份保留，其余先备份再停用。动作是 [保留一份, 都保留]，默认都保留
    item.defaultChoice = 1;
    item.name = issue.skills[0] ?? item.name;
    const ids = [...issue.skill_ids];
    const group = ids.map((id) => skills.get(id));
    if (ids.length >= 2 && group.every((s): s is ScanSkill => !!s)) {
      const label = (s: ScanSkill) => `${s.name}${s.version ? ` v${s.version}` : ""} · ${s.source}`;
      item.group = { ids, names: group.map(label), rec: recommend(ids, group, asText(data.keep)) };
      item.fixable = true;
      if (issue.suggestion) item.evidence = `${issue.message}；${issue.suggestion}`;
      if (ids.length === 2) item.hint = usageHint(skills, ids[0], ids[1]);
    } else {
      item.locked = true; // 缺少某份的 skill 信息，没法让用户选保留哪份，只预览
    }
  } else if (kind === "use") {
    // 从没用过：引擎能停用（先备份，可恢复）；默认跳过，由用户点名
    item.fixable = true;
    item.defaultChoice = 1;
    if (issue.suggestion) item.evidence = `${issue.message}；${issue.suggestion}`;
  } else if (kind === "dup") {
    item.defaultChoice = 2; // 都保留：重复判断有误报，默认不动
    const [a, b] = issue.skill_ids;
    if (issue.rule === "duplicate-description" && a && b) {
      item.pair = {
        ids: [a, b],
        names: [skills.get(a)?.name ?? issue.skills[0] ?? a, skills.get(b)?.name ?? issue.skills[1] ?? b],
      };
      item.fixable = true;
      const reason = asText(data.reason);
      if (reason) item.evidence = `${issue.message}；${reason}`;
      item.hint = usageHint(skills, a, b);
    } else {
      item.locked = true; // 缺少成对的 skill 信息，没法让用户选保留哪个，只预览
    }
  }
  const seen = new Set<string>();
  item.locs = issue.skill_ids.flatMap((id) => {
    const path = skills.get(id)?.path;
    if (!path || seen.has(id)) return [];
    seen.add(id);
    return [{ id, path, open: issue.rule !== "broken-symlink" }];
  });
  return item;
}

export function buildPlans(
  issues: ScanIssue[],
  skills: ScanSkill[],
): Partial<Record<Kind, WizardPlan>> {
  const byId = new Map(skills.map((s) => [s.id, s] as const));
  const plans: Partial<Record<Kind, WizardPlan>> = {};
  for (const kind of KINDS) {
    const list = issues.filter((i) => RULE_KIND[i.rule] === kind);
    if (!list.length) continue;
    const items =
      list.map((i) => itemFor(kind, i, byId));
    plans[kind] = { kind, items, writable: items.some((i) => i.fixable) };
  }
  return plans;
}
