import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Tauri 约定：固定端口、不清屏，让 tauri dev 能看到 Rust 侧的日志。
export default defineConfig({
  plugins: [react()],
  base: "./",
  clearScreen: false,
  server: { host: "127.0.0.1", port: 5173, strictPort: true },
  build: { outDir: "dist", target: "safari15", emptyOutDir: true },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
});
