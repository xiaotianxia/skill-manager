# AGENTS.md

skill 的「体检 + 管家」工具：扫描、诊断、治理本地 AI agent skill。引擎同时被 CLI、本地 HTTP API、Tauri 桌面端共用。

## 布局

- `lynx.py` / `cli.py`：CLI 入口（lynx 为新入口，cli.py 旧参数兼容）
- `skillmanager/`：Python 引擎（扫描、诊断规则、治理写盘、忽略、备份、API），三路调用共用，语义不能漂移
- `src/`：React 18 + Vite + TS 桌面前端；纯逻辑放 `src/domain`，组件放 `src/components`
- `src-tauri/`：Tauri 2 外壳，引擎以 PyInstaller sidecar 接入
- `tests/`：pytest（36 个文件）；前端测试就近放在 `src/` 下 `*.test.ts`
- `design/`：HTML 原型；`docs/`：产品与问题文档；`tools/`：打包脚本

## 常用命令

```bash
# Python 环境（唯一第三方依赖 pyyaml）
./.venv/bin/python lynx.py scan

# 后端测试
./.venv/bin/python -m pytest tests/ -q

# 前端
npm run typecheck
npm test
npm run build:web

# 打包：先冻结引擎 sidecar，再打安装包
npm run build:engine
npm run release
```

## 必须遵守的设计约束

1. **默认只读**。所有写盘操作先预览、逐项确认、写入前自动备份、可回滚；不得绕过 `fixer.py` 直接删改 skill 文件。
2. **测试隔离**。夹具已把 `SKILLMANAGER_HOME` 指向临时目录；用例不得读写真实 `~/.skill-manager`，新测试也必须落在临时目录。
3. **诊断规则分两类**：安全风险 / 可用性问题，严重度常量在 `skillmanager/models.py`；改判定逻辑要同步 CLI 报告、API 输出、前端展示三处。
4. **「不是问题」记录在忽略文件**（`~/.skill-manager/ignores.json`），不改 skill 内容；skill 内容变更后忽略自动失效。
5. Python 文件保持 `from __future__ import annotations`；引擎模块间用相对导入，不引入新的全局路径硬编码。

## 补充原则

- 规则和约定踩过两次坑再补进本文件；子目录专属规则另写该目录下的 `AGENTS.md`。
- 改引擎行为后，先跑 `pytest tests/ -q`；改前端后先过 `npm run typecheck`。
