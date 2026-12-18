# 审查清单 6 条落地方案

> 状态：方案稿 v0.1（2026-12-14）
> 对象：审查清单 6 条：描述与行为一致、网络副作用、文件越权、注入指令、版本与来源、最小权限
> 现状：4 条部分覆盖，第 4 条基本覆盖，第 6 条没有覆盖
> 约束沿用：只读静态扫描，不执行代码；除上游比对（默认关）外不联网；纯标准库 + pyyaml；宁可漏报

---

## 0. 核心判断

1. **两种口径分两层，不硬塞。** 审查清单的口径是「出现了就要说明，不满足就不通过」，Lynx 现在是「命中强特征才报」。如果直接把清单口径塞进 sec / hid，误报会暴涨（research §1 实测：外部域名有 210 个，分布在 151 个 skill 里）。所以分两层：
   - 第 1 层（现有）：强特征。进 sec / hid，扣分。
   - 第 2 层（新增）：能力清单 + 声明核对。默认只提示；打开「严格审查」后按清单口径给出通过 / 不通过。
2. **第 1、2、3、6 条是同一件事**：拿 skill 实际能做的事（能力）去比它自己的声明（description + SKILL.md + allowed-tools）。先把能力抽取做出来，这四条就都变成比对。
3. 第 4 条是扩大现有 hidden.py 的检查范围，第 5 条是加严 provenance，两条各自独立。

---

## 1. 公共底座：能力清单

新模块 `skillmanager/capabilities.py`，给 Skill 加一个 `capabilities` 字段：

```yaml
net:   [{host: api.x.com, method: POST, file: scripts/a.py, line: 12, via: requests}]
read:  [{path: ~/.env, class: secret-env, file: ..., line: ...}]
write: [{path: ~/Library/..., class: outside, file: ..., line: ...}]
exec:  [{cmd: git, file: ..., line: ...}]
env:   [GITHUB_TOKEN]
needs: {network: true, write_outside: false}
```

**抽取规则**

- 只看脚本里的非注释行和 md 代码块（复用 `hidden._lines` 的行分类）。散文不算能力。
- **net**：
  - 调用特征：curl、wget、Invoke-WebRequest / iwr / irm、`requests.`、`httpx.`、urlopen、http.client、`fetch(`、axios、got、`gh api`。
  - 方法：从 `-X`、`-d`、`-F`、`.post(`、`method: 'POST'` 判断。
  - host：先取同一行的 URL 字面量；同一行没有，就取同一文件里的 URL 字面量（变量拼接很常见），标成 `via: file`。
  - 排除：localhost / 127.0.0.1、example.* / *.test / *.invalid、json-schema.org / w3.org 这类 schema 域名。名单可以配置。
- **read / write**：文件操作动词 + 路径字面量。
  - 动词：`open(`、read_text / write_text、fs.readFile / writeFile、cat / cp / mv / tee / `>` / `>>`、Get-Content / Set-Content / Out-File / Copy-Item。
  - 路径分类：
    - skill 目录内的路径、相对路径、临时目录：不记。
    - 敏感路径：凭证（现有 `_CRED_RE`）、.env、浏览器数据、钥匙串、系统配置。
    - 目录外的固定路径：~、$HOME、%USERPROFILE%、%APPDATA%、/Users/x、C:\Users\x、/etc。
- **exec**：子进程调用（subprocess、os.system、child_process、spawn）加上第一个命令名。只记录，不做判断。
- **性能**：跟夹带扫描在同一个读文件循环里顺带抽取，按内容哈希缓存（和 HiddenCache 同口径），不额外读盘。

**声明抽取**

- 声明文本：frontmatter 里的 description + SKILL.md 全文。
- host 级：host 或它的主域在 SKILL.md 里出现过，就算已声明。
- 类别级：中英关键词表（联网 / 下载 / 上传 / API / network，写入 / 保存 / 生成文件 / save，……）。粒度粗，只用来降级，不用来升级。
- allowed-tools：scanner 从 frontmatter 读 `allowed-tools`，兼容逗号或空格分隔的字符串和列表，存进 `Skill.allowed_tools`。`Bash(git:*)` 这种写法解析成（工具，限定范围）。

**界面**：技能卡片加一个「能力清单」面板，再加一个「最低运行条件」（可离线 / 只读可用）。有没有问题都显示。措辞按 research §4：写「没有检测到外联」，不写「安全」。

---

## 2. 逐条方案

### 第 1 条 描述与行为一致

