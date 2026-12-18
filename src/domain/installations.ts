import type { HubGroup, ScanSkill } from '../api/types';

export type InstallFilter = 'all' | 'review' | 'identical' | 'shared';
export type InstallChoice = { action: 'share' | 'disable'; version: string; path: string };

export function installationCount(skills: ScanSkill[], broken: ReadonlySet<string>) {
  const names = new Map<string, number>();
  for (const skill of skills) {
    if (broken.has(skill.id)) continue;
    const count = Math.max(skill.install_count ?? 1, 1 + (skill.also?.length ?? 0));
    names.set(skill.name, (names.get(skill.name) ?? 0) + count);
  }
  return [...names.values()].filter((count) => count > 1).length;
}

export function groupInstallations(groups: HubGroup[]) {
  const byName = new Map<string, HubGroup[]>();
  for (const group of groups) {
    const versions = byName.get(group.name) ?? [];
    versions.push(group);
    byName.set(group.name, versions);
  }
  return [...byName].map(([name, versions]) => {
    const count = versions.reduce((sum, version) => sum + version.writable.length, 0);
    const conflict = versions.some((version) => version.call_conflict);
    const filter: InstallFilter = versions[0].shared ? 'shared' : versions.length > 1 ? 'review' : 'identical';
    const differentVersions = new Set(versions.map((version) => version.version).filter(Boolean)).size > 1;
    const priority = conflict ? 0 : filter === 'review' ? 1 : filter === 'identical' ? 2 : 3;
    return { name, versions, count, filter, conflict, differentVersions, priority };
  }).sort((left, right) => left.priority - right.priority || right.count - left.count || left.name.localeCompare(right.name));
}

export type Installation = ReturnType<typeof groupInstallations>[number];
