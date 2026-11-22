# Skill 调用次数统计 — 技术调研

> 状态：调研结论（2026-11-21）
> 关联：PRD.md「增量功能 ② 触发遥测 + 冷 skill 检测」

## 一句话结论

没有统一埋点，但「调用」= agent 读 SKILL.md 的动作，日志里有痕迹，可事后解析统计。

## 核心机制

skill 被调用时，agent 一定会用 `read` 工具读它的 `SKILL.md`，这个 tool call 被原样写进会话日志。所以**扫日志就能重建调用次数**。

## 实测（本机）

- **pi 日志** `~/.pi/agent/sessions/*/*.jsonl`：搜 `toolCall.name == "read"` 且 `path` 以 `/skills/<名>/SKILL.md` 结尾 → 共 **14 次**，最多是 `lark-base`、`lark-apps`（各 3 次）。
- **Claude Code 日志** `~/.claude/projects/*/*.jsonl`：skill 出现在 `attachment.type:"mcp_instructions_delta"` 里（「指令被注入」信号，比「调用」略宽）。

⚠️ 坑：system prompt 里的 `<available_skills>` 是每次会话都列一遍的目录，**不算调用**，必须精确匹配 read tool call，不能 grep 文件名。

## 三种路线对比

| 路线 | 评价 |
|---|---|
| **A. 扫日志（推荐）** | 零侵入零依赖，已验证可行。缺点：只覆盖 pi + Claude Code，其它 harness 无日志 |
| B. 文件系统监控 | ❌ atime 在 macOS 不更新，拿不到「谁读的」 |
| C. 埋点 hook | ❌ 侵入 harness，违背只读哲学 |

## 结论

之前判「冷 skill 检测」低可行是因为「缺埋点」——**现在上调一档**：日志解析在 pi 上已验证可行，只是调用次数只能当**下界估计**（只统计 pi + Claude Code，从安装日起回溯）。

## 落地计划

做 `UsageAdapter`（per-harness parser → 归一化事件 `{skill, ts, action, harness}`），先实现 pi + claude 两个 parser。

```
UsageAdapter
├── PiParser       # ~/.pi/agent/sessions/*/*.jsonl
│                    toolCall.name == "read" && path 以 /skills/<名>/SKILL.md 结尾
├── ClaudeParser   # ~/.claude/projects/*/*.jsonl
│                    attachment.type == "mcp_instructions_delta"
└── 归一化事件      # {skill, ts, action, harness}
```
