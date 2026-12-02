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
