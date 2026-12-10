import type { Severity } from "../api/types";

/** 治理页的 9 类问题，顺序即展示顺序 */
export const KINDS = ["sec", "hid", "fm", "brk", "name", "weak", "unk", "out", "dup"] as const;
export type Kind = (typeof KINDS)[number];

export type Tone = "coral" | "orange" | "blue" | "slate" | "sun" | "lilac" | "mint" | "rose" | "teal" | "indigo";

export const KIND_TONE: Record<Kind, Tone> = {
  sec: "coral",
  hid: "rose",
  fm: "teal",
  brk: "orange",
  name: "indigo",
  weak: "blue",
  unk: "slate",
  out: "sun",
  dup: "lilac",
};

/** 引擎规则 ID -> 设计稿里的问题类别 */
export const RULE_KIND: Record<string, Kind> = {
  "security-risk": "sec",
  "hidden-behavior": "hid",
  "invalid-frontmatter": "fm",
  "same-name": "name",
  "version-conflict": "name",
  "broken-symlink": "brk",
  "double-hop-symlink": "brk",
  "vague-description": "weak",
  "description-no-trigger": "weak",
  "unknown-source": "unk",
  "missing-version": "unk",
  outdated: "out",
  "duplicate-description": "dup",
  // sibling-overlap（同套件描述相似）不是重复，不归入任何治理类别，只在扫描报告里作提示
};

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
  unk: 2,
  out: 3,
  dup: 3,
};
