import { describe, expect, it } from 'vitest';
import { splitPathTail } from './pathTail';

describe('splitPathTail', () => {
  it('保留最后两段作尾部', () => {
    expect(splitPathTail('/Users/me/.claude/plugins/foo/skills')).toEqual(['/Users/me/.claude/plugins', '/foo/skills']);
  });
  it('短路径和非路径不切', () => {
    expect(splitPathTail('/foo/skills')).toBeNull();
    expect(splitPathTail('Claude Code')).toBeNull();
    expect(splitPathTail('~/.agents/skills')).toBeNull();
  });
});
