# Lynx 功能可行性评估与技术方案

> 状态：技术评估稿（v0.1）
> 评估对象：`docs/product-problems.md` 中的 P0–P4 与 6 条增量功能
> 代码基线：skill-manager 现有 994 行（scanner/analyzer/fixer/api/reporter/cli/models）

---

## 0. 现有代码基线盘点

### 能复用的

| 模块 | 现状 | 评估 |
|---|---|---|
| scanner | 多目录遍历 + frontmatter 解析（yaml） | 骨架可用，需加 symlink/provenance 处理 |
| analyzer | 8 条规则 + 严重度分级 + 两两相似度 | 规则框架可用，需加别名识别、换相似度算法 |
| fixer | 只补 version，有 dry-run | 骨架可用，需扩展写操作白名单 |
| api | HTTP JSON API（纯标准库） | 可用，接口要加新端点 |
| models | Skill / Issue 数据模型 | 需加 Provenance / 快照 / 拓扑字段 |
| reporter | Markdown 报告 + JSON 索引 | 可用 |

### 现有技术债（必须先还，否则新功能地基不稳）

1. **scanner 的 symlink 盲区**：`entry.is_dir()` 会跟随软链，同一个物理 skill 经软链会被扫成多个 `Skill`（name 相同 → 误报 `same-name`）。这是 P3 要解决的，但 scanner 层就要开始处理。
2. **`source` 字段语义错位**：现在存的是"扫描目录标签"（claude-code / alma-user），不是"上游来源"（repo/package）。P0 要重新定义。
3. **相似度 O(n²) 且字符级**：`SequenceMatcher` 79 个还能跑，几百个就慢，且不分语义（别名和真重复都命中）。
4. **没有快照 / 哈希概念**：P2 落后检测、④ 漂移检测都依赖"安装时基准"，现在完全没有。
5. **零依赖哲学是约束**：README 和 api.py 都强调纯标准库 + pyyaml。③ 语义聚类、⑥ eval 会打破这个约束，要显式决策。

---

## 1. 可行性总表

| 功能 | 可行性 | 主要依赖 | 是否打破零依赖 | 工作量 |
|---|---|---|---|---|
| **P0 来源发现** | 🟢 高 | 需公共 registry（指纹反查部分） | 否 | 中（2–3 周） |
| **P1 重复（含别名识别）** | 🟢 高 | 无（规则化） | 否 | 低（<1 周） |
| **P2 版本落后（四分类）** | 🟡 中 | P0 + 快照 + 网络 | 否（urllib 够） | 中高（3–4 周） |
| **P3 拓扑一致性** | 🟢 高 | 无（纯本地 realpath） | 否 | 低（1–2 周） |
| **P4 上下文成本账** | 🟢 高 | 无（token 估算） | 否 | 低（<1 周） |
| **P4 触发遥测** | 🔴 低中 | 无统一埋点，只能日志近似 | 否 | 中（效果存疑） |
| **① 安全审计** | 🟢 中高 | 规则库（可借鉴 bandit/semgrep） | 否 | 中高（3–4 周） |
| **② 冷 skill 检测** | 🔴 低中 | 同 P4 遥测 | 否 | 中（效果存疑） |
| **③ 语义聚类/能力地图** | 🟡 中高 | embedding（离线模型或 API） | **是** | 中（2–3 周） |
| **④ 漂移检测** | 🟡 中 | P2 快照 + git diff | 否 | 中（P2 后 1–2 周） |
| **⑤ 依赖图 + 循环检测** | 🟢 高 | 无（已有 dependencies 解析） | 否 | 低（1 周） |
| **⑥ eval 回归验证** | 🟡 中 | LLM API + 测试集 | **是** | 中（2 周） |

**关键结论**：P0/P1/P3/P4(成本账)/⑤ 是低风险高价值，可立即做且不破坏零依赖哲学。P2/④ 是"网络 + 快照"系统，要先把 P0 做完。①③⑥ 是重功能，③⑥ 会引入模型依赖，需单独决策。

---

## 2. 分功能技术方案

### P0 来源发现 —— 多来源 adapter 架构

**核心接口**（一个来源一个 adapter，不硬编码任何单一工具）：

