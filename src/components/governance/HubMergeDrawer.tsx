import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { isTauri } from '@tauri-apps/api/core';
import { open as openDialog } from '@tauri-apps/plugin-dialog';
import { lynxApi } from '../../api/client';
import { invalidateHubPlan, loadHubPlan, peekHubPlan } from '../../api/hubPlanCache';
import type { HubApplyResult, HubPlan, ScanResult } from '../../api/types';
import { useEntered } from '../../hooks/useEntered';
import { useI18n } from '../../i18n/I18nProvider';
import { errorText } from '../../utils/errorText';
import type { UiKey } from '../../i18n/ui';
import { useToast } from '../common/Toast';
import { CheckIcon, UndoIcon } from '../common/Icons';
import { WizardHeader } from '../wizard/WizardHeader';

interface Props {
  onClose: () => void;
  /** 收拢写盘后通知外层刷新：带了 scan 就直接用，没带才重扫 */
  onApplied: (scan?: ScanResult) => void;
  /** 完成页「查看操作记录」：关掉本抽屉，打开备份与回滚抽屉 */
  onOpenBackups: () => void;
}

/** 只留路径最后两段，完整路径放在 title 里 */
const tail = (path: string) => path.split('/').filter(Boolean).slice(-2).join('/');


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

/** 收拢向导：选副本（含目标位置）→ 预检确认 → 收拢。候选来自 /api/hub/plan，写盘走 /api/hub/apply。
 *
 * /api/hub/plan 要对全部来源（含只读）做一次全量扫描，机器上 skill 多时实测要 10+ 秒；引擎侧
 * 有短 TTL 缓存，Governance 页进来就会预热一次，这里大概率直接命中缓存。加载期间显示明确的
 * 「正在扫描…」提示而不是一行安静的「正在读取…」，避免用户在等待时误以为功能是空的。
 */