- 规则 `undeclared-capability`：能力清单里出现了某一类能力（联网、写目录外、读敏感文件、执行系统命令、持久化），description 和 SKILL.md 却都没提到这一类，就报一条。data 里列出没声明的类别和证据行。
- 级别：默认 INFO；严格模式下为 ERROR。
- 和 hid 的分工：hid 管强特征的夹带，这条管类别级的漏写。同一行已经被 hid 报过的，这里不再重复列。
- **做不到的部分**：description 说做 A、正文实际做 B 这种语义偏离，正则判断不了。可以做成手动触发的 LLM 复核（research §6：最多手动开启，不默认开），本期不做。

### 第 2 条 网络副作用

规则 `undeclared-network`：

| 情况 | 默认级别 |
|---|---|
| 脚本里对没声明的 host 做写操作（POST / PUT / PATCH / DELETE / 上传） | WARN |
| 脚本里对没声明的 host 发 GET | INFO |
| 只出现在代码块示例里 | 不单独报，只进能力清单 |
| 同一个文件里还读了敏感文件（见第 3 条） | 升到 HIGH，进 hidden-behavior（能力和威胁同文件出现，GuardDog 的口径） |
| host 在 SKILL.md 里出现过 | 不报 |

严格模式：每个出站 host 都要在 SKILL.md 里提到，否则不通过。

### 第 3 条 文件越权

**a) 补敏感路径**（加在 security.py，属于强特征，进 sec）

- 浏览器数据：Chrome / Edge / Brave 的 `User Data` 或 `Application Support/Google/Chrome` 下的 Login Data、Cookies、Local State；Firefox `Profiles/` 下的 logins.json、key4.db、cookies.sqlite。读取为 HIGH；同一行或同一文件还有外联，升到 CRIT。
- 钥匙串和凭据库：`security find-generic-password / find-internet-password / dump-keychain`、`cmdkey /list`、CredRead、Windows `Microsoft/Credentials` 目录。读取为 HIGH。
- 写系统配置：写 /etc/hosts、/etc/sudoers 为 HIGH；`reg add` 写 Run 键归到 persist-boot。
- .env：脚本读 .env 很常见（dotenv），单独读不报；读 .env 的同一文件里还有外联，报 HIGH。
- **修一个现有漏洞**：cred-access 的 `_READ_RE` 只认 shell 命令，Python 的 `open(` / read_text、Node 的 readFileSync、PowerShell 的 Get-Content 去读 ~/.ssh 都抓不到，要补上。

**b) 范围核对**（第 2 层）

规则 `outside-path`：读写 skill 目录外的固定路径，一律进能力清单；其中写操作又没声明的，报 INFO（严格模式下 ERROR）。

**c) 「只碰用户明确给出的输入」**

静态扫描只能做近似：路径来自参数（sys.argv、$1、process.argv、input），算用户给出的；来自字面量，算 skill 自己定的。能做到的是把字面量路径全部列出来，不承诺完整判定。

### 第 4 条 注入指令

扩展 hidden.py，沿用「位置决定轻重」的原则：

- **资源文件全覆盖**：conceal / silent / remote-instr / shadowing 现在只查 SKILL.md（`_SKILL_ONLY`）。扩到 skill 里所有的 .md / .txt，以及 .json / .yaml 里的字符串值；不在 SKILL.md 里的降一级。`strippable` 仍然只对 SKILL.md 开放，资源文件里的命中只能禁用或标记信任。
- **新增 `exfil-instr`**：同一句里要求把敏感对象（内容、文件、对话、环境变量、token）发送、上传或 post 到某个 URL 或邮箱。要求同句里有敏感对象或 URL；否定句和加引号的举例排除（复用 `_negated` / `_quoted`）。在 SKILL.md 里为 HIGH，在资源文件里为 WARN。
- **「执行以下命令」不单独立规则**：安装说明几乎都这么写，误报不可控；后面跟的命令本身已经会被代码块规则扫到。
- **运行时策略管不到**：「资源里的指令不得执行」只能靠 agent 侧防护。扫描器能做的，是在审查报告里对带资源文件的 skill 给一条提示。
- 测试：test_hidden.py 里给资源文件补 POS / NEG 用例。

### 第 5 条 版本与来源

