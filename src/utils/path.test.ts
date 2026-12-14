import { describe, expect, it } from 'vitest';
import { midEllipsis, shortHome } from './path';

describe('shortHome', () => {
  it('缩短各平台的主目录', () => {
    expect(shortHome('/Users/me/.claude/skills/pdf')).toBe('~/.claude/skills/pdf');
    expect(shortHome('/home/me/.codex/skills/pdf')).toBe('~/.codex/skills/pdf');
    expect(shortHome('C:\\Users\\me\\.claude\\skills')).toBe('~\\.claude\\skills');
    expect(shortHome('/opt/skills/pdf')).toBe('/opt/skills/pdf');
    expect(shortHome('/Users/meme')).toBe('~');
  });
});

describe('midEllipsis', () => {
  it('保留头尾', () => {
    const p = '~/Desktop/projects/very/long/path/to/some/skills/my-skill';
    const s = midEllipsis(p, 30);
    expect(s.length).toBe(30);
    expect(s.startsWith('~/Desktop')).toBe(true);
    expect(s.endsWith('my-skill')).toBe(true);
    expect(midEllipsis('short', 30)).toBe('short');
  });
});