```python
@dataclass
class Provenance:
    source_kind: str      # "github" | "pypi" | "npm" | "folder" | "unknown"
    repo: str | None      # "larksuite/cli"
    package: str | None   # 包管理器用
    path: str | None      # repo 内的子路径
    anchor: str | None    # 锚点：commit hash / version / content hash
    anchor_type: str      # "commit" | "semver" | "hash" | None
    resolved: bool        # 是否成功发现（False = 来源未知）

class ProvenanceAdapter(Protocol):
    def discover(self, skill: Skill, ctx: ScanContext) -> Provenance | None: ...
```

**adapter 优先级链**（首个命中即停）：

```
manifest adapter    → 读 magpie 的 library.json 等（显式登记，最可信）
package adapter     → importlib.metadata / node_modules/package.json
git adapter         → 找 .git/config 的 remote，或向上找 git 根
tool-config adapter → 解析 claude/pi/magpie 各自的配置
fingerprint adapter → hash(SKILL.md+文件) 反查公共 registry
                     （这一步依赖公共 registry，无则返回 unknown）
```

**方案要点**：
- 前 4 个 adapter 纯本地，标准库可实现（读 JSON/YAML、`importlib.metadata`、正则）。
- fingerprint adapter 需要公共 registry，作为 P0 的二期，不强求 MVP 实现——**MVP 目标是把"能自动发现的"全发现，剩下的诚实标 unknown**。
- 输出：`skills-index.json` 里给每个 skill 加 `provenance` 字段。

**难点**：adapter 的健壮性（各工具配置格式不一）、非 GitHub host 路由、私仓无权限。

---

### P1 重复（含别名识别）—— 规则化，不需要 LLM

**先跑别名检测，再从重复对里剔除别名**：

```python
def _detect_alias(skill) -> str | None:
    """返回被转发的目标 skill 名，不是别名则 None。"""
    # 信号 1: requires.skills 含唯一目标
    # 信号 2: description 含"交由 xxx 处理 / 统一交 xxx / 转发"
    # 信号 3: body 含 "Compatibility entry" / "compat"
    # 信号 4: frontmatter 有 alias_for / deprecated 字段
```

命中 2 个及以上信号 → 判为 `compat-alias`（info 级，不是 warn），从重复对中剔除。

**相似度算法升级**：
- 短列表：保留 `SequenceMatcher`。
- 长列表（>200）：先用 MinHash 或 char-ngram 预筛候选，再做精确比对，避免 O(n²)。

**方案要点**：纯规则，零新依赖，直接修掉上一轮发现的 `lark-minutes/note/vc/vc-agent` 误报。

---

### P2 版本落后 —— 需要三个锚点 + 按来源分派

**核心认知**：判定"落后"需要三个值，缺一不可：

```
base   安装时基准（工具自己维护的快照）
local  当前本地内容
remote 上游最新内容
```

**四分类判定逻辑**：

| base vs local | base vs remote | 结论 |
|---|---|---|
| 相同 | 相同 | 最新 |
| 相同 | 不同 | **落后**（可安全更新） |
| 不同 | 任意 | **已本地定制 fork**（不能直接覆盖） |
| 无 base | 任意 | **来源未知 / 首次登记** |

**按来源分派的比对算法**：

| source_kind | remote 怎么拿 | anchor |
|---|---|---|
| github 单 skill 仓库 | `git ls-remote` 拿 HEAD commit | commit |
| github monorepo | `GET /repos/{repo}/commits?path={skill_path}` 拿该 path 最近 commit，或直接 fetch 该 path 算 hash | commit/hash |
| pypi / npm | registry API 查最新版本 | semver |
| folder（内容分发） | 重新 fetch 算 hash | hash |

**降级链**（每个都比对失败时依次降级）：

```
git 可执行 → subprocess 调 git
  ↓ 无 git
HTTP API（urllib）→ 按 host 路由（GitHub 用 API，其他用 raw）
  ↓ 无网络
缓存上次锚点 → 标注"上次检查时间"，不报错
  ↓ 无权限/私仓
跳过 → 标"无权限"
```