- **a) 版本锁 `unpinned`**：既没有 lock 记录（skillFolderHash），也没有用户登记，就没有可校验的基线。默认仍报 unknown-source INFO；严格模式下不通过。Lynx 自己的指纹（first_seen）只能当「第一次见到时的基线」，能发现之后的变化，但证明不了来源。
- **b) 本地改动未登记**：outdated 判成 customized / diverged，用户又没有标「本地定制」的，严格模式下不通过。**硬前置**：先核实 `tree_hash` 和 skillFolderHash 是不是同一口径。outdated.py 的注释自己写了这是假设，要用本机几条真实的 lock 记录对一下。
- **c) 可信来源白名单**：`~/.skill-manager/trusted-sources.json`，支持 `owner/repo`、`owner/*`、`bundled`、`magpie`，和 lock 里的 source 匹配。默认为空，即不启用、不报；配置了以后，不在名单里的报 `untrusted-source` WARN。
- **d) 更新后静默扩张 `capability-expanded`**（research §3 已经列为很适合 Lynx）：fingerprints.json 每条记录加一份能力摘要（类别集合、host 集合、敏感路径类）。内容哈希变了，又多出新类别或新 host，报 WARN。这正好防 postmark 那种「更新后才变坏」的攻击。第一次扫描只建基线，不报。

### 第 6 条 最小权限

前置：scanner 把 allowed-tools 解析进 `Skill.allowed_tools`。

- **`no-allowed-tools`**：没有声明。只对支持这个字段的应用（Claude Code 等）评估，其他应用跳过。默认 INFO（多数 skill 都没写，报高了会刷屏）；严格模式下不通过。
- **`over-privileged`**：声明了，但能力清单里用不到：

| 声明 | 判定为用不到的依据 |
|---|---|
| WebFetch / WebSearch | net 为空，正文里也没有说 URL 的用途 |
| Write / Edit / MultiEdit | write 为空，正文里也没提生成或修改文件 |
| 不带限定的 Bash | 有 exec 但用到的命令很少，建议收窄成 `Bash(git:*)` 这类写法 |
| 通配，或者全部工具 | 直接报 |

  默认 INFO。data.suggested 里给出建议的最小 allowed-tools 写法。
- **`under-declared`**：脚本需要 Bash 或网络，allowed-tools 里却没有，功能上就跑不起来，报 INFO。
- **能否在无网络、只读下完成**：由能力清单推出 `needs.network` / `needs.write`，卡片上显示「可离线」「只读可用」。
- 以后可以加一个修复动作「收窄 allowed-tools」：改 frontmatter，复用 `locate_frontmatter`，可回滚。本期只给建议，不写盘。

---

## 3. 严格审查模式

- 入口：CLI 加 `--profile strict`，界面上在审查报告入口放一个开关。
- 效果：规则本身不变，只换严重度映射，再额外输出一张「6 条 × 每个 skill」的通过 / 不通过表。
- 规则和清单条目的对应：

| 条目 | 计入的规则 |
|---|---|
| 1 描述与行为一致 | undeclared-capability；hidden-behavior 里的 conceal / silent |
| 2 网络副作用 | undeclared-network、exfil-sink、upload-file、remote-exec、md-image-exfil、telemetry |
| 3 文件越权 | cred-access、浏览器 / 钥匙串 / 系统配置规则、outside-path、persist-rc、agent-config |
| 4 注入指令 | ignore-prev、remote-instr、shadowing、pseudo-auth、html-comment-cmd、exfil-instr、隐形字符 |
| 5 版本与来源 | unknown-source、unpinned、untrusted-source、customized / diverged、capability-expanded |
| 6 最小权限 | no-allowed-tools、over-privileged |

- 报告：reporter 加一节「审查清单」，可以导出 Markdown。

---

## 4. 接入点

| 位置 | 改动 |
|---|---|
| models.py | Skill 加 `allowed_tools`、`capabilities` |
| scanner.py | 解析 allowed-tools |
| capabilities.py（新） | 能力抽取 + 声明比对 |
| security.py | 浏览器、钥匙串、系统配置；非 shell 写法的凭证读取 |
| hidden.py | 扩到资源文件、exfil-instr、敏感读取和外联同文件时升级 |
| provenance.py / outdated.py / fingerprints.py | 白名单、unpinned、能力快照 |
| checks.py | 新增 check_* 接进 `run_extra` |
| config.py | profile、trusted-sources、排除域名名单 |
| src/domain/kinds.ts、src/i18n/ui.ts | 新规则先放进 `UNCLASSIFIED_RULES`（只提示），校准后再归类 |
| tests | 每条规则写 POS / NEG；test_review_2026_12 的归类校验会强制登记新规则 |

---

## 5. 分期

