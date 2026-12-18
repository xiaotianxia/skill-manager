import { describe, expect, it } from 'vitest';
import type { HubGroup, ScanSkill } from '../api/types';
import { groupInstallations, installationCount } from './installations';

describe('installation groups', () => {
  it('counts repeated names once, including aliases and excluding broken links', () => {
    const skills = [
      { name: 'a', install_count: 2 }, { name: 'a' }, { name: 'b', also: [{}] },
      { name: 'c' }, { name: 'c', id: 'broken' },
    ] as ScanSkill[];
    expect(installationCount(skills, new Set(['broken']))).toBe(2);
  });

  it('prioritizes call conflicts and keeps every version under its name', () => {
    const make = (name: string, version: string, count: number, extra = {}) =>
      ({ name, version, writable: Array(count), ...extra }) as HubGroup;
    const groups = groupInstallations([
      make('linked', '1', 8, { shared: true }), make('same', '1', 3),
      make('different', '1', 2), make('different', '2', 1),
      make('urgent', '1', 1, { call_conflict: true }), make('urgent', '1', 1),
    ]);
    expect(groups.map((g) => g.filter)).toEqual(['review', 'review', 'identical', 'shared']);
    expect(groups[0]).toMatchObject({ name: 'urgent', differentVersions: false, conflict: true });
    expect(groups[1]).toMatchObject({ name: 'different', differentVersions: true, count: 3 });
  });
});
