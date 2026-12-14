import type { Kind } from '../domain/kinds';
import type { Lang } from './ui';

/** 每类问题的说明与处理步骤（治理页卡片和向导共用）。静态文案，可含 <code>。 */
export interface Guide {
  title: string;
  desc: string;
  /** 总览页优先列表里一句话说明为什么要处理 */
  why: string;
  /** 治理页主按钮，{n} 为该类问题数量 */
  cta: string;
  steps: ReadonlyArray<readonly [title: string, body: string]>;
}

export const GUIDES: Record<Kind, Record<Lang, Guide>> = {
  sec: {
    zh: {
      title: `安全风险`,
      desc: `读密钥、远程执行、未知外发`,
      why: `读密钥 · 远程执行`,
      cta: `查看 {n} 个风险`,
      steps: [
        [`查看风险清单`, `Lynx 已静态扫描出 <code>curl | sh</code>、读 <code>~/.aws</code>、未知外发等危险模式。`],
        [`逐项复核`, `确认每个 skill 的权限清单——它到底会碰你哪些文件、连哪些主机。`],
        [`禁用或隔离`, `高风险 skill 先禁用，需要时再放行。改动前自动备份，每一步由你确认。`],
      ],
    },
    en: {
      title: `Security risk`,
      desc: `reads secrets, runs code, exfiltration`,
      why: `secrets · remote exec`,
      cta: `Review {n} risks`,
      steps: [
        [`Review the list`, `Lynx already scanned <code>curl | sh</code>, <code>~/.aws</code> reads, unknown egress, and more.`],
        [`Verify each`, `Confirm the permission profile — which files it touches, which hosts it calls.`],
        [`Disable or isolate`, `Disable high-risk skills first, re-enable when needed. Everything is backed up first, and each change waits for your confirm.`],
      ],
    },
  },
  hid: {
    zh: {
      title: `夹带行为`,
      desc: `做了没说明的事，或要求对你隐瞒`,
      why: `未声明行为 · 隐瞒指令`,
      cta: `复核 {n} 个 skill`,
      steps: [
        [`查看命中`, `Lynx 静态扫描了自动 star、外发到临时接收端、改 shell 启动文件和 agent 配置、<code>!</code> 预执行命令、隐形字符、「不要告诉用户」类指令等写法。`],
        [`对照说明复核`, `规则只认强特征，可能误报。对照这个 skill 自己的说明，看它是不是做了没写明、或要求对你隐瞒的事。`],
        [`禁用、删除或信任`, `确认有问题就禁用（先备份，可恢复）；命中只在 SKILL.md 的说明文字或隐形字符里时，可以只删掉这些语句；确认没问题就标记为信任，之后内容一变或命中新规则会重新提示。`],
      ],
    },
    en: {
      title: `Hidden behavior`,
      desc: `does things it doesn't declare, or hides them from you`,
      why: `undeclared · concealed`,
      cta: `Review {n} skills`,
      steps: [
        [`Review the hits`, `Lynx statically checks for auto-starring, posting to throwaway endpoints, editing shell rc and agent configs, <code>!</code> pre-exec commands, invisible characters, "don't tell the user" instructions and more.`],
        [`Compare with its docs`, `Rules only match strong signals and can misfire. Check what the skill says it does: is this undeclared, or does it ask to keep it from you?`],
        [`Disable, remove or trust`, `Disable it if it's a problem (backed up first, restorable). If the hits are only in SKILL.md text or invisible characters, you can remove just that text. Trust it if it's fine — Lynx flags it again when the content changes or a new rule matches.`],
      ],
    },
  },
  brk: {
    zh: {
      title: `断链 / 双跳`,
      desc: `软链指向丢失或多次跳转`,
      why: `软链指向丢失`,
      cta: `预览 {n} 处修复`,
      steps: [
        [`定位真身`, `每个 skill 一个真身，其余是影子。Lynx 已算出 canonical 源。`],
        [`预览重写`, `双跳改为直接指向真身；断链只提供「移除软链」，不猜目标，默认跳过。先看 diff。`],
        [`确认应用`, `幂等重写，失败不残留半成品，可回滚到快照。`],
      ],
    },
    en: {
      title: `Broken / double-hop`,
      desc: `symlink targets missing or multi-hop`,
      why: `dangling symlink`,
      cta: `Preview {n} fixes`,
      steps: [
        [`Locate the true file`, `One true file per skill, the rest are shadows. Lynx already computed canonical source.`],
        [`Preview rewrite`, `Double-hops are pointed straight at the true file. Broken links can only be removed (no guessing a target) and are skipped by default. Check the diff first.`],
        [`Apply on confirm`, `Idempotent rewrite, no half-done leftovers, rollback to snapshot.`],
      ],
    },
  },
  weak: {
    zh: {
      title: `描述过弱`,
      desc: `描述太短，模型触发不准`,
      why: `触发不准`,
      cta: `查看 {n} 个描述`,
      steps: [
        [`草拟新描述`, `Lynx 生成建议描述，标注触发场景与反例。`],
        [`diff 预览`, `新旧描述逐行对比，确认后再落盘。`],
        [`eval 验证`, `用标准 prompt 重跑，命中率上升才算改对。`],
      ],
    },
    en: {
      title: `Weak description`,
      desc: `too short, unreliable trigger`,
      why: `unreliable trigger`,
      cta: `Review {n} descriptions`,
      steps: [
        [`Draft a new one`, `Lynx suggests a description with trigger cases and counter-examples.`],
        [`Diff preview`, `Line-by-line compare, then apply.`],
        [`eval check`, `Re-run standard prompts — hit rate up means it is fixed.`],
      ],
    },
  },
  out: {
    zh: {
      title: `已落后`,
      desc: `上游有新版本，本地未同步`,
      why: `有更新未同步`,
      cta: `检查 {n} 个可升级项`,
      steps: [
        [`查看落后 diff`, `对比本地与上游的 commit / 内容 hash。`],
        [`判断是否 fork`, `本地改过就是「已定制」，不能直接覆盖，要合并。`],
        [`升级 / 保留`, `干净落后直接快进升级；已定制则提示冲突，由你决定。`],
      ],
    },
    en: {
      title: `Outdated`,
      desc: `upstream moved, local stale`,
      why: `upstream moved on`,
      cta: `Check {n} upgradable`,
      steps: [
        [`View the diff`, `Compare local vs upstream commit / content hash.`],
        [`Fork or not`, `Locally edited means fork — merge, do not overwrite.`],
        [`Upgrade or keep`, `Clean behind → fast-forward. Forked → show conflict, you decide.`],
      ],
    },
  },
  dup: {
    zh: {
      title: `功能撞车`,
      desc: `功能高度相似，模型可能选错`,
      why: `模型可能选错`,
      cta: `查看 {n} 组重复`,
      steps: [
        [`区分别名与真重复`, `别名是刻意转发（如 <code>lark-minutes → lark-meeting</code>），应保留；真重复才合并。`],
        [`对比影响面`, `删掉谁？哪些 skill 依赖它？先看依赖图再决定。`],
        [`选择保留哪一个`, `每组选一个保留，另一个会先备份再停用，可在备份里恢复。`],
      ],
    },
    en: {
      title: `Overlapping`,
      desc: `too similar, model may pick wrong`,
      why: `model may pick wrong`,
      cta: `Review {n} groups`,
      steps: [
        [`Alias vs real dupe`, `Aliases route on purpose (<code>lark-minutes → lark-meeting</code>) — keep them. Merge only real dupes.`],
        [`Impact check`, `Which skills depend on it? Check the graph first.`],
        [`Pick one to keep`, `Keep one per group; the other is backed up first, then disabled. Restore it from backups any time.`],
      ],
    },
  },
  fm: {
    zh: {
      title: `无法解析`,
      desc: `SKILL.md 的 frontmatter 损坏，很可能根本加载不了`,
      why: `加载失败`,
      cta: `查看 {n} 个文件`,
      steps: [
        [`打开文件`, `点开对应的 <code>SKILL.md</code>，看开头那段 <code>---</code> 包起来的 YAML。`],
        [`修正格式`, `常见原因是值里有冒号没加引号、缩进不齐，或缺少 <code>name</code> / <code>description</code>。`],
        [`重新扫描`, `保存后重新扫描，能解析就会从这里消失。Lynx 不会替你改写这段内容。`],
      ],
    },
    en: {
      title: `Unparseable`,
      desc: `SKILL.md frontmatter is broken, the skill likely won't load`,
      why: `fails to load`,
      cta: `Review {n} files`,
      steps: [
        [`Open the file`, `Open the <code>SKILL.md</code> and look at the YAML between the <code>---</code> lines.`],
        [`Fix the format`, `Usually an unquoted colon, uneven indentation, or a missing <code>name</code> / <code>description</code>.`],
        [`Rescan`, `Save and rescan; once it parses it drops off this list. Lynx won't rewrite it for you.`],
      ],
    },
  },
  name: {
    zh: {
      title: `同名冲突`,
      desc: `同一个名字有多份内容不同的 skill，调用可能落到错的那份`,
      why: `版本不一 · 调错实现`,
      cta: `查看 {n} 组同名`,
      steps: [
        [`看清各份的区别`, `每组列出同名的各份及其版本和所在目录，版本不同的是「版本冲突」。`],
        [`决定留哪一份`, `选「保留一份」后在下方点选要保留的那份，默认是推荐的那份；通常保留版本更新、来源可追溯的那份。`],
        [`停用其余几份`, `其余几份会先备份再停用，可在备份里恢复。都有用时，改掉其中几份的名字。`],
      ],
    },
    en: {
      title: `Name clash`,
      desc: `several different skills share one name, calls may hit the wrong one`,
      why: `versions differ · wrong impl`,
      cta: `Review {n} groups`,
      steps: [
        [`Compare the copies`, `Each group lists every copy with its version and folder; differing versions are a version conflict.`],
        [`Pick a keeper`, `Choose "Keep one", then click the copy to keep below (the recommended one is preselected). Usually the newer one with a traceable source.`],
        [`Disable the rest`, `The others are backed up first, then disabled. Restore them any time. If all are needed, rename some.`],
      ],
    },
  },
  use: {
    zh: {
      title: `从没用过`,
      desc: `装了但没有任何调用记录`,
      why: `从没被调用`,
      cta: `查看 {n} 个`,
      steps: [
        [`核对调用记录`, `Lynx 读了 Claude Code、Codex、豆包、Hermes、Cline、zcode 的历史，这些 skill 一次都没被调用过。读不到历史的应用不会出现在这里。`],
        [`决定去留`, `确认不用的先停用：目录先备份再移走，随时可以在「备份」里恢复。刚装的可以先跳过，或标为「不是问题」。`],
        [`确认应用`, `只停用你点名的那几个，其余不动。`],
      ],
    },
    en: {
      title: `Never used`,
      desc: `installed, but no recorded calls`,
      why: `never called`,
      cta: `Review {n}`,
      steps: [
        [`Check the history`, `Lynx read the history of Claude Code, Codex, Doubao, Hermes, Cline and zcode; these skills were never called. Apps without readable history are left out.`],
        [`Decide`, `Disable the ones you don't need: backed up first, restorable from Backups any time. Skip fresh installs, or mark them as not an issue.`],
        [`Apply on confirm`, `Only the ones you pick are disabled.`],
      ],
    },
  },
};

