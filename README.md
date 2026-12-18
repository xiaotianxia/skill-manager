# skill-manager

电脑里 skill 的「体检 + 管家」工具。对标 ESLint 之于代码——不帮你写 skill，帮你让一堆 skill 保持健康、可控、可治理。

## 解决的问题

- 目录混乱、缺乏统一入口
- 版本不一致 / 缺失
- 功能重复、同名冲突
- 依赖混乱、缺失
- 描述含糊导致触发不准
- 更新滞后

## 核心哲学

**先诊断，后治理。** 扫描、打分、报告是安全的第一优先级；自动合并/删改有风险，放后期。

## 架构（四层）

```
Scanner 扫描器  →  Registry 索引库  →  Analyzer 诊断引擎  →  Reporter + Fixer
 遍历多目录源       统一视图           规则 + 严重度          体检报告 / 半自动治理
```

## 命令行（lynx，推荐）

新的命令行入口，子命令式，覆盖诊断 + 大部分治理能力，终端输出按严重度分组、逐条编号；`fix` 不加参数就按规则自动处理安全项（补 version、整理软链、内容完全相同的重复），其余问题用报告里给出的编号配合 `--only` 处理，不需要记规则名或 skill id。命令行本身永久免费、不计次。

```bash
# 首次：装依赖（或 pip install -e . 把 lynx 装到 PATH 上）
python3 -m venv .venv
./.venv/bin/pip install pyyaml

# 扫描（默认全局发现：用户级 + 项目级目录；自定义目录用 --source label:path）
./.venv/bin/python lynx.py scan

# 按推荐方案自动处理安全项；--dry-run 只预览
./.venv/bin/python lynx.py fix
./.venv/bin/python lynx.py fix --dry-run

# 处理报告里编号 #3、#7 这两条（同一份 scan 报告里的编号）
./.venv/bin/python lynx.py fix --only 3,7

# 把某一条标为「不是问题」；--list 看当前已忽略的；--restore 恢复
./.venv/bin/python lynx.py ignore 5 --reason "这是故意的"

# 备份管理 / 列出本机所有放 skill 的目录
./.venv/bin/python lynx.py backups list
./.venv/bin/python lynx.py discover
```

`lynx` 这个名字和桌面应用同名，并不是新造的牌子：
临时文件前缀 `.lynx-`、内容指纹追踪子系统在代码里本来就叫 Lynx。

## 使用（旧版 cli.py 参数，仍兼容）

```bash
# 首次：装依赖
python3 -m venv .venv
./.venv/bin/pip install pyyaml

# 只扫 claude-code + alma-user 两个用户目录
./.venv/bin/python cli.py

# 加上 Alma 内置 bundled skills
./.venv/bin/python cli.py --include-bundled

# 输出 JSON
./.venv/bin/python cli.py --include-bundled --json

# 生成报告文件 + 统一索引
./.venv/bin/python cli.py --include-bundled \
  --out report.md \
  --index-out skills-index.json

# 自定义扫描目录（label:path，可重复）
./.venv/bin/python cli.py --source my-stuff:/path/to/skills

# 调重复检测阈值（默认 0.82）
./.venv/bin/python cli.py --dup-threshold 0.9

# 预览安全修复计划（不落盘）
./.venv/bin/python cli.py --fix-dry-run

# 执行修复（默认只补 version；软链等用 --fix-rules 指定）
./.venv/bin/python cli.py --fix --version 1.0.0

# 运行测试
./.venv/bin/python -m pytest tests/ -q

# 启动引擎 API（供 GUI 前端调用）
./.venv/bin/python -m skillmanager.api 8765
# 然后前端调用 http://127.0.0.1:8765/api/scan 等端点
```

## 诊断规则

规则分两类：**安全**（会伤害你，界面上的「有风险」只算这两类）和**可用性**（会让模型选错、触发不准、加载不了，显示为「需整理」）。

