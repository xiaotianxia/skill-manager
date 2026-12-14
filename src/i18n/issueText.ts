import { UI, type UiKey } from './ui';

type T = (key: UiKey, vars?: Record<string, string | number>) => string;

/** 引擎给的问题文案（只有中文）：规则 id + 原文 + 建议 */
export interface IssueMsg {
  rule: string;
  message: string;
  suggestion?: string;
}

const keyOf = (k: string): UiKey | null => (k in UI.zh ? (k as UiKey) : null);
const isZh = (t: T) => t('lang.code') === 'zh';

// 引擎命中标签只有中文：从文案表里按中文值反查出 hit.* 键，再取当前语言
let byLabel: Map<string, UiKey> | null = null;
function labelKey(zh: string): UiKey | null {
  if (!byLabel) {
    byLabel = new Map();
    for (const [k, v] of Object.entries(UI.zh)) if (k.startsWith('hit.')) byLabel.set(v, k as UiKey);
  }
  return byLabel.get(zh) ?? null;
}

function labels(message: string, t: T): string | null {
  const i = message.indexOf('：');
  if (i < 0) return null;
  return message
    .slice(i + 1)
    .split('、')
    .map((s) => {
      const k = labelKey(s.trim());
      return k ? t(k) : s.trim();
    })
    .join(t('iss.sep'));
}

const grab = (m: string, re: RegExp): string[] | null => {
  const x = re.exec(m);
  return x ? x.slice(1) : null;
};

/** 从中文原文里取出变量（数字、名字、错误信息）。认不出就返回 null，调用方原样显示中文 */
function vars(issue: IssueMsg, t: T): Record<string, string | number> | null {
  const m = issue.message;
  switch (issue.rule) {
    case 'security-risk':
    case 'hidden-behavior': {
      const n = grab(m, /发现 (\d+) 处/);
      const l = labels(m, t);
      return n && l ? { n: n[0], labels: l } : null;
    }
    case 'scan-incomplete': {
      const x = grab(m, /有 (\d+) 个文件没做安全扫描（(\d+) 个超过 256KB，(\d+) 个超出/);
      return x ? { n: x[0], big: x[1], more: x[2] } : null;
    }
    case 'double-hop-symlink': {
      const n = grab(m, /解析 (\d+) 次/);
      return n ? { n: n[0] } : null;
    }
    case 'duplicate-description':
    case 'sibling-overlap': {
      const p = grab(m, /(\d+)%/);
      return p ? { p: p[0] } : null;
    }
    case 'vague-description': {
      const x = grab(m, /描述过短（(\d+) (字符|词)）/);
      return x ? { n: x[0], u: t(x[1] === '词' ? 'iss.words' : 'iss.chars') } : null;
    }
    case 'invalid-frontmatter': {
      const x = grab(m, /无法正确解析：([\s\S]*)$/);
      return x ? { err: x[0] } : null;
    }
    case 'version-conflict': {
      const x = grab(m, /同名 skill「(.+?)」存在多个版本：(.+?)（来源：(.+)）$/);
      return x ? { name: x[0], versions: x[1], where: x[2] } : null;
    }
    case 'same-name': {
      const x = grab(m, /存在 (\d+) 个同名 skill（来源：(.+)）$/);
      return x ? { n: x[0], where: x[1] } : null;
    }
    default:
      return {};
  }
}

/** 问题描述按当前语言显示。中文直接用引擎原文；其他语言按规则套模板，认不出的规则保留原文 */
export function issueMessage(issue: IssueMsg, t: T): string {
  if (isZh(t)) return issue.message;
  const k = issue.rule === 'outdated' && issue.message.includes('合并') ? keyOf('iss.outdated.fork') : keyOf(`iss.${issue.rule}`);
  if (!k) return issue.message;
  const v = vars(issue, t);
  return v ? t(k, v) : issue.message;
}

/** 建议文案：只有和引擎原文完全一致的才换成当前语言，否则原样保留（避免译错意思） */
export function suggestionText(issue: IssueMsg, t: T): string | null {
  if (!issue.suggestion) return null;
  if (isZh(t)) return issue.suggestion;
  const k = keyOf(`sug.${issue.rule}`);
  return k && UI.zh[k] === issue.suggestion ? t(k) : issue.suggestion;
}

/** 向导里的证据「原文；建议」：开头的原文和紧跟的建议换成当前语言，其余部分不动 */
export function localizeEvidence(evidence: string, issue: IssueMsg | undefined, t: T): string {
  if (!issue || isZh(t) || !evidence.startsWith(issue.message)) return evidence;
  let rest = evidence.slice(issue.message.length);
  if (issue.suggestion && rest === `；${issue.suggestion}`) rest = t('iss.sep2') + (suggestionText(issue, t) ?? '');
  else if (rest.startsWith('；')) rest = t('iss.sep2') + rest.slice(1);
  return issueMessage(issue, t) + rest;
}
