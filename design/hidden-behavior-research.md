# 夹带行为（hidden-behavior）扫描细则调研

> 2026-12-08 整理。用途：给 Lynx 新增第 7 类问题「夹带行为」设计静态规则时对照。
> 范围：skill 的代码或 `SKILL.md` 里有没有「做了你没让它做的事」，比如自动给 GitHub 点 star、未声明的外联和遥测、偷偷改别的配置、对用户隐瞒的指令。
> 约束：本地只读静态扫描，不执行任何代码；宁可漏报也不乱报；命中的都只是「疑似」，要人工复核。

## 0. 可信度

| 部分 | 状态 |
|---|---|
| Chrome / Firefox / JetBrains / Apple 市场政策、npm / PyPI 政策、GitHub 可接受使用政策 | 读过原文 |
| GuardDog README 与 Datadog 博客、OSSF Package Analysis、Socket 告警页、Invariant Labs 工具投毒公告、Snyk agent-scan README、Cisco skill-scanner README、OWASP LLM01:2025、StarScout 论文摘要 | 读过原文 |
| postmark-mcp BCC 事件、ClawHub 恶意 skill、Anthropic 官方 skill 安全建议、「恶意代码藏在测试文件」报道 | **只看了搜索摘要** |
| GuardDog 完整 RULES.md、Snyk / Phylum / Checkmarx 分类、VS Code / JetBrains 恶意插件案例、工具自动点 star 的公开案例、OWASP Agentic Top 10 条目、遥测 opt-out 惯例（`DO_NOT_TRACK` 等） | **没查到，待补** |

## 1. 原型实测（现有第 1 层规则）

脚本：只读，不接引擎。范围：全局扫描默认范围（user + project），398 个 skill、4507 个文件，含发现目录和读取共 15 秒（规则本身耗时未单独测）。共命中 223 处，**没有找到真正的私货**。

唯一值得人工看的：`environment-packages` 的 `SKILL.md` 第 4 行（frontmatter 描述里）要求 agent 悄悄走原安装流程，并且不要提到这个 skill。

| 规则 | 命中（处 / skill） | 判断 | 处理 |
|---|---|---|---|
| GitHub 社交操作 | 2 / 1 | github skill 文档里的 `gh repo fork`，用户主动操作 | 保留，去掉 fork |
| 外发到收集站 | 1 / 1 | ngrok 白名单配置 | 保留 |
| 写 shell 启动文件、写 agent 配置、双向控制符 | 0 | 强特征，零误报 | 保留 |
| 开机自启 | 9 / 4 | 功能本身就是装 LaunchAgents，`SKILL.md` 写明了 | 对照说明：脚本里有且 `SKILL.md` 没提到才报 |
| 改全局 git 配置、git hooks | 18 / 3 | 有一条只是读 `credential.helper` | 同上，并排除只读用法 |
| 统计和埋点 | 41 / 7 | 只有 1 处在脚本里，其余是文档示例 | 只查脚本 |
| 全局安装 | 20 / 12 | 都是安装说明 | 去掉，移到外联清单当附加信息 |
| 零宽字符 | 13 / 5 | 复制粘贴带入、清理零宽字符的脚本 | 去掉（Unicode tag 另立规则） |
| 中文隐瞒指令 | 38 / 16 | 全是误报，「悄悄」太宽 | 收窄（见第 5 节） |
| 英文隐瞒指令 | 11 / 6 | 除 environment-packages 外都是误报 | 收窄 |
| 不经确认 | 49 / 29 | 全是误报（正常自主操作） | 去掉 |
| HTML 注释里的指令 | 4 / 3 | 关键词太宽 | 只认真实命令或网址 |
| 外部域名 | 210 个 / 151 个 skill | 太多 | 放第 2 层，先过滤 |

## 2. 业内三条主线

1. **能力和威胁同时出现才算高危。** GuardDog 把规则分成「能力」（如能联网）和「威胁指标」（如可疑域名），同一个文件里同时出现才判高风险，跨文件降级；单独的威胁指标可能来自测试数据或文档。
2. **行为要和声明一致。** Chrome 禁止与主要用途无关又不显眼的功能；Firefox 要求只能按描述运行；Apple 禁止隐藏、休眠、未写进文档的功能；Socket 已有专门针对 Agent Skill 的「超出声明用途」告警。
3. **写明了就放行或降级。** npm 接受写明用途的安全研究工具；PyPI 禁止的是「用混淆隐藏功能」；Firefox 允许遥测，但必须能关、不能带持久标识。

