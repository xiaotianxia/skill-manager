// 引擎 HTTP 接口的数据结构（见 skillmanager/api.py）。

export type Severity = "critical" | "error" | "warn" | "info";

export interface ScanSkill {
  id: string;
  name: string;
  path: string;
  source: string;
  description: string;
  version: string | null;
  file_count: number;
  /** 同一 skill 的内容在多处被安装的次数（归并后） */
  install_count?: number;
  /** 来源登记：谁装的、repo、安装时间、来源类型等 */
  origin?: Record<string, unknown>;
  /** 调用记录：count / last_at / history */
  usage?: Record<string, unknown>;
  /** Lynx 记录的内容指纹：代替不可信的 frontmatter version */
  fingerprint?: { hash: string; first_seen?: string; changed_at?: string };
  /** 卡片之外它还在哪些位置（软链、同内容副本）；只有一处时没有这个字段 */
  also?: Array<{ path: string; source: string; link?: boolean }>;
}

export interface ScanIssue {
  rule: string;
  severity: Severity;
  message: string;
  /** 展示用名字，可能重名 */
  skills: string[];
  /** 精确引用，程序化处理一律用它 */
  skill_ids: string[];
  suggestion?: string;
  data?: Record<string, unknown>;
}

export type HealthReason = 'scan' | 'fix' | 'hub' | 'restore';

/** 一条健康度快照：sigs 是 [这种问题组合的 (rule, severity) 列表, skill 数]，分数由前端按同一套权重现算 */
export interface HealthSnapshot {
  at: string;
  reason: HealthReason;
  /** 检查规则签名：变了说明规则更新过 */
  rules: string;
  total: number;
  sigs: [Array<[string, string]>, number][];
}

/** 用户标为「不是问题」、现在还生效的一条 */
export interface IgnoredEntry {
  key: string;
  rule: string;
  skill_ids: string[];
  skills: string[];
  reason: string;
  at: number | null;
}

export interface ScanResult {
  total: number;
  issue_count: number;
  issues: ScanIssue[];
  skills: ScanSkill[];
  /** 只有全局扫描才有：近 30 天的健康度快照（含窗口前最后一条，用来算环比） */
  history?: HealthSnapshot[];
  /** 标为「不是问题」的条目（已从 issues 里去掉） */
  ignored?: IgnoredEntry[];
}

export interface FixItem {
  skill: string;
  skill_id: string;
  action: string;
  status: string;
  applied: boolean;
  detail: string;
}

export interface FixResult {
  dry_run: boolean;
  backup_dir: string | null;
  results: FixItem[];
  /** 真正写盘时带回：按修复结果就地更新后的扫描结果，界面直接用它刷新，不再全盘扫描 */
  scan?: ScanResult;
}

/** /api/progress：扫描进度快照。pct 是 0~1；eta_s 是预计剩余秒数（出错时为 null） */
export interface ScanProgressInfo {
  state: 'idle' | 'running' | 'done' | 'error';
  stage: string | null;
  stage_index: number;
  stage_count: number;
  pct: number;
  elapsed_s: number;
  eta_s: number | null;
  expected_s: number;
  first_run: boolean;
}

/** /api/backups：一行一个备份包（见 skillmanager/backup.py 的 list_backups）。时间都是 epoch 秒 */
export interface BackupRow {
  id: string;
  size: number;
  pinned: boolean;
  created: number;
  op: string | null;
  entries: number;
  skills: number;
  security: boolean;
  error: string | null;
  status: 'ok' | 'restored' | 'corrupt';
  restored_at: number | null;
  suggest_cleanup: 'restored' | 'expired' | null;
}

export interface BackupList {
  backups: BackupRow[];
  total_bytes: number;
  size_warning: boolean;
}

export type RestoreStatus = 'ready' | 'unchanged' | 'conflict' | 'refused' | 'restored' | 'failed';

export interface RestoreItem {
  index: number;
  skill_id: string | null;
  action: string | null;
  path: string;
  kind: string;
  status: RestoreStatus;
  /** 机器可读的原因（如 target-missing：原位置已不存在），界面按它判断，不比对 detail 文案 */
  code?: string;
  detail: string;
  /** 只在真正恢复后出现 */
  applied?: boolean;
}

export interface RestoreResult {
  dry_run: boolean;
  pre_restore_backup: string | null;
  results: RestoreItem[];
  /** 真正写盘且请求时带了 rescan：引擎在同一个请求里顺带做的全局扫描，界面直接用它刷新 */
  scan?: ScanResult;
}

/** /api/hub/plan 与 /api/hub/apply：重复安装收拢（见 skillmanager/hub.py） */
export interface HubInstall {
  id: string;
  path: string;
  source: string;
  agent: string;
  scope: string;
}

export interface HubGroup {
  name: string;
  content_hash: string;
  /** 可写副本（user/project），收拢会动这些 */
  writable: HubInstall[];
  /** 只读副本（plugin/builtin/runtime、.app 内），只展示不动作 */
  readonly: HubInstall[];
  canonical: string;
  target: string;
}

export interface HubPlan {
  hub_default: string;
  hub: string;
  groups: HubGroup[];
}

export interface HubResultItem {
  name: string;
  status: 'planned' | 'skipped' | 'done' | 'failed';
  detail: string;
  links: number;
  backup?: string;
}

export interface HubApplyResult {
  dry_run: boolean;
  hub: string;
  results: HubResultItem[];
  backups: string[];
  /** 真正写盘且请求时带了 rescan：引擎在同一个请求里顺带做的全局扫描，界面直接用它刷新 */
  scan?: ScanResult;
}
