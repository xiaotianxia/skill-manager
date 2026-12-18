import { describe, expect, it } from 'vitest';
import type { CapSummary } from '../api/types';
import { capTags } from './caps';

const sum = (s: Partial<CapSummary>): { summary: CapSummary } => ({
  summary: { hosts: [], host_count: 0, net: false, net_write: false, secret_reads: 0, outside_writes: 0, exec: [], env: [], ...s },
});

describe('capTags', () => {
  it('没有能力清单就不出标签', () => {
    expect(capTags(null)).toEqual([]);
    expect(capTags({})).toEqual([]);
  });

  it('什么都没检测到：不出标签', () => {
    expect(capTags(sum({}))).toEqual([]);
  });

  it('联网、外发、读敏感文件、写目录外、命令按顺序出', () => {
    const tags = capTags(sum({ net: true, host_count: 3, net_write: true, secret_reads: 1, outside_writes: 2, exec: ['docker', 'npm', 'sudo', 'ssh'] }));
    expect(tags.map((t) => t.key)).toEqual(['cap.net', 'cap.netWrite', 'cap.secret', 'cap.write', 'cap.exec']);
    expect(tags[0].vars).toEqual({ n: 3 });
    expect(tags[4].vars).toEqual({ cmds: 'docker / sudo …' });
  });

  it('只有 git / python 这类常见命令：卡片上不出命令标签', () => {
    expect(capTags(sum({ exec: ['git', 'python3'] }))).toEqual([]);
  });

  it('联网但地址是变量拼的：不报个数', () => {
    expect(capTags(sum({ net: true })).map((t) => t.key)).toEqual(['cap.netAny']);
  });
});