**方案要点**：
- 快照是新增的**工具自身状态**（存在 `~/.lynx/snapshots/`），不动 skill 文件——这符合"写操作只写自己的状态"原则。
- monorepo 粒度是正确性关键：绝不能拿 repo HEAD commit 比（会误报）。用 `path` 维度锚点。
- 网络用标准库 `urllib.request`，git 用 `subprocess` 探测（无 git 自动降级）。

**难点**：速率限制（缓存 + 退避 + 批量合并）、monorepo 精确锚点、离线缓存一致性。

---

### P3 拓扑一致性 —— 纯本地 realpath，零依赖

**方案要点**：

```python
# 1. 遍历所有入口，os.path.realpath() 求真身
# 2. 建映射: realpath -> [entry_paths]（真身 + 所有影子）
# 3. canonical 源 = realpath（物理文件位置）
# 4. 三类检测:
#    断链: os.path.exists(symlink_target) == False
#    双跳: 解析链长度 > 2（entry -> link -> realpath 算 3 跳正常，>3 报警）
#    循环: 解析链中出现重复路径
# 5. 重写: ln -s（dry-run 先出 diff，快照记录原链）
```

**方案要点**：
- 这是最干净的功能，纯标准库 `os.path` 完成。
- 和 P0 的关系：P0 的 provenance 是"上游从哪来"，P3 的 canonical 是"本机物理在哪"，两者正交，可以独立开发。
- 重写软链要遵守"写操作五件套"（dry-run → 快照 → 幂等 → 可回滚）。

**难点**：Windows 无软链（降级为 junction 或"多入口复制 + manifest 记录"）、git 不追踪软链内容、幂等保证。

---

### P4 上下文成本账（高） vs 触发遥测（低）

**成本账（可行，低工作量）**：
- token 估算：粗略 `len(chars)/4`，或用 tiktoken（轻依赖）。
- 输出每个 skill 的 description 占多少 token，排序出"最贵的 10 个"，结合重复/冷 skill 给出"禁用后省多少"。

**触发遥测（难，效果存疑）**：
- 根本障碍：**没有统一的"模型触发了哪个 skill"埋点机制**，只读工具无法侵入 agent 运行时。
- 折中方案：只读解析各 agent 的会话日志/history，搜 skill 名出现次数，标注"近 N 天会话提到该 skill X 次"作为弱近似。
- 结论：**MVP 不做，标为 P4 的开放问题**，等生态出现统一埋点协议再落地。

---

### ① 安全审计 —— 规则库 + 权限清单

**方案要点**：
- 扫描范围：skill 目录所有文件（不只 SKILL.md，含 `.py`/`.sh`/`.js`/`.rb`）。
- 危险模式规则库（自写正则，可借鉴 bandit/semgrep/ggshield 的规则集）：

```
命令注入:  curl|wget ... | sh/bash、eval、base64 -d | sh
敏感读取:  ~/.ssh、~/.aws、.env、/etc/passwd
提权:      sudo、chmod 777、setuid
外发:      requests.post/curl 到非白名单域名、内网探测
混淆:      base64/hex 编码的可疑 payload
```

- 输出**权限清单（capability manifest）**：文件读 / 文件写 / 网络 / 命令执行 / 环境变量读取 / 提权，每项标"确定 / 疑似"。
- 误报控制：白名单（常见合法 curl 到官方 API）+ 分级（确定危险 vs 疑似危险），宁可疑似不报错。

**难点**：混淆检测（base64/hex 编码的恶意 payload 是攻防深水区，MVP 只做明文规则）、误报率控制、多脚本语言。

---

### ③ 语义聚类 / 能力地图 —— 唯一必须打破零依赖的功能

**两条路线**：

| 路线 | 方案 | 代价 |
|---|---|---|
| 离线 embedding | sentence-transformers 本地模型 | 下载 100MB+ 模型，加载慢 |
| API embedding | 调外部 embedding API | 需 key、有成本、离线不可用 |
| 轻量替代 | 把 N 个 description 一次发给 LLM 让它分组 | 最简单，但依赖 LLM |