export function HubMergeDrawer({ onClose, onApplied, onOpenBackups }: Props) {
  const { t } = useI18n();
  const toast = useToast();
  const entered = useEntered();
  const panel = useRef<HTMLElement>(null);

  // 缓存命中就直接有数据，不再显示「正在扫描」；治理后缓存会被作废，下次打开拿到的是新数据
  const [plan, setPlan] = useState<HubPlan | null>(() => peekHubPlan());
  const [failed, setFailed] = useState(false);
  const [step, setStep] = useState(0);
  const [phase, setPhase] = useState<'edit' | 'run' | 'done'>('edit');
  const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set());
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

  const busy = phase === 'run';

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

  useEffect(() => {
    panel.current?.focus({ preventScroll: true });
  }, []);

  const close = useCallback(() => {
    if (!busy) onClose();
  }, [busy, onClose]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || busy) return;
      if (phase === 'done') onClose();
      else if (step > 0) setStep(step - 1);
      else onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, phase, step, onClose]);

  const groups = plan?.groups ?? [];
  const selectedGroups = useMemo(() => groups.filter((g) => selected.has(g.name)), [groups, selected]);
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

  const toggle = (name: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (!next.delete(name)) next.add(name);
      return next;
    });

  const allSelected = groups.length > 0 && groups.every((g) => selected.has(g.name));
  // 全选 / 取消全选：已全选时再点就清空
  const toggleAll = () => setSelected(allSelected ? new Set() : new Set(groups.map((g) => g.name)));
  // 反选：选中的取消，没选的选上
  const invert = () => setSelected(new Set(groups.filter((g) => !selected.has(g.name)).map((g) => g.name)));

  const apply = async () => {
    if (selectedGroups.length === 0) return;
    setPhase('run');
    try {
      const hub = hubMode === 'custom' ? customHub.trim() : undefined;
      const r = await lynxApi.hubApply(
        selectedGroups.map((g) => g.name),
        { dryRun: false, hub },
      );
      setResult(r);
      setPhase('done');
      onApplied(r.scan);
    } catch (err) {
      // 失败也可能已经写了一部分，缓存不能再信，主视图也要重新扫描
      invalidateHubPlan();
      onApplied();
      setPhase('edit');
      setStep(1);
      toast(errorText(err, t));
    }
  };

  const done = result?.results.filter((r) => r.status === 'done').length ?? 0;
  const skipped = result?.results.filter((r) => r.status === 'skipped').length ?? 0;
  const failedCount = result?.results.filter((r) => r.status === 'failed').length ?? 0;
  const madeLinks = result?.results.reduce((sum, r) => sum + r.links, 0) ?? 0;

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

        <ol className="wst">
          {steps.map(([title], i) => (
            <li key={title} className={i < current ? 'done' : i === current ? 'on' : ''}>
              <span className="n">{i < current ? <CheckIcon /> : i + 1}</span>
              <b>{title}</b>
            </li>
          ))}
        </ol>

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
              <p>{t('hm.done.s', { n: done, m: madeLinks, k: skipped + failedCount })}</p>
              <p>{t('hm.done.bak')}</p>
            </div>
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

              <h4 className="hm-sub">{t('hm.target.h')}</h4>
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

              <div className="hm-selhd">
                <h4 className="hm-sub">
                  {t('hm.sel.h')}
                  <em className="hm-selcnt">{t('hm.selOf', { n: selected.size, m: groups.length })}</em>
                </h4>
                <span className="hm-selact">
                  <button type="button" className="hm-all" onClick={invert}>
                    {t('hm.invert')}
                  </button>
                  <button type="button" className="hm-all" onClick={toggleAll}>
                    {allSelected ? t('hm.none') : t('hm.all')}
                  </button>
                </span>
              </div>
              <p className="wlead">{t('hm.sel.lead')}</p>
              <div className="hm-list">
                {groups.map((g) => {
                  const on = selected.has(g.name);
                  return (
                    <label key={g.name} className={`hm-g${on ? ' on' : ''}`}>
                      <span className="hm-box">{on ? <CheckIcon /> : null}</span>
                      <input type="checkbox" checked={on} onChange={() => toggle(g.name)} />
                      <span className="hm-gi">
                        <b>{g.name}</b>
                        <span>
                          {t('hm.copies', { n: g.writable.length + g.readonly.length })}
                          {g.readonly.length > 0 && <em>{t('hm.ro')}</em>}
                        </span>
                      </span>
                    </label>
                  );
                })}
              </div>

            </div>
          ) : (
            <div>
              <p className="wlead">{t('hm.confirm.lead')}</p>
              <p className="hm-dest">
                <b>{t('hm.dest')}</b>
                <code>{hubMode === 'custom' ? customHub.trim() : plan.hub_default}</code>
              </p>
              {selectedGroups.map((g) => (
                <div key={g.name} className="hm-conf">
                  <div className="hm-ct">
                    <b>{g.name}</b>
                    <span>{t('hm.copies', { n: g.writable.length + g.readonly.length })}</span>
                  </div>
                  <div className="dv keep" title={g.target}>
                    <i>+</i>
                    <b>{tail(g.target)}</b>
                    <span>{t('hm.keep')}</span>
                  </div>
                  {g.writable
                    .filter((c) => c.path !== g.target)
                    .map((c) => (
                      <div key={c.id} className="dv add" title={c.path}>
                        <i>→</i>
                        <b>{tail(c.path)}</b>
                        <span>{t('hm.link')}</span>
                      </div>
                    ))}
                  {g.readonly.map((c) => (
                    <div key={c.id} className="dv" title={c.path}>
                      <i>·</i>
                      <b>{tail(c.path)}</b>
                      <span>{t('hm.ro')}</span>
                    </div>
                  ))}
                </div>
              ))}
              <label className="hm-ack">
                <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
                <span>{t('hm.ack')}</span>
              </label>
            </div>
          )}
        </div>

        <footer className="wf">
          {phase === 'done' && result ? (
            <>
              <span className="ro">{t('hm.done.bak')}</span>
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
              <button type="button" className="b-g" onClick={close}>
                {t('w.cancel')}
              </button>
              <span className="ro">
                {selectedGroups.length ? t('hm.selN', { n: selectedGroups.length }) : t('hm.noneSel')}
              </span>
              <button
                type="button"
                className="b-p"
                disabled={selectedGroups.length === 0 || !!customError || customEmpty}
                onClick={() => {
                  setAck(false);
                  setStep(1);
                }}
              >
                {t('w.next')}
              </button>
            </>
          ) : (
            <>
              <button type="button" className="b-g" onClick={() => setStep(0)}>
                {t('w.back')}
              </button>
              <span className="ro">{t('w.ro')}</span>
              <button type="button" className="b-p" disabled={!ack} onClick={apply}>
                {t('hm.applyN', { n: selectedGroups.length })}
              </button>
            </>
          )}
        </footer>
      </aside>
    </>
  );
}