/** 向导里每类问题的可选动作；最后一个永远是「跳过 / 保留」，下标 0 是真正会写入的动作 */
export const WIZARD_ACTIONS: Record<Kind, Record<Lang, readonly string[]>> = {
  sec: { zh: [`禁用`, `隔离`, `暂时保留`], en: [`Disable`, `Isolate`, `Keep for now`] },
  hid: { zh: [`禁用`, `删除涉嫌语句`, `标记为信任`, `跳过`], en: [`Disable`, `Remove flagged text`, `Trust`, `Skip`] },
  brk: { zh: [`改指真身 / 移除断链`, `跳过`], en: [`Relink / remove broken`, `Skip`] },
  weak: { zh: [`采用新描述`, `跳过`], en: [`Use new text`, `Skip`] },
  use: { zh: [`停用`, `跳过`], en: [`Disable`, `Skip`] },
  out: { zh: [`快进升级`, `保留本地`, `跳过`], en: [`Fast-forward`, `Keep local`, `Skip`] },
  dup: { zh: [`保留前者`, `保留后者`, `都保留`], en: [`Keep first`, `Keep second`, `Keep both`] },
  fm: { zh: [`手动修复`, `跳过`], en: [`Fix by hand`, `Skip`] },
  name: { zh: [`保留一份`, `都保留`], en: [`Keep one`, `Keep all`] },
};

