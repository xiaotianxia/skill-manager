import { describe, expect, it } from 'vitest';
import { dropWhere } from './evidence';

describe('dropWhere', () => {
  it('去掉中文原文末尾的来源，建议保留', () => {
    expect(dropWhere('存在 2 个同名 skill（来源：~/a/skills、~/b/skills）；保留一个')).toBe('存在 2 个同名 skill；保留一个');
    expect(dropWhere('同名 skill「x」存在多个版本：1.0, 2.0（来源：a、b）')).toBe('同名 skill「x」存在多个版本：1.0, 2.0');
  });

  it('去掉英文的 sources', () => {
    expect(dropWhere('2 skills share this name (sources: a, b); Keep one')).toBe('2 skills share this name; Keep one');
  });

  it('没有来源的文案不动', () => {
    expect(dropWhere('没有找到任何调用记录')).toBe('没有找到任何调用记录');
  });
});
