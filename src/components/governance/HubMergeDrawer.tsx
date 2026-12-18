import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useDialog } from '../../hooks/useDialog';
import { isTauri } from '@tauri-apps/api/core';
import { open as openDialog } from '@tauri-apps/plugin-dialog';
import { lynxApi } from '../../api/client';
import { invalidateHubPlan, loadHubPlan, peekHubPlan } from '../../api/hubPlanCache';
import type { HubApplyResult, HubPlan, ScanResult } from '../../api/types';
import { groupInstallations, type InstallChoice, type InstallFilter } from '../../domain/installations';
import type { IssueRef, PlanItem } from '../../domain/plans';
import { useEntered } from '../../hooks/useEntered';
import { useI18n } from '../../i18n/I18nProvider';
import { errorText } from '../../utils/errorText';
import type { UiKey } from '../../i18n/ui';
import { useToast } from '../common/Toast';
import { CheckIcon, UndoIcon } from '../common/Icons';
import { InstallationRow } from './InstallationRow';
import { WizardHeader } from '../wizard/WizardHeader';
import { Stepper } from '../wizard/Stepper';

interface Props {
  onClose: () => void;
  /** 收拢写盘后通知外层刷新：带了 scan 就直接用，没带才重扫 */
  onApplied: (scan?: ScanResult) => void;
  /** 完成页「查看操作记录」：关掉本抽屉，打开备份与回滚抽屉 */
  onOpenBackups: () => void;
  /** 从图谱跳进来：滚到这个技能名并闪一下 */
  focus?: string | null;
  conflicts?: PlanItem[];
}

const filters: InstallFilter[] = ['all', 'review', 'identical', 'shared'];


/** 从默认共享目录推出主目录（/Users/x 或 /home/x）；推不出来就不做主目录校验，交给引擎 */
const homeOf = (path?: string) => path?.match(/^\/(?:Users|home)\/[^/]+/)?.[0] ?? null;

/**
 * 客户端对自定义目录的软校验（引擎会再校验一次，这里只负责即时反馈）。
 * 空值不算错误：刚切到「自定义目录」时不该先冒红字，只是「下一步」不可点。
 */
function validateHub(path: string, home: string | null): UiKey | null {
  const p = path.trim();
  if (!p) return null;
  if (!p.startsWith('/') && !p.startsWith('~/')) return 'hm.custom.badAbs';
  if (home && p.startsWith('/') && p !== home && !p.startsWith(`${home}/`)) return 'hm.custom.badHome';
  if (p.includes('.app/') || p.endsWith('.app')) return 'hm.custom.badApp';
  if (p.includes('.skill-manager')) return 'hm.custom.badData';
  return null;
}

/** 重复安装与版本冲突：选择操作 → 预检确认 → 执行。候选来自 /api/hub/plan，写盘走 /api/hub/apply。
 *
 * /api/hub/plan 要对可写来源做一次扫描，机器上 skill 多时实测要 10+ 秒；引擎侧
 * 有短 TTL 缓存，Governance 页进来就会预热一次，这里大概率直接命中缓存。加载期间显示明确的
 * 「正在扫描…」提示而不是一行安静的「正在读取…」，避免用户在等待时误以为功能是空的。
 */
