import type { ScanCapabilities } from '../api/types';

/** 技能卡片上的能力小标签。只是信息，不是问题：不用问题类别的配色，也不参与扣分。 */
export type CapTagKey = 'cap.net' | 'cap.netAny' | 'cap.netWrite' | 'cap.secret' | 'cap.write' | 'cap.exec';

export interface CapTag {
  key: CapTagKey;
  vars?: Record<string, string | number>;
  tone: 'slate' | 'blue' | 'sun';
}

/** 卡片上最多点名几个命令，其余用省略号 */
const EXEC_SHOWN = 2;

/** 卡片只点名动系统、远程、权限的命令；git / python 这类太常见（实测 426 个 skill 里 184 个有命令），只在详情里列 */
const NOTABLE_EXEC = new Set([
  'sudo', 'docker', 'kubectl', 'helm', 'terraform', 'ssh', 'scp', 'rsync', 'crontab', 'launchctl', 'systemctl', 'schtasks',
  'reg', 'osascript', 'rm', 'chmod', 'powershell', 'pwsh',
]);

export function capTags(caps: ScanCapabilities | null | undefined): CapTag[] {
  const s = caps?.summary;
  if (!s) return [];
  const tags: CapTag[] = [];
  if (s.net) tags.push(s.host_count > 0 ? { key: 'cap.net', vars: { n: s.host_count }, tone: 'blue' } : { key: 'cap.netAny', tone: 'blue' });
  if (s.net_write) tags.push({ key: 'cap.netWrite', tone: 'blue' });
  if (s.secret_reads > 0) tags.push({ key: 'cap.secret', vars: { n: s.secret_reads }, tone: 'sun' });
  if (s.outside_writes > 0) tags.push({ key: 'cap.write', vars: { n: s.outside_writes }, tone: 'slate' });
  const exec = (s.exec ?? []).filter((c) => NOTABLE_EXEC.has(c));
  if (exec.length > 0) {
    const cmds = exec.slice(0, EXEC_SHOWN).join(' / ') + (exec.length > EXEC_SHOWN ? ' …' : '');
    tags.push({ key: 'cap.exec', vars: { cmds }, tone: 'slate' });
  }
  // 什么都没检测到就不出标签（卡片上整行不显示）：静态匹配会漏，不能给出「没有外联」这种结论
  return tags;
}
