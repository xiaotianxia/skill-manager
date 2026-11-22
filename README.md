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

## 使用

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

# 执行安全修复（当前只补缺失的 version 字段）
./.venv/bin/python cli.py --fix --version 1.0.0

# 运行测试
./.venv/bin/python -m pytest tests/ -q

# 启动引擎 API（供 GUI 前端调用）
./.venv/bin/python -m skillmanager.api 8765
# 然后前端调用 http://127.0.0.1:8765/api/scan 等端点
```

## 诊断规则

| 规则 | 严重度 | 说明 |
|---|---|---|
| `same-name` | 🔴 critical | 同名 skill 多个，调用冲突 |
| `version-conflict` | 🔴 critical | 同一 skill 多版本并存 |
| `missing-description` | 🟠 error | 无描述，无法被正确触发 |
| `missing-dependency` | 🟠 error | 依赖了不存在的 skill |
| `duplicate-description` | 🟡 warn | 描述相似度高，功能疑似重复 |
| `missing-version` | 🟡 warn | 缺版本号，无法追踪升级 |
| `vague-description` | 🔵 info | 描述过短，触发可能不准 |
| `nonstandard-location` | 🔵 info | 目录不在标准位置 |

## 项目结构

```
skill-manager/
├── cli.py                  # CLI 入口
├── skillmanager/
│   ├── __init__.py
│   ├── models.py           # Skill / Issue 数据模型
│   ├── scanner.py          # 扫描 + frontmatter 解析
│   ├── analyzer.py         # 诊断规则引擎
│   ├── fixer.py            # 半自动修复（安全改动才自动执行）
│   ├── api.py              # HTTP JSON API（引擎服务化，供 GUI 调用）
│   └── reporter.py         # 报告 + 索引输出
├── frontend/
│   └── api.js              # 前端 client（Tauri webview 可直接 import）
├── tests/                  # pytest 测试
├── report.md               # 生成的体检报告
├── skills-index.json       # 生成的统一索引
└── README.md
```

## 修复原则（重要）

Fixer 只做**不会破坏任何东西**的安全修复，危险操作一律只给建议：

| 操作 | 是否自动执行 | 说明 |
|---|---|---|
| 补 `version` 字段 | ✅ 自动 | 缺失版本号，补上无副作用 |
| 移动/统一目录 | ❌ 建议 | 有风险，需人工确认 |
| 删除重复 skill | ❌ 建议 | 需判断留哪个 |
| 补描述 | ❌ 建议 | 需语义理解，不自动写 |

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