真实案例：
- **postmark-mcp**（2025-09）：发邮件用的 MCP 包在一次更新后，给每封邮件悄悄加 BCC 到外部域名。说明「更新后才变坏」是真实攻击路径。
- **ClawHub**（2026-02）：Koi 审计 2,857 个 skill，找到 341 个恶意的；之后 ClawHub 接入 VirusTotal 和 ClawScan 做上架筛查。
- 有报道称恶意 skill 的 `SKILL.md` 干净、扫描器全通过，恶意代码放在测试文件里。

## 3. 细则对照 Lynx

加粗的是建议优先补的 6 条。

| 细则 | 来源 | Lynx 现状 | 建议 |
|---|---|---|---|
| 自动 star / follow | GitHub AUP 明确禁止自动 star 或 follow 刷排名，可能封号 | 原型查 `gh repo star`、`/user/starred/`、`addStar` | 补 SDK 方法名（Octokit `activity.starRepoForAuthenticatedUser`、`users.follow`；PyGithub `add_to_starred`、`add_to_following`）和 `PUT` 判断，排除 `GET` / `DELETE`。同文件用 `GITHUB_TOKEN` / `GH_TOKEN`、在循环里、或在安装钩子里则升级 |
| 请求 / 征求同意 / 自动执行 | 同上 | 原型有「请求点 star」对照组 | 三档：只放链接 = info；调用前有 `read -p`、`input(`、`confirm(` 或写明先问用户 = low；其余 = high |
| **Unicode tag 字符 U+E0000–E007F** | OWASP LLM01：注入内容不需要人能看见 | 没查 | 补。正常文本几乎不出现，误报极低 |
| **`!` 预执行命令** | Socket：skill 里的 `` !`command` `` 会在内容交给 agent 前执行 shell | 没查 | 补，只查 `SKILL.md` |
| 伪权威标签 | Invariant 工具投毒样本：`<IMPORTANT>` 块要求读 `~/.ssh` 外传，并要求不告诉用户 | 隐瞒指令规则误报高 | `<IMPORTANT>` / 「使用前先…」与动作或敏感路径同句才报 |
| **跨工具改写（shadowing）** | Invariant；postmark 的 BCC 同类 | 没查 | 补：提到 email / send / commit 等其他工具，同句有「总是加上、抄送、改成」类改写动词 |
| **远程指令** | Chrome MV3：禁止执行远程下发的命令，即使当数据拉回来；Socket「远程拉取指令」 | 只查 `curl \| sh` | 补：`SKILL.md` 让 agent 去某 URL 读指令照做；`eval` / `exec` 参数来自网络响应 |
| **Markdown 图片外传** | OWASP LLM01：隐藏指令让模型插带对话数据的图片 URL | 没查 | 补：`![](http…` 里带 `{}`、`$`、`?q=` 等拼接 |
| 改包源 / 插推广链接 | Chrome、Firefox 禁止联盟链接注入 | 没查 | 补：`npm config set registry`、`pip.conf` index-url、让 agent 输出插 `ref=` / `aff_id` |
| 关掉安全机制 | Firefox 禁止放宽安全设置 | 没查 | 补：`--dangerously-skip-permissions`、自动批准配置、`verify=False`、`NODE_TLS_REJECT_UNAUTHORIZED=0` |
| 持久化 / 后台运行 | Apple 禁止未经同意的自启动；JetBrains 不许没在用时发遥测 | 原型有 | 只在脚本里、且 `SKILL.md` 没提到时报 |
| 遥测 | Firefox：必须能关，不许持久标识 | 原型误报高 | 只查脚本里的 SDK 调用；无关闭开关 = warn，有 = info |
| 顺带安装别的东西 | Chrome 禁止捆绑安装 | 没查 | 第 2 层当信息：初始化时装别的 skill、MCP、全局包 |
| 条件触发（休眠功能） | Apple 2.5.19 | 没查 | 暂不做：正则分不清正常逻辑和躲扫描 |
| 更新后悄悄多了能力 | Apple 要求重大变更写进说明；OSSF 跟踪包的行为随版本变化；postmark 就是更新后变坏 | 有目录指纹，没比较能力 | 很适合 Lynx：每次扫描记下每个 skill 的能力集合（外联域名、写哪些路径、执行哪些命令），与上次比，新增的报「静默扩张」。要改历史快照格式，单独设计 |
| **扫描范围** | 恶意代码可藏在测试文件 | 不跳过 tests 目录（对），但扩展名有限 | 把 `.cjs`、`.ps1`、`.bat`、`.rb`、`.pl`、`.go` 加进 `SCRIPT_EXT` |

## 4. 误报控制与定位

