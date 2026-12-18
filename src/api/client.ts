import type { BackupList, FixResult, HubApplyResult, HubPlan, RestoreResult, ScanProgressInfo, ScanResult } from "./types";

interface Runtime {
  api: string;
  token: string;
}

declare global {
  interface Window {
    /** Tauri 壳在引擎握手后通过 initialization_script 注入 */
    __LYNX__?: Partial<Runtime>;
  }
}

function runtime(): Runtime {
  const injected = window.__LYNX__ ?? {};
  return {
    api: injected.api ?? import.meta.env.VITE_LYNX_API ?? "http://127.0.0.1:8765",
    token: injected.token ?? import.meta.env.VITE_LYNX_TOKEN ?? "",
  };
}

export class ApiError extends Error {
  constructor(message: string, readonly status?: number) {
    super(message);
    this.name = "ApiError";
  }
}

/** timeoutMs：只给只读、本该很快返回的接口设。超时报 engine-timeout，和连不上（engine-unreachable）区分开 */
async function request<T>(path: string, body?: unknown, timeoutMs?: number): Promise<T> {
  const { api, token } = runtime();
  const ctrl = timeoutMs ? new AbortController() : undefined;
  const timer = ctrl ? window.setTimeout(() => ctrl.abort(), timeoutMs) : undefined;
  try {
    let res: Response;
    try {
      res = await fetch(api + path, {
        method: body === undefined ? "GET" : "POST",
        headers: { "Content-Type": "application/json", "X-SkillManager-Token": token },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: ctrl?.signal,
      });
    } catch {
      throw new ApiError(ctrl?.signal.aborted ? "engine-timeout" : "engine-unreachable");
    }
    if (!res.ok) {
      const payload = (await res.json().catch(() => ({}))) as { error?: string };
      throw new ApiError(payload.error ?? `HTTP ${res.status}`, res.status);
    }
    return (await res.json()) as T;
  } catch (e) {
    // 读响应体时超时：fetch 已经返回，body 被中断，抛的是 AbortError
    if (ctrl?.signal.aborted && !(e instanceof ApiError)) throw new ApiError("engine-timeout");
    throw e;
  } finally {
    if (timer !== undefined) window.clearTimeout(timer);
  }
}

/** 超时只给只读、本该很快返回的接口。扫描 / 修复 / 恢复 / 收拢可能跑很久（靠 /api/progress 显示进度）；
 * 写盘类接口超时了也不代表没写，前端放弃等待反而会和磁盘状态对不上，所以都不设。 */
const T_PROGRESS = 5000;
const T_OPEN = 20000; // 引擎刚启动、表里没有时会轻量扫一遍目录
const T_LIST = 15000;

export const lynxApi = {
  /** 全局扫描：按发现结果覆盖用户级、项目级、插件（只读）、运行态（只读）；不传 scopes 用引擎默认范围 */
  scan: () => request<ScanResult>("/api/scan", { global: true, slim: true }),
  /** 上次全局扫描存下的结果（不扫描）：启动时有就直接用；cached=false 表示没扫过或结果已作废 */
  lastScan: () => request<{ cached: boolean; scan?: ScanResult }>("/api/scan/last", {}, T_LIST),
  /** 扫描进行时轮询：阶段、百分比、已用和预计剩余时间（引擎按真实处理量上报） */
  progress: () => request<ScanProgressInfo>("/api/progress", {}, T_PROGRESS),
  /** 真正写盘：dry_run 必须显式关闭；skillIds 限定只处理这些 skill；rules 不传时引擎只补 version */
  /** trustIds：夹带行为里标记为信任的 skill，不动文件，只记内容哈希 */
  /** ignore：标为「不是问题」的问题（不动文件，内容一变会重新提示），ignoreReason 是用户写的原因 */
  fix: (
    skillIds: string[],
    rules?: string[],
    trustIds?: string[],
    stripIds?: string[],
    ignore?: { rule: string; skill_ids: string[] }[],
    ignoreReason?: string,
  ) =>
    request<FixResult>("/api/fix", {
      dry_run: false,
      skill_ids: skillIds,
      global: true,
      slim: true,
      ...(rules ? { rules } : {}),
      ...(trustIds?.length ? { trust_ids: trustIds } : {}),
      ...(stripIds?.length ? { strip_ids: stripIds } : {}),
      ...(ignore?.length ? { ignore, ignore_reason: ignoreReason ?? "" } : {}),
    }),
  /** 用系统文件管理器打开 skill 目录；只传 id，路径由引擎解析 */
  revealUsage: (file: string) => request<{ revealed: string }>("/api/usage/reveal", { file }, T_OPEN),
  openSkill: (skillId: string) => request<{ opened: string }>("/api/open", { skill_id: skillId, global: true }, T_OPEN),
  /** 用编辑器打开 skill 里的文件并定位到行；file 是相对 skill 目录的路径，绝对路径由引擎解析。located=false 表示没找到能跳行的编辑器 */
  openFile: (skillId: string, at: { file?: string; line?: number; anchor?: string }) =>
    request<{ opened: string; line: number; editor: string | null; located: boolean }>("/api/open-file", {
      skill_id: skillId,
      ...(at.file ? { file: at.file } : {}),
      ...(at.line ? { line: at.line } : {}),
      ...(at.anchor ? { anchor: at.anchor } : {}),
      global: true,
    }, T_OPEN),
  /** 备份包列表（新的在前） */
  backups: (verify = false) => request<BackupList>("/api/backups", { verify }, verify ? undefined : T_LIST),
  restoreBackup: (id: string, opts: { dryRun: true } | { dryRun: false; approvals: Record<string, string> }) =>
    request<RestoreResult>("/api/backups/restore", {
      backup_id: id,
      dry_run: opts.dryRun,
      ...(opts.dryRun ? {} : { approvals: opts.approvals, rescan: true }),
    }),
  pinBackup: (id: string, pinned: boolean) =>
    request<{ id: string; pinned: boolean }>("/api/backups/pin", { backup_id: id, pinned }),
  deleteBackup: (id: string) => request<{ deleted: string }>("/api/backups/delete", { backup_id: id }),
  /** 用系统文件管理器打开备份目录；路径由引擎决定 */
  openBackupFolder: () => request<{ opened: string }>("/api/backups/open", {}),
  /** 清空历史数据：删除全部备份包（含置顶的） */
  clearBackups: () => request<{ deleted: number }>("/api/backups/clear", {}),
  /** 取消「不是问题」：引擎顺带全局扫描并带回结果 */
  restoreIgnores: (keys: string[]) =>
    request<{ restored: number; scan?: ScanResult }>("/api/ignores/restore", { keys, rescan: true }),
  /** 重复安装收拢候选（只读）；hub 可选覆盖默认共享目录 */
  hubPlan: (hub?: string) => request<HubPlan>("/api/hub/plan", hub ? { hub } : {}),
  /** 用系统文件管理器打开收拢候选里的某处安装；引擎只放行候选里出现过的位置 */
  hubOpen: (path: string) => request<{ opened: string }>("/api/hub/open", { path }, T_OPEN),
  /** 执行收拢；dryRun 默认 true 只预览 */
  hubApply: (names: string[], opts: { dryRun: true; hub?: string } | { dryRun: false; hub: string; revision: string },
    disableOthers: Record<string, string> = {}) =>
    request<HubApplyResult>("/api/hub/apply", {
      names,
      disable_others: disableOthers,
      dry_run: opts.dryRun,
      ...(opts.hub ? { hub: opts.hub } : {}),
      ...(opts.dryRun ? {} : { rescan: true, revision: opts.revision }),
    }),
};