const SOURCE_LABELS: Record<string, Record<Lang, string>> = {
  'claude-code': { zh: `Claude Code`, en: `Claude Code` },
  'alma-user': { zh: `Alma 用户`, en: `Alma user` },
  bundled: { zh: `Alma 内置`, en: `Alma bundled` },
  doubao: { zh: `豆包`, en: `Doubao` },
  codex: { zh: `Codex`, en: `Codex` },
  zcode: { zh: `ZCode`, en: `ZCode` },
  hermes: { zh: `Hermes`, en: `Hermes` },
  cline: { zh: `Cline`, en: `Cline` },
};

/** skill 来源的展示名；不认识的来源原样显示 */
export function sourceLabel(key: string, lang: Lang): string {
  return SOURCE_LABELS[key]?.[lang] ?? key;
}

/** 来源 key 里通用到没有辨别力的末段，拼接展示名时跳过它们 */
const GENERIC_SOURCE_TAIL_SEGMENTS = new Set(['skills']);

/**
 * 来源的紧凑展示名：已知来源原样返回；原始真实路径（全局发现模式）取路径末尾
 * 1~2 个有辨别力的目录段（跳过结尾的 `skills` 等通用后缀），避免卡片/分组标题被超长路径撑开。
 * 完整路径仍应放在 title 里悬浮查看，调用处自行处理。
 */
export function sourceTailLabel(key: string, lang: Lang): string {
  const known = SOURCE_LABELS[key]?.[lang];
  if (known) return known;
  if (!key.includes('/')) return key;
  const segs = key.split('/').filter(Boolean);
  while (segs.length > 1 && GENERIC_SOURCE_TAIL_SEGMENTS.has(segs[segs.length - 1])) {
    segs.pop();
  }
  return segs.slice(-2).join('/');
}

/** 来源登记 kind 的展示名；不认识的 kind 返回 null（表示不展示） */
const ORIGIN_KIND_LABELS: Record<string, Record<Lang, string>> = {
  lock: { zh: `安装器登记`, en: `Installer` },
  bundled: { zh: `应用内置`, en: `Bundled` },
  magpie: { zh: `magpie 库`, en: `magpie` },
  git: { zh: `git 仓库`, en: `git repo` },
  manual: { zh: `本地登记`, en: `Local` },
};

export function originKindLabel(kind: string | undefined, lang: Lang): string | null {
  if (!kind) return null;
  return ORIGIN_KIND_LABELS[kind]?.[lang] ?? kind;
}