**方案要点**：
- 聚类：embedding 后 HDBSCAN 或简单层次聚类（kmeans 需预设簇数，不适用）。
- 输出：能力域标签 + 每域成员 + 空白域建议（空白域靠人工/LLM 补充"你缺哪些能力"）。
- **建议**：作为独立可选模块（`lynx cluster --api-key`），不塞进核心扫描路径，保持核心零依赖。

---

### ④ 漂移检测 —— P2 的三方 diff

**方案要点**：
- 复用 P2 的快照，做三方 diff：`base` / `local` / `remote`。
- 输出每方改动 + 冲突标记（local 和 remote 改了同一处 = 冲突）。
- 结论分类：可自动 merge（单边改）/ 需人工 merge（双边改同一处）/ 无冲突。

**依赖**：P2 必须先做完（快照机制是前提）。

---

### ⑤ 依赖图 + 循环检测 —— 最便宜的高价值功能

**方案要点**：
- 建 DAG（skill → 依赖的 skill），DFS 或拓扑排序找环。
- 反向传播影响面：删除候选 X → 遍历所有依赖 X 的 skill，列出"会断掉的"。
- 现有 `analyzer._check_dependencies` 已解析依赖，直接扩成图结构即可。
- 可视化交给前端（v0.2 GUI），后端只输出 JSON 图。

**难点**：几乎无，纯本地图算法。

---

### ⑥ eval 回归验证 —— LLM 调用 + 测试集

**方案要点**：
- 测试集：N 个标准 prompt（如"帮我查会议纪要"），标注期望命中的 skill。
- 跑法：把 `skills 列表 + prompt` 发给 LLM，看它选哪个，比对命中。
- 对比整改前后命中率（改 description 前 vs 后）。
- 结果稳定性：同 prompt 跑多次取多数。

**难点**：需 LLM API（成本、key 管理）、结果抖动、离线不可用。作为可选模块。

---

## 3. 依赖关系图（实施顺序的依据）

```
P1 别名识别 ──┐
P3 拓扑     ──┼── 可并行，纯本地，最先做
P4 成本账   ──┤
⑤ 依赖图    ──┘
              │
P0 来源发现 ──┼── 第二步（P2/④ 的前置）
              │
              ├──→ P2 落后检测 ──→ ④ 漂移检测
              │
① 安全审计 ──┘   可独立并行
③ 聚类      ──┐
⑥ eval      ──┤  独立可选模块（打破零依赖，单独决策）
② 冷 skill  ──┘   依赖生态埋点，暂缓
```

---

## 4. 建议实施顺序（按风险/价值/依赖）

| 批次 | 功能 | 理由 |
|---|---|---|
| **第 1 批（立即）** | P1 别名识别、P3 拓扑、P4 成本账、⑤ 依赖图 | 纯本地、零依赖、直接修复已知误报、都是 P0–P2 的地基 |
| **第 2 批** | P0 来源发现 | 中工作量，是 P2/④ 的前置，adapter 架构要一次做对 |
| **第 3 批** | P2 落后检测（四分类） | 依赖 P0 + 快照，网络系统 |
| **第 3.5 批** | ④ 漂移检测 | 依赖 P2 快照 |
| **第 4 批** | ① 安全审计 | 独立，但规则库要持续维护 |
| **可选模块** | ③ 聚类、⑥ eval | 打破零依赖，作为 `lynx cluster` / `lynx eval` 子命令，不进核心 |
| **暂缓** | ② 冷 skill 检测、P4 触发遥测 | 缺统一埋点，等生态 |

---

## 5. 关键技术决策待拍板

1. **零依赖哲学是否保持**：核心扫描路径保持纯标准库 + pyyaml，③⑥ 作为可选模块引入依赖。建议：**核心零依赖，可选模块可带依赖**。
2. **快照存哪**：`~/.lynx/snapshots/`（工具自己的状态，不碰 skill 文件）。
3. **公共 registry 是否自建**：fingerprint adapter 依赖它，但 MVP 不强求。建议先做前 4 个本地 adapter，registry 作为 P0 二期。
4. **LLM 的使用边界**：别名识别、重复检测用规则不用 LLM（可解释、零成本、零依赖）；只有③聚类、⑥eval、描述补全这类"语义判断"才允许用 LLM，且都必须可选。