export function HubMergeDrawer({ onClose, onApplied, onOpenBackups, focus, conflicts }: Props) {
  const { t } = useI18n();
  const toast = useToast();
  const entered = useEntered();
  const panel = useRef<HTMLElement>(null);

  // 缓存命中就直接有数据，不再显示「正在扫描」；治理后缓存会被作废，下次打开拿到的是新数据
  const [plan, setPlan] = useState<HubPlan | null>(() => peekHubPlan());
  const [failed, setFailed] = useState(false);
  const [step, setStep] = useState(0);
  const [phase, setPhase] = useState<'edit' | 'run' | 'done'>('edit');
  // null 表示明确保持独立，批量共享仅处理尚未选择过的组。
  const [choices, setChoices] = useState(() => new Map<string, InstallChoice | null>());
  const [ignoring, setIgnoring] = useState(false);
  const [filter, setFilter] = useState<InstallFilter>('all');
  const [query, setQuery] = useState('');
  const [hubMode, setHubMode] = useState<'default' | 'custom'>('default');
  const [customHub, setCustomHub] = useState('');
  const [ack, setAck] = useState(false);
  // 收拢原则默认收起，展开/收起记在本地，下次打开保持
  const [prinOpen, setPrinOpen] = useState(() => {
    try {
      return localStorage.getItem('lynx.hm.prinOpen') === '1';
    } catch {
      return false;
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem('lynx.hm.prinOpen', prinOpen ? '1' : '0');
    } catch {
      /* 存不了就只在本次生效 */
    }
  }, [prinOpen]);
  const [result, setResult] = useState<HubApplyResult | null>(null);
  const [preview, setPreview] = useState<HubApplyResult | null>(null);
  const [checking, setChecking] = useState(false);

  const busy = phase === 'run' || ignoring;

  // 从图谱跳进来：等抽屉入场动画走完，把对应技能滚到列表顶部并高亮几秒
  const [flash, setFlash] = useState<string | null>(null);
  const hasPlan = !!plan;
  useEffect(() => {
    if (!focus || !hasPlan) return;
    const go = window.setTimeout(() => {
      const el = panel.current?.querySelector(`[data-hm="${CSS.escape(focus)}"]`);
      if (!el) return;
      // 只滚内容区 .wb：scrollIntoView 会连 overflow:hidden 的抽屉外壳一起滚，把标题顶出去
      const box = panel.current?.querySelector<HTMLElement>('.wb');
      if (box && el instanceof HTMLElement) {
        const top = el.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop - 8;
        box.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
      }
      // 之前若已把外壳滚偏，复位
      if (panel.current) {
        panel.current.scrollTop = 0;
        panel.current.scrollLeft = 0;
      }
      setFlash(focus);
    }, 350);
    const off = window.setTimeout(() => setFlash(null), 3600);
    return () => {
      window.clearTimeout(go);
      window.clearTimeout(off);
    };
  }, [focus, hasPlan]);

  const load = useCallback(async () => {
    setFailed(false);
    // 缓存命中：初始状态里已经有数据，不必再请求一轮全量扫描
    if (peekHubPlan()) return;
    try {
      setPlan(await loadHubPlan());
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const close = useCallback(() => {
    if (!busy) onClose();
  }, [busy, onClose]);

  // 和治理向导一致：焦点留在抽屉里，Esc 统一是关闭（写盘中忽略），返回上一步用按钮
  useDialog(panel, close);

  const groups = useMemo(() => groupInstallations(plan?.groups ?? []), [plan]);
  const conflictRefs = useMemo(() => new Map(conflicts?.map((item) => [item.name, item.refs])), [conflicts]);
  const search = query.trim().toLowerCase();
  const visible = groups.filter((g) =>
    (filter === 'all' || g.filter === filter) && g.name.toLowerCase().includes(search));
  const selected = [...choices.values()].filter((item): item is InstallChoice => !!item);
  const selectedIds = selected.map((item) => item.version);
  const disableOthers = Object.fromEntries(
    selected.filter((item) => item.action === 'disable').map((item) => [item.version, item.path]),
  );
  const sharing = selected.some((item) => item.action === 'share');
  const choose = (name: string, choice: InstallChoice | null) =>
    setChoices((previous) => {
      const next = new Map(previous);
      next.set(name, choice);
      return next;
    });
  const ignore = async (refs: IssueRef[], reason: string) => {
    if (busy || !refs.length) return;
    setIgnoring(true);
    try {
      const response = await lynxApi.fix([], undefined, [], [], refs, reason);
      onApplied(response.scan);
      toast(t(response.results.some((item) => item.action === 'ignore' && item.applied) ? 'gov.ign.t' : 'w.skipped'));
    } catch (err) {
      toast(errorText(err, t));
    } finally {
      setIgnoring(false);
    }
  };
  const home = homeOf(plan?.hub_default);
  const customError = hubMode === 'custom' ? validateHub(customHub, home) : null;
  const customEmpty = hubMode === 'custom' && !customHub.trim();
  // 只有 Tauri 壳里才有系统对话框；纯网页模式（npm run web）只能手动输入
  const canPick = isTauri();

  const pickDir = async () => {
    const cur = customHub.trim();
    try {
      const dir = await openDialog({
        directory: true,
        multiple: false,
        title: t('hm.custom.pickTitle'),
        defaultPath: cur.startsWith('/') ? cur : (home ?? undefined),
      });
      if (typeof dir === 'string') setCustomHub(dir);
    } catch (err) {
      toast(errorText(err, t));
    }
  };

  const eligible = visible.filter((group) => group.filter === 'identical' && !choices.has(group.name));
  const shareIdentical = () => {
    const next = new Map(choices);
    for (const group of eligible) {
      const version = group.versions[0];
      next.set(group.name, { action: 'share', version: version.id, path: version.canonical });
    }
    setChoices(next);
  };

  const planned = preview?.results.filter((item) => item.status === 'planned').length ?? 0;
  const reloadCandidates = () => {
    invalidateHubPlan();
    setStep(0);
    setPreview(null);
    setChoices(new Map());
    setPlan(null);
    void load();
  };
  const preflight = async () => {
    setChecking(true);
    setStep(1);
    setAck(false);
    setPreview(null);
    try {
      const hub = sharing && hubMode === 'custom' ? customHub.trim() : undefined;
      const response = await lynxApi.hubApply(selectedIds, { dryRun: true, hub }, disableOthers);
      if (!response.revision || response.results.length !== selectedIds.length ||
          response.results.some((row) => !row.action || row.action !== choices.get(row.name)?.action)) {
        throw new Error(t('err.oldEngine'));
      }
      setPreview(response);
    } catch (err) {
      reloadCandidates();
      toast(errorText(err, t));
    } finally {
      setChecking(false);
    }
  };

  const apply = async () => {
    if (!preview?.revision || !ack || !planned || busy) return;
    setPhase('run');
    try {
      const r = await lynxApi.hubApply(
        selectedIds,
        { dryRun: false, hub: preview.hub, revision: preview.revision },
        disableOthers,
      );
      setResult(r);
      setPhase('done');
      onApplied(r.scan);
      toast(t('hm.doneToast', { n: r.results.filter((x) => x.status === 'done').length }));
    } catch (err) {
      // 失败也可能已经写了一部分，缓存不能再信，主视图也要重新扫描
      onApplied();
      setPhase('edit');
      reloadCandidates();
      toast(errorText(err, t));
    }
  };

  const done = result?.results.filter((r) => r.status === 'done').length ?? 0;
  const skipped = result?.results.filter((r) => r.status === 'skipped').length ?? 0;
  const failedCount = result?.results.filter((r) => r.status === 'failed').length ?? 0;
  const madeLinks = result?.results.reduce((sum, r) => sum + r.links, 0) ?? 0;
  const disabled = result?.results.reduce((sum, row) => sum + (row.disabled ?? 0), 0) ?? 0;

  const steps = [
    [t('hm.s1'), ''],
    [t('hm.s2'), ''],
    [t('hm.s3'), ''],
  ] as const;

  const current = phase === 'done' ? 3 : phase === 'run' ? 2 : step;

  return (
    <>
      <div className={entered ? 'scrim on' : 'scrim'} onClick={close} />
      <aside
        ref={panel}
        className={`wiz hm${entered ? ' on' : ''} t-lilac`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="hmT"
        tabIndex={-1}
      >
        <WizardHeader count={plan ? groups.length : null} title={t('hm.h')} desc={t('hm.sub')} onClose={close} titleId="hmT" />

        <Stepper steps={steps} current={current} />

        <div className="wb" key={`${phase}-${step}`}>
          {!plan ? (
            failed ? (
              <div className="hm-empty">
                <p>{t('hm.loadFail')}</p>
                <button type="button" className="b-g hm-retry" onClick={() => void load()}>
                  {t('hm.retry')}
                </button>
              </div>
            ) : (
              <div className="hm-run">
                <span className="spin" />
                <p>{t('hm.loading')}</p>
              </div>
            )
          ) : phase === 'done' && result ? (
            <div className="wdone">
              <span className="bigc">{failedCount ? <UndoIcon /> : <CheckIcon />}</span>
              <h4>{failedCount ? t('hm.failed') : t('hm.done.t')}</h4>
              <p>{t('hm.done.s', { n: done, m: madeLinks, d: disabled, k: skipped, f: failedCount })}</p>
              {result.results.filter((item) => item.status !== 'done').map((item) => (
                <p key={item.name} className="fix-warning">{item.name} · {item.detail}</p>
              ))}
              {result.backups.length > 0 && <p>{t('hm.done.bak')}</p>}
            </div>
          ) : checking || ignoring ? (
            <div className="hm-run" role="status"><span className="spin" />{t('hm.checking')}</div>
          ) : phase === 'run' ? (
            <div className="hm-run">
              <span className="spin" />
              <p>{t('hm.running')}</p>
            </div>
          ) : groups.length === 0 ? (
            <div className="hm-empty">{t('hm.empty')}</div>
          ) : step === 0 ? (
            <div>
              <details
                className="hm-prin-d"
                open={prinOpen}
                onToggle={(e) => setPrinOpen((e.currentTarget as HTMLDetailsElement).open)}
              >
                <summary>
                  <b>{t('hm.prin.h')}</b>
                  <span>
                    {t('hm.p1')} · {t('hm.p2')} · {t('hm.p3')}
                  </span>
                </summary>
                <div className="hm-prin">
                  <div className="hm-p">
                    <b>{t('hm.p1')}</b>
                    <span>{t('hm.p1d')}</span>
                  </div>
                  <div className="hm-p">
                    <b>{t('hm.p2')}</b>
                    <span>{t('hm.p2d')}</span>
                  </div>
                  <div className="hm-p">
                    <b>{t('hm.p3')}</b>
                    <span>{t('hm.p3d')}</span>
                  </div>
                </div>
              </details>

              <details className="hm-prin-d">
                <summary>
                  <b>{t('hm.target.h')}</b>
                  <span>{hubMode === 'custom' ? customHub || t('hm.target.custom') : plan.hub_default}</span>
                </summary>
              <div className="hm-target hm-target-top">
                <label className="hm-rad">
                  <input type="radio" checked={hubMode === 'default'} onChange={() => setHubMode('default')} />
                  <span>
                    <b>{t('hm.target.default')}</b>
                    <code>{plan.hub_default}</code>
                  </span>
                </label>
                <label className="hm-rad">
                  <input type="radio" checked={hubMode === 'custom'} onChange={() => setHubMode('custom')} />
                  <span>
                    <b>{t('hm.target.custom')}</b>
                    {hubMode === 'custom' && (
                      <span className="hm-pick">
                        <input
                          type="text"
                          className="hm-input"
                          value={customHub}
                          placeholder={t('hm.custom.ph')}
                          onChange={(e) => setCustomHub(e.target.value)}
                          spellCheck={false}
                        />
                        {canPick && (
                          <button
                            type="button"
                            className="hm-pickb"
                            onClick={(e) => {
                              e.preventDefault();
                              void pickDir();
                            }}
                          >
                            {t('hm.custom.pick')}
                          </button>
                        )}
                      </span>
                    )}
                  </span>
                </label>
                {customError && (
                  <p className="hm-err">
                    {t('hm.custom.bad')} {t(customError)}
                  </p>
                )}
              </div>

              </details>
              <div className="hm-filters" role="group" aria-label={t('hm.h')}>
                {filters.map((tab) => (
                  <button key={tab} type="button" aria-pressed={tab === filter} onClick={() => setFilter(tab)}>
                    {t(`hm.filter.${tab}`)} <span>{tab === 'all' ? groups.length : groups.filter((g) => g.filter === tab).length}</span>
                  </button>
                ))}
              </div>
              <div className="hm-tools">
                <input type="search" className="hm-input" aria-label={t('hm.search')} placeholder={t('hm.search')}
                  value={query} onChange={(e) => setQuery(e.target.value)} />
                {eligible.length > 0 && (
                  <button type="button" className="hm-all" onClick={shareIdentical}>{t('hm.bulk', { n: eligible.length })}</button>
                )}
                {choices.size > 0 && (
                  <button type="button" className="hm-all" onClick={() => setChoices(new Map())}>{t('hm.clear')}</button>
                )}
              </div>
              <div className="hm-list">
                {visible.map((group) => (
                  <InstallationRow key={group.name} group={group} choice={choices.get(group.name)}
                    refs={conflictRefs.get(group.name)} onIgnore={ignore}
                    onChoice={(choice) => choose(group.name, choice)} flash={flash === group.name} focused={focus === group.name} />
                ))}
                {!visible.length && <div className="hm-empty">{t('hm.noMatch')}</div>}
              </div>

            </div>
          ) : (
            <div>
              <p className="wlead">{t('hm.confirm.lead')}</p>
              {sharing && <p className="hm-dest">
                <b>{t('hm.dest')}</b>
                <code>{preview?.hub}</code>
              </p>}
              {preview?.results.map((item) => (
                <div key={item.name} className="hm-conf">
                  <div className="hm-ct"><b>{item.name}</b></div>
                  {item.status === 'skipped' ? (
                    <p className="fix-warning">{t('w.skipped')} · {item.detail}</p>
                  ) : (
                    <>
                      <div className="dv keep"><span>{t('hm.keep')}</span><b>{item.source}</b></div>
                      {item.target && <div className="dv keep"><span>{t('hm.dest')}</span><b>{item.target}</b></div>}
                      {item.disable_paths?.map((path) => (
                        <div key={path} className="dv del"><span>{t('hm.disablePath')}</span><b>{path}</b></div>
                      ))}
                      {item.link_paths?.map((path) => {
                        const overwrite = item.overwrite?.includes(path);
                        return (
                          <div key={path} className={overwrite ? 'dv del' : 'dv add'}>
                            <span>{t(overwrite ? 'hm.overwrite' : 'hm.link')}</span><b>{path}</b>
                          </div>
                        );
                      })}
                      {!!item.differences?.length && <p className="hm-diffs">{t('hm.diffs')} {item.differences.join(', ')}</p>}
                    </>
                  )}
                </div>
              ))}
              {preview?.results.some((item) => item.overwrite?.length) && <p className="wlead hm-note">{t('hm.ow.note')}</p>}
              {planned > 0 && (
                <label className="hm-ack">
                  <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
                  <span>{sharing && t('hm.ack')} {Object.keys(disableOthers).length > 0 && t('hm.disableAck')}</span>
                </label>
              )}
            </div>
          )}
        </div>

        <footer className="wf">
          {phase === 'done' && result ? (
            <>
              <span className="ro" />
              <button type="button" className="b-g" onClick={onOpenBackups}>
                {t('hm.openOps')}
              </button>
              <button type="button" className="b-p" onClick={onClose}>
                {t('w.fin')}
              </button>
            </>
          ) : phase === 'run' ? (
            <>
              <span className="ro">{t('w.snap')}</span>
              <button type="button" className="b-p" disabled>
                {t('hm.running')}
              </button>
            </>
          ) : step === 0 ? (
            <>
              <button type="button" className="b-g" disabled={busy} onClick={close}>
                {t('w.cancel')}
              </button>
              <span className="ro">
                {selected.length ? t('hm.selN', { n: selected.length }) : t('hm.noneSel')}
              </span>
              <button
                type="button"
                className="b-p"
                disabled={busy || selected.length === 0 || (sharing && (!!customError || customEmpty))}
                onClick={preflight}
              >
                {t('w.next')}
              </button>
            </>
          ) : (
            <>
              <button type="button" className="b-g" disabled={checking} onClick={() => setStep(0)}>
                {t('w.back')}
              </button>
              <span className="ro">{t('w.ro')}</span>
              <button type="button" className="b-p" disabled={!ack || !planned || checking} onClick={apply}>
                {t('hm.applyN', { n: planned })}
              </button>
            </>
          )}
        </footer>
      </aside>
    </>
  );
}
