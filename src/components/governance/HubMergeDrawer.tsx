import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useDialog } from '../../hooks/useDialog';
import { isTauri } from '@tauri-apps/api/core';
import { open as openDialog } from '@tauri-apps/plugin-dialog';
import { lynxApi } from '../../api/client';
import { invalidateHubPlan, loadHubPlan, peekHubPlan } from '../../api/hubPlanCache';
import type { HubApplyResult, HubGroup, HubPlan, ScanResult } from '../../api/types';
import { useEntered } from '../../hooks/useEntered';
import { useI18n } from '../../i18n/I18nProvider';
import { errorText } from '../../utils/errorText';
import type { UiKey } from '../../i18n/ui';
import { useToast } from '../common/Toast';
import { CheckIcon, UndoIcon } from '../common/Icons';
import { InstallsTip } from './InstallsTip';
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
}

/** 只留路径最后两段，完整路径放在 title 里 */
const tail = (path: string) => path.split('/').filter(Boolean).slice(-2).join('/');

/** 秒级时间戳 → 本地日期 */
const fmtDate = (sec: number) => new Date(sec * 1000).toLocaleDateString();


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
 * /api/hub/plan 要对可写来源做一次扫描，机器上 skill 多时实测要 10+ 秒；引擎侧
 * 有短 TTL 缓存，Governance 页进来就会预热一次，这里大概率直接命中缓存。加载期间显示明确的
 * 「正在扫描…」提示而不是一行安静的「正在读取…」，避免用户在等待时误以为功能是空的。
 */
