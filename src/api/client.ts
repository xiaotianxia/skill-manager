import type { FixResult, ScanProgressInfo, ScanResult } from "./types";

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

async function request<T>(path: string, body?: unknown): Promise<T> {
  const { api, token } = runtime();
  let res: Response;
  try {
    res = await fetch(api + path, {
      method: body === undefined ? "GET" : "POST",
      headers: { "Content-Type": "application/json", "X-SkillManager-Token": token },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("engine-unreachable");
  }
  if (!res.ok) {
    const payload = (await res.json().catch(() => ({}))) as { error?: string };
    throw new ApiError(payload.error ?? `HTTP ${res.status}`, res.status);
  }
  return (await res.json()) as T;
}

export const lynxApi = {
  /** 全局扫描：按发现结果覆盖用户级、项目级、插件（只读）、运行态（只读）；不传 scopes 用引擎默认范围 */
  scan: () => request<ScanResult>("/api/scan", { global: true, slim: true }),
  /** 扫描进行时轮询：阶段、百分比、已用和预计剩余时间（引擎按真实处理量上报） */
  progress: () => request<ScanProgressInfo>("/api/progress", {}),
  /** 真正写盘：dry_run 必须显式关闭；skillIds 限定只处理这些 skill */
  fix: (skillIds: string[]) =>
    request<FixResult>("/api/fix", { dry_run: false, skill_ids: skillIds, global: true }),
  /** 用系统文件管理器打开 skill 目录；只传 id，路径由引擎解析 */
  openSkill: (skillId: string) => request<{ opened: string }>("/api/open", { skill_id: skillId, global: true }),
};
