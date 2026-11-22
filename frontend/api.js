// skill-manager API 前端 client（供 Tauri webview / 浏览器使用）
// 引擎侧运行 HTTP 服务后，前端只需 import 这个文件。

const BASE = "http://127.0.0.1:8765";

async function post(path, body) {
  const res = await fetch(BASE + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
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
  scan: (options = {}) => post("/api/scan", options),
  fix: (options = {}) => post("/api/fix", options),
};
