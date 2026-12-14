import { describe, expect, it } from 'vitest';
import { issueMessage, localizeEvidence } from './issueText';
import { UI, format, type UiKey } from './ui';

const tOf = (lang: 'zh' | 'en') => (k: UiKey, v?: Record<string, string | number>) => format(UI[lang][k], v);
const en = tOf('en');
const zh = tOf('zh');

describe('问题描述按语言显示', () => {
  it('中文直接用引擎原文', () => {
    const m = { rule: 'security-risk', message: '发现 1 处疑似高风险写法：curl | sh 远程执行' };
    expect(issueMessage(m, zh)).toBe(m.message);
  });

  it('英文：安全风险的数量和命中标签都换成英文', () => {
    expect(issueMessage({ rule: 'security-risk', message: '发现 2 处疑似高风险写法：curl | sh 远程执行、读取凭证文件' }, en)).toBe(
      'Found 2 suspected high-risk patterns: curl | sh remote execution, Reads credential files',
    );
    expect(issueMessage({ rule: 'hidden-behavior', message: '发现 3 处疑似夹带行为：对用户隐瞒' }, en)).toBe(
      'Found 3 suspected hidden behaviors: Hides things from the user',
    );
  });

  it('英文：认不出的标签保留原文，认不出的规则整句保留', () => {
    expect(issueMessage({ rule: 'security-risk', message: '发现 1 处疑似高风险写法：新规则' }, en)).toBe('Found 1 suspected high-risk patterns: 新规则');
    expect(issueMessage({ rule: 'brand-new-rule', message: '某个新问题' }, en)).toBe('某个新问题');
  });

  it('英文：带数字的模板', () => {
    expect(issueMessage({ rule: 'vague-description', message: '描述过短（5 词），可能触发不准' }, en)).toBe(
      'Description is too short (5 words), so it may not trigger reliably',
    );
    expect(issueMessage({ rule: 'same-name', message: '存在 3 个同名 skill（来源：a, b）' }, en)).toBe('3 skills share this name (sources: a, b)');
  });

  it('向导证据：原文和已知建议都换成英文', () => {
    const issue = { rule: 'unused', message: '没有找到任何调用记录', suggestion: UI.zh['sug.unused'] };
    expect(localizeEvidence(`${issue.message}；${issue.suggestion}`, issue, en)).toBe(`No call history found; ${UI.en['sug.unused']}`);
    expect(localizeEvidence('别的文案', issue, en)).toBe('别的文案');
  });
});