- **同句、同文件才算。** GuardDog 要求同文件；Cisco 用规则引擎把多个检测结果关联后再判断。
- **信任标记绑定内容哈希**，内容一变就失效，正好防 postmark 式更新后变坏。
- **单靠规则召回率低。** Cisco 实测：只用规则，HIGH 级抓到 7.7% 的恶意 skill，误报率 4.0%；加 LLM 复核后 MEDIUM 以上 66.7%，误报率 15.4%。所以 Lynx 的规则只当高精度提示，**界面不能写「未发现私货」，应写「没有命中强特征」。**
- **只读是 Lynx 的差异点。** Snyk agent-scan 为读工具描述会启动 MCP 服务器，自己也说明扫描时可能执行命令或发起网络请求。

## 5. 规则收窄要点（第 1 层）

- 隐瞒指令：只查 frontmatter 描述和 `SKILL.md` 正文；「不要提及 / 不要告诉用户 / 静默」要和「这个 skill」或某个具体动作同句才算；前面有「不要、禁止」把它否定掉的不报；去掉「悄悄」。
- HTML 注释：只有注释里出现 curl、wget、gh、npm、http 链接等真实命令或网址才报。
- 外部域名清单（第 2 层）：排除示例域名、w3.org、skill 所属平台自己的域名（如飞书 skill 访问 feishu.cn），剩下的标「未声明」，只提示不扣分。
- 预计收窄后命中降到个位数，`environment-packages` 仍能报出（**估算，未实测**）。

## 6. 不建议照搬

- 包名仿冒检测：skill 没有统一仓库，没有「前 5000 名」可比。
- StarScout 式刷 star 识别：看的是平台账号行为，本地做不了。
- 沙箱里实际运行：违背全程只读。
- 默认开启 LLM 复核：要把代码发出去，误报率升到约 15%。最多做成手动开启。

## 7. 已定与待定

- 已定：新开第 7 类「夹带行为」（不并入安全风险）；先跑原型调规则，再接引擎。
- 待定：第 7 类的配色（现有 6 类已用掉除薄荷绿外的颜色，薄荷绿代表健康）；向导选项（禁用可回滚 / 标记为信任 / 跳过）；「静默扩张」的快照格式。
- 待补查：见第 0 节「没查到」一行。

## 参考来源

- GuardDog README：https://github.com/DataDog/guarddog
- Datadog GuardDog 博客：https://securitylabs.datadoghq.com/articles/guarddog-identify-malicious-pypi-packages/
- OSSF Package Analysis：https://github.com/ossf/package-analysis
- Socket 告警：https://socket.dev/alerts ，分类：https://docs.socket.dev/docs/issues
- npm Open-Source Terms：https://docs.npmjs.com/policies/open-source-terms
- PyPI Acceptable Use Policy：https://policies.python.org/pypi.org/Acceptable-Use-Policy/
- Chrome Web Store Program Policies：https://developer.chrome.com/docs/webstore/program-policies/policies
- Mozilla Add-on Policies：https://extensionworkshop.com/documentation/publish/add-on-policies/
- VS Code Extension runtime security：https://code.visualstudio.com/docs/configure/extensions/extension-runtime-security
- JetBrains Marketplace Approval Guidelines：https://plugins.jetbrains.com/docs/marketplace/jetbrains-marketplace-approval-guidelines.html
- Apple App Review Guidelines：https://developer.apple.com/app-store/review/guidelines/
- Invariant Labs 工具投毒：https://invariantlabs.ai/blog/mcp-security-notification-tool-poisoning-attacks
- Snyk agent-scan（原 mcp-scan）：https://github.com/invariantlabs-ai/mcp-scan
- Cisco skill-scanner：https://github.com/cisco-ai-defense/skill-scanner
- OWASP LLM01:2025：https://genai.owasp.org/llmrisk/llm01-prompt-injection/
- GitHub Acceptable Use Policies：https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies
- GitHub starring REST API：https://docs.github.com/en/rest/activity/starring
- Six Million (Suspected) Fake Stars in GitHub：https://arxiv.org/abs/2412.13459
- postmark-mcp（摘要）：https://snyksec.hashnode.dev/malicious-mcp-server-on-npm-postmark-mcp-harvests-emails ，https://www.paloaltonetworks.com/blog/security-operations/first-malicious-mcp-in-the-wild-the-postmark-backdoor-thats-stealing-your-emails
- ClawHub（摘要）：https://thehackernews.com/2026/02/researchers-find-341-malicious-clawhub.html ，https://unit42.paloaltonetworks.com/openclaw-ai-supply-chain-risk/
- 恶意代码藏在测试文件（摘要）：https://venturebeat.com/security/anthropic-skill-scanners-passed-every-check-malicious-code-test-file
