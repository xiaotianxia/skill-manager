import type { Severity } from "../api/types";

/** 治理页的 9 类问题，顺序即展示顺序。前两类是「安全」，其余是「可用性」 */
export const KINDS = ["sec", "hid", "fm", "brk", "name", "weak", "use", "out", "dup"] as const;
export type Kind = (typeof KINDS)[number];

/** 安全类问题：会伤害你。只有它们会把 skill 标成「有风险」，也只有它们按原严重度扣分；其余是可用性问题（会选错、触发不准、加载不了） */
export const SECURITY_KINDS: ReadonlySet<Kind> = new Set<Kind>(["sec", "hid"]);

export type Tone = "coral" | "orange" | "blue" | "slate" | "sun" | "lilac" | "mint" | "rose" | "teal" | "indigo" | "sand";

export const KIND_TONE: Record<Kind, Tone> = {
  sec: "coral",
  hid: "rose",
  fm: "teal",
  brk: "orange",
  name: "indigo",
  weak: "blue",
  use: "sand",
  out: "sun",
  dup: "lilac",
};

/** 引擎规则 ID -> 治理页的问题类别 */
export const RULE_KIND: Record<string, Kind> = {
  "security-risk": "sec",
  "hidden-behavior": "hid",
  "invalid-frontmatter": "fm",
  "same-name": "name",
  "version-conflict": "name",
  "broken-symlink": "brk",
  "double-hop-symlink": "brk",
  "missing-dependency": "brk",
  "vague-description": "weak",
  "description-no-trigger": "weak",
  "missing-description": "weak",
  unused: "use",
  outdated: "out",
  "duplicate-description": "dup",
};

/** 引擎会报、但不进待处理也不扣分的规则（只作提示，扫描报告和技能卡片上仍能看到）。
 * tests/test_review_2026_12.py 校验引擎的每条规则要么归了类，要么列在这里 */
export const UNCLASSIFIED_RULES = [
  "sibling-overlap", // 同套件描述相似：不是重复
  "missing-version", // version 多半是占位符，Lynx 用内容指纹追踪变化
  "unknown-source", // 自己写的、手动拷来的 skill 本来就没有登记，大多数用户也处理不了
  "nonstandard-location", // 只在自定义目录扫描时出现，全局发现模式下不适用
  "scan-incomplete", // 文件太大或太多，有一部分没做安全扫描：只是说明，不是风险
] as const;

export const SEVERITY_RANK: Record<Severity, number> = {
  critical: 0,
  error: 1,
  warn: 2,
  info: 3,
};

/** 每类问题在向导里的可选动作个数，最后一个永远是「跳过 / 保留」 */
export const OPTION_COUNT: Record<Kind, number> = {
  sec: 3,
  hid: 4,
  fm: 2,
  brk: 2,
  name: 3,
  weak: 2,
  use: 2,
  out: 3,
  dup: 3,
};