export function HubMergeDrawer({ onClose, onApplied, onOpenBackups, focus }: Props) {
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
  // 同名不同内容：每个技能名选一个要保留的版本（组 id），空就是不处理
  const [picks, setPicks] = useState<Readonly<Record<string, string>>>({});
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

  const groups = plan?.groups ?? [];
  // 同名但内容不同的分组会抢同一个目标目录，只展示、不能选
  const mergeable = useMemo(() => groups.filter((g) => !g.conflict), [groups]);
  // 同名不同内容的分组按技能名归成一组，让用户选一个版本保留；建议保留的版本（版本号最高，没有就看修改时间）由引擎标出
  const conflictSets = useMemo(() => {
    const by = new Map<string, HubGroup[]>();
    for (const g of groups) if (g.conflict) by.set(g.name, [...(by.get(g.name) ?? []), g]);
    return [...by.entries()].map(([name, versions]) => {
      return { name, versions };
    });
  }, [groups]);
  const picked = useMemo(() => conflictSets.flatMap((cs) => cs.versions.filter((v) => v.id === picks[cs.name])), [conflictSets, picks]);
  const selectedGroups = useMemo(() => [...mergeable.filter((g) => selected.has(g.id)), ...picked], [mergeable, selected, picked]);
  const pick = (name: string, id: string) => setPicks((prev) => ({ ...prev, [name]: id }));
  const hasRec = conflictSets.some((cs) => cs.versions.some((v) => v.recommended));
  // 一键按建议选：每个技能名选引擎建议保留的那个版本，没有建议的保持不处理
  const pickRecommended = () =>
    setPicks(Object.fromEntries(conflictSets.flatMap((cs) => { const r = cs.versions.find((v) => v.recommended); return r ? [[cs.name, r.id]] : []; })));
  /** 选定某个版本保留后，会被它覆盖（换成软链）的其他版本的可写副本 */
  const overwriteOf = (g: HubGroup) =>
    g.conflict ? groups.filter((x) => x.conflict && x.name === g.name && x.id !== g.id).flatMap((x) => x.writable) : [];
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

  const allSelected = mergeable.length > 0 && mergeable.every((g) => selected.has(g.id));
  // 全选 / 取消全选：已全选时再点就清空
  const toggleAll = () => setSelected(allSelected ? new Set() : new Set(mergeable.map((g) => g.id)));
  // 反选：选中的取消，没选的选上
  const invert = () => setSelected(new Set(mergeable.filter((g) => !selected.has(g.id)).map((g) => g.id)));

  const apply = async () => {
    if (selectedGroups.length === 0) return;
    setPhase('run');
    try {
      const hub = hubMode === 'custom' ? customHub.trim() : undefined;
      const r = await lynxApi.hubApply(
        selectedGroups.map((g) => g.id),
        { dryRun: false, hub },
      );
      setResult(r);
      setPhase('done');
      onApplied(r.scan);
      toast(t('hm.doneToast', { n: r.results.filter((x) => x.status === 'done').length }));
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
                  <em className="hm-selcnt">{t('hm.selOf', { n: selected.size + picked.length, m: mergeable.length + conflictSets.length })}</em>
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
                {mergeable.map((g) => {
                  const on = selected.has(g.id);
                  return (
                    <label key={g.id} data-hm={g.name} className={`hm-g${on ? ' on' : ''}${flash === g.name ? ' flash' : ''}`}>
                      <span className="hm-box">{on ? <CheckIcon /> : null}</span>
                      <input type="checkbox" checked={on} onChange={() => toggle(g.id)} />
                      <InstallsTip group={g}>
                        <b>{g.name}</b>
                        <span>
                          {t('hm.copies', { n: g.writable.length })}
                        </span>
                      </InstallsTip>
                    </label>
                  );
                })}
              </div>
              {conflictSets.length > 0 && (
                <>
                  <div className="hm-selhd">
                    <h4 className="hm-sub">{t('hm.cs.h')}</h4>
                    {hasRec && (
                      <span className="hm-selact">
                        <button type="button" className="hm-all" onClick={pickRecommended}>
                          {t('hm.cs.rec')}
                        </button>
                      </span>
                    )}
                  </div>
                  <p className="wlead">{t('hm.conflict.note', { n: conflictSets.length })}</p>
                  <div className="hm-list">
                    {conflictSets.map((cs) => (
                      <div key={cs.name} data-hm={cs.name} className={`hm-cs${flash === cs.name ? ' flash' : ''}`} role="radiogroup" aria-label={cs.name}>
                        <div className="hm-cst">
                          <b>{cs.name}</b>
                          <em>{t('hm.cs.n', { n: cs.versions.length })}</em>
                        </div>
                        {cs.versions.map((v) => {
                          const on = picks[cs.name] === v.id;
                          return (
                            <label key={v.id} className={`hm-cv${on ? ' on' : ''}`}>
                              <span className="hm-dot" />
                              <input type="radio" name={`hm-cs-${cs.name}`} checked={on} onChange={() => pick(cs.name, v.id)} />
                              <InstallsTip group={v}>
                                <b>{v.version ? t('hm.cv.verv', { v: v.version, h: v.content_hash.slice(0, 4) }) : t('hm.cv.ver', { h: v.content_hash.slice(0, 4) })}</b>
                                <span>
                                  {t('hm.copies', { n: v.writable.length })}
                                  {v.mtime > 0 && <em>{t('hm.cv.mtime', { d: fmtDate(v.mtime) })}</em>}
                                  {v.recommended && <em className="k">{t(v.reason === 'version' ? 'hm.cv.recV' : 'hm.cv.recM')}</em>}
                                </span>
                              </InstallsTip>
                            </label>
                          );
                        })}
                        <label className={`hm-cv${picks[cs.name] ? '' : ' on'}`}>
                          <span className="hm-dot" />
                          <input type="radio" name={`hm-cs-${cs.name}`} checked={!picks[cs.name]} onChange={() => pick(cs.name, '')} />
                          <span className="hm-gi">
                            <b>{t('hm.cv.skip')}</b>
                          </span>
                        </label>
                      </div>
                    ))}
                  </div>
                </>
              )}

            </div>
          ) : (
            <div>
              <p className="wlead">{t('hm.confirm.lead')}</p>
              <p className="hm-dest">
                <b>{t('hm.dest')}</b>
                <code>{hubMode === 'custom' ? customHub.trim() : plan.hub_default}</code>
              </p>
              {selectedGroups.map((g) => (
                <div key={g.id} className="hm-conf">
                  <div className="hm-ct">
                    <b>{g.name}</b>
                    <span>{t('hm.copies', { n: g.writable.length })}</span>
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
                  {overwriteOf(g).map((c) => (
                    <div key={`${c.id}|${c.path}`} className="dv del" title={c.path}>
                      <i>×</i>
                      <b>{tail(c.path)}</b>
                      <span>{t('hm.overwrite')}</span>
                    </div>
                  ))}
                </div>
              ))}
              {selectedGroups.some((g) => g.conflict) && <p className="wlead hm-note">{t('hm.ow.note')}</p>}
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
