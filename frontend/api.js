// skill-manager API 前端 client（供 Tauri webview / 浏览器使用）
// 引擎侧运行 HTTP 服务后，前端只需 import 这个文件。
//
// 鉴权：/api/scan、/api/fix 需要 token（引擎启动时随机生成，由 Tauri 拉起进程时读取并注入）。
// 用法：先 setToken(token)，或在页面里预设 window.__SKILLMANAGER_TOKEN__。

let BASE = "http://127.0.0.1:8765";
let TOKEN = (typeof window !== "undefined" && window.__SKILLMANAGER_TOKEN__) || "";

export function setToken(token) {
  TOKEN = token;
}

export function setBase(base) {
  BASE = base;
}

async function post(path, body) {
  const res = await fetch(BASE + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-SkillManager-Token": TOKEN },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error || `HTTP ${res.status}`);
  }
  return res.json();
}

export const skillManager = {
  health: async () => {
    const res = await fetch(`${BASE}/api/health`);
    return res.json();
  },
  // options: { sources, use_defaults, include_bundled, dup_threshold }
  // sources 追加到默认目录；use_defaults:false 时只扫 sources。
  scan: (options = {}) => post("/api/scan", options),
  // options 同上，另有 { dry_run (默认 true), version }。真正写盘必须显式传 dry_run:false。
  fix: (options = {}) => post("/api/fix", options),
};