| 规则 | 归类 | 严重度 | 说明 |
|---|---|---|---|
| `security-risk` | 安全风险 | critical / error | 读密钥、远程下载执行、未知外发、提权 |
| `hidden-behavior` | 夹带行为 | error / warn | 隐形字符、伪装指令、预执行命令等 |
| `invalid-frontmatter` | 无法解析 | error | SKILL.md frontmatter 损坏 |
| `broken-symlink` / `double-hop-symlink` / `missing-dependency` | 断链 | error / warn | 软链断了或多跳；依赖了不存在的 skill |
| `same-name` / `version-conflict` | 同名冲突 | critical | 同名、内容不同的多份 |
| `vague-description` / `description-no-trigger` / `missing-description` | 描述过弱 | error / info | 太短、没写触发场景、或没有描述 |
| `unused` | 从没用过 | info | 能读到调用历史的应用里，一次调用记录都没有 |
| `outdated` | 版本落后 | warn / info | 上游有新内容（联网检查，默认关闭） |
| `duplicate-description` | 功能撞车 | warn | 描述高度相似 |
| `missing-version` / `unknown-source` / `sibling-overlap` / `nonstandard-location` | 只作提示 | info | 不进待处理、不扣分；版本由 Lynx 按内容指纹追踪 |

健康度：每个 skill 按最严重的问题计分，可用性问题最多按 error 扣分。

任何一条问题都可以标为「不是问题」：记在 `~/.skill-manager/ignores.json`，不改 skill 文件；涉及的 skill 内容一变就重新提示，CLI 和桌面端一起生效。

## 项目结构

```
skill-manager/
├── cli.py                  # CLI 入口（和桌面端共用同一个引擎）
├── skillmanager/
│   ├── engine.py           # 扫描 → 来源 → 内容指纹 → 调用记录 → 规则 → 忽略过滤，CLI 和 API 共用
│   ├── scanner.py / discovery.py                                       # 扫描与全局发现
│   ├── analyzer.py / checks.py / security.py / hidden.py / outdated.py  # 诊断规则
│   ├── provenance.py / fingerprints.py / usage.py                       # 来源、内容指纹、调用记录
│   ├── fixer.py / hub.py / backup.py                                    # 治理写盘、收拢多份安装、备份与回滚
│   ├── ignores.py / history.py                                          # 「不是问题」、健康度历史
│   └── api.py              # 本地 HTTP API（桌面端调用）
├── src/                    # 桌面端前端（React + Vite）
├── src-tauri/              # 桌面端外壳（Tauri 2）
├── tools/build_engine.sh   # 把引擎冻结成单文件 sidecar
└── tests/                  # pytest
```

## 修复原则（重要）

默认只读；所有写操作先预览、逐项确认、写入前自动备份、随时可回滚。

| 操作 | 方式 |
|---|---|
| 停用安全风险 / 夹带行为 / 从没用过的 skill | 向导里逐个确认，先备份再移走 |
| 删除夹带的涉嫌语句、标记为信任 | 向导里逐个确认 |
| 双跳软链改指真身、移除断链 | 向导里确认，幂等 |
| 同名冲突 / 功能撞车选留一份 | 向导里选保留哪一份，另一份先备份再停用 |
| 收拢多份安装 | 收拢向导 |
| 标为「不是问题」 | 任意问题都可以，不改文件 |
| 补 `version` | 不再作为问题；只在 `--fix` 时显式使用 |
| 改写描述、合并内容 | 不自动做，只给建议 |

## 打包

```bash
npm run build:engine   # PyInstaller 冻结引擎 → src-tauri/binaries/lynx-engine-<target>
npm run release        # 冻结引擎 + tauri build，引擎作为 sidecar 打进安装包，用户不需要装 Python
```

桌面壳启动顺序：优先用 `LYNX_ENGINE` 指定的引擎 → 安装包里的 sidecar → 开发时的 `.venv`；握手后轮询 `/api/health`，就绪才打开界面。

## 产品化路线（对外发布 + 变现）

**定位**：skill 的 ESLint —— 扫一遍 skill 目录，告诉你哪些重复、冲突、该删该并。

**变现模型**：一次性买断（本地高级能力），更新检测走社区公共 registry 避免自建后端烧钱。

- [x] MVP：扫描 + 索引 + 体检报告（只诊断）
- [x] `--fix` 半自动修复 + 测试地基
- [ ] PyPI 打包（`pip install skill-manager`）
- [ ] 单二进制分发
- [ ] 规则引擎插件化（护城河，社区可贡献规则）
- [ ] 多生态格式适配（Claude / Alma / OpenAI）
- [ ] 输出 SARIF 支持 CI 集成
- [ ] 更新检测（社区公共 registry）
- [ ] 依赖图可视化