| 期 | 内容 | 用户能看到什么 | 风险 |
|---|---|---|---|
| P0 | 能力抽取 + allowed-tools 解析 + 卡片上的能力清单；按 research §1 的口径在真机上跑一遍，记录命中分布 | 只有卡片信息 | 低 |
| P1 | 第 3a 条敏感路径；第 4 条扩范围 + exfil-instr；敏感读取和外联同文件时升级 | 进 sec / hid，参与扣分 | 中：要控误报 |
| P2 | 第 1、2、3b 条声明核对，第 6 条最小权限，都是提示级 | 提示 | 低 |
| P3 | 第 5 条：先核实 hash 口径，再做 unpinned / customized、白名单、能力快照；严格审查模式 + 报告 | 严格模式 | 中：快照格式要迁移 |

校准标准：P1 新增的 WARN 及以上命中，在真机上要少到能逐条人工看完（research §5 的目标是个位数）。超过了就先收窄规则，再接入引擎。

---

## 6. 界面与交互影响

| 期 | 看板 | 清单 / 技能卡片 | 治理页 / 向导 | 分数 |
|---|---|---|---|---|
| P0 能力清单 | 不变 | 卡片加一行能力小标签，证据进抽屉 | 不变 | 不变 |
| P1 强特征补强 | 分数、风险数、优先列表会变 | 风险标签变多 | sec / hid 条目变多 | **会下降** |
| P2 声明核对 | 不变 | 卡片和扫描报告里提示 | 不进治理页 | 不变 |
| P3 来源 + 严格模式 | 不变 | 来源角标加状态 | 治理页里的审查报告抽屉 / 导出 Markdown | 不变 |

- **技能卡片**（`src/components/inventory/SkillCard.tsx`）：只加一行小标签（如「联网 3 · 写目录外 · 可离线」），点开是能力抽屉，做法同 `UsagePanel`。`src/api/types.ts` 的 `ScanSkill` 加 `capabilities`、`allowed_tools`，`src/domain/model.ts` 的 `SkillView` 跟着加。没有外联写「没有检测到外联」，不写「安全」。
- **分数**：sec / hid 属于 `SECURITY_KINDS`，按原严重度扣分，P1 上线当天分数会下降，但 skill 没变。趋势图的「规则更新」标记已经有了：`skillmanager/history.py` 的 `rules_signature()` 记进快照，`src/domain/health.ts` 的 `buildTrend` 算出 `points[].rule` / `ruleChanged`，`src/components/dashboard/HealthRing.tsx` 画竖虚线、点提示和「较上次」说明。**要做的只有一件**：新规则（capabilities.py 等）的签名要并进 `rules_signature()`，否则改规则不会触发标记。
- **夹带行为向导**：资源文件里的命中不能「删除涉嫌语句」。`src/domain/plans.ts` 已经按条目处理：没有 `data.strip` 时 `item.disabled = [1]`，不用改。证据行已带文件路径。
- **不新增视图**：仍是看板 / 清单 / 治理页三个。
- `capability-expanded` 放进 hid，动作复用「标记为信任」，含义是「接受新能力、更新基线」。
- 可信来源白名单第一版只用配置文件，不做设置页。

## 7. 已定（2026-12-14）

1. **P2 的声明核对先不归类**：新规则全部登记进 `src/domain/kinds.ts` 的 `UNCLASSIFIED_RULES`，只进卡片和扫描报告，不进治理页、不扣分。校准后再决定是否开第 10 类（色调用 `slate`）。不并入 hid：hid 算安全类，会把「没写清楚」的 skill 标成有风险。
2. **严格审查模式只影响审查报告**里的通过 / 不通过，不改分数、不改治理页。避免同一批 skill 出现两个分数。
3. **P1 上线时趋势图标「规则更新」**：沿用现有机制，新规则签名并进 `rules_signature()`。

## 8. 仍待定

1. 可信来源白名单默认为空（用户主动开启），还是预置 bundled 和几个官方仓库。
2. 第 1 条的语义比对要不要做成手动触发的 LLM 复核。

## 9. P0 实测（2026-12-14，本机全局默认范围）

- 426 个 skill，含能力抽取的整次扫描 7.3 秒（冷缓存）。
- 有外联 84 个，其中会外发数据（非 GET）10 个；不同 host 44 个。
- 读敏感文件 9 个（基本是项目目录下的 `.env`，另有 `~/.git-credentials` 2 处），写目录外 5 个，有命令 184 个，用到密钥类环境变量 18 个。
- 声明了 allowed-tools 的只有 9 个：第 6 条的 `no-allowed-tools` 只能是提示级，否则几乎全部刷屏。
- 据此做的两处收窄：SKILL.md 代码块里只出现路径（目录树）不算读敏感文件；卡片只点名 sudo、docker、ssh、launchctl 这类命令，git / python 只在详情里列。
- 值得 P1 / P2 复核的 host：`*.log.aliyuncs.com`（日志 / 链路追踪上报）、`treg.to`。
