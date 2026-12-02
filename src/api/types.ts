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
  /** 来源登记：谁装的、repo、安装时间、来源类型等 */
  origin?: Record<string, unknown>;
  /** 调用记录：count / last_at / history */
  usage?: Record<string, unknown>;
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

export interface ScanResult {
  total: number;
  issue_count: number;
  issues: ScanIssue[];
  skills: ScanSkill[];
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
  detail: string;
  /** 只在真正恢复后出现 */
  applied?: boolean;
}

export interface RestoreResult {
  dry_run: boolean;
  pre_restore_backup: string | null;
  results: RestoreItem[];
}
