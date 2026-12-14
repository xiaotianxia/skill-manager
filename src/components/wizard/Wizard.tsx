import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { lynxApi } from '../../api/client';
import type { ScanResult } from '../../api/types';
import { KIND_TONE } from '../../domain/kinds';
import { errorText } from '../../utils/errorText';
import type { WizardPlan } from '../../domain/plans';
import { actionLabels, fixIds, fixRules, hasConflict, initialChoices, stripIds, summarize, trustIds } from '../../domain/wizard';
import { useEntered } from '../../hooks/useEntered';
import { useI18n } from '../../i18n/I18nProvider';
import { GUIDES, WIZARD_ACTIONS } from '../../i18n/guides';
import { useToast } from '../common/Toast';
import type { Row, RowState } from './ActionRows';
import { ChooseStep } from './ChooseStep';
import { ConfirmStep } from './ConfirmStep';
import { DoneStep } from './DoneStep';
import { ProgressStep } from './ProgressStep';
import { ReviewStep } from './ReviewStep';
import { Stepper } from './Stepper';
import { WizardHeader } from './WizardHeader';

type Phase = 'edit' | 'run' | 'done';

interface Props {
  plan: WizardPlan;
  /** 这类问题的总数，显示在抽屉标题左侧 */
  count: number;
  onClose: () => void;
  /** 写盘成功后通知外层刷新：带了 scan 就直接用它（不再全盘扫描），没带才重扫 */
  onApplied: (scan?: ScanResult) => void;
}

/** 治理向导抽屉：复核 → 选动作 → 确认写入 → 完成。方案在打开时定格，写盘后重新扫描也不会改变它。 */
export function Wizard({ plan, count, onClose, onApplied }: Props) {
  const { lang, t } = useI18n();
  const toast = useToast();
  const entered = useEntered();
  const panel = useRef<HTMLElement>(null);

  const guide = GUIDES[plan.kind][lang];
  const actions = WIZARD_ACTIONS[plan.kind][lang];

  const [step, setStep] = useState(0);
  const [phase, setPhase] = useState<Phase>('edit');
  const [choices, setChoices] = useState<number[]>(() => initialChoices(plan));
  // 同名组每项保留哪份（下标），默认推荐的那份
  const [keeps, setKeeps] = useState<number[]>(() => plan.items.map((it) => it.group?.rec ?? 0));
  const [result, setResult] = useState<{ applied: number; changed: number; stripped: number; snapshot: string; backupId: string } | null>(null);
  const [rolled, setRolled] = useState(false);
  // 回滚进行中：按钮禁用、抽屉不能关。ref 挡住同一帧里的连点（state 要等下一次渲染才生效）
  const [rolling, setRolling] = useState(false);
  const inFlight = useRef(false);
  // 写盘失败：可能已经写了一部分，定格的方案不再可信，只能关掉重开
  const [stale, setStale] = useState(false);
  // 标为「不是问题」的项：不改文件，只记在 Lynx 自己的配置里；勾上后这一项按「跳过」处理，不再提交写盘动作
  const [ignored, setIgnored] = useState<ReadonlySet<number>>(() => new Set());
  const [reason, setReason] = useState('');

  const busy = phase === 'run';
  // 只统计引擎真能写入的项；纯预览的方案（安全、断链等）不能显示成「将改动」
  const eff = choices.map((c, i) => (ignored.has(i) ? actions.length - 1 : c));
  const ids = fixIds(plan, eff, keeps);
  const trust = trustIds(plan, eff);
  const strip = stripIds(plan, eff);
  const ignoreRefs = plan.items.flatMap((it, i) => (ignored.has(i) ? it.refs ?? [] : []));
  // 按项计数：同名组「保留一份」会停用 N-1 个 skill，但只算 1 项；和下面每行的状态用同一个判定
  const { changes, skips, changed } = summarize(plan, eff, keeps, ignored);
  const conflict = hasConflict(plan, eff, keeps);
  const canWrite = plan.writable || ignored.size > 0;

  const close = useCallback(() => {
    if (!busy && !rolling) onClose();
  }, [busy, rolling, onClose]);

  useEffect(() => {
    panel.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [close]);

  const choose = (item: number, option: number) => {
    setChoices((prev) => prev.map((c, i) => (i === item ? option : c)));
    setIgnored((prev) => {
      if (!prev.has(item)) return prev;
      const next = new Set(prev);
      next.delete(item);
      return next;
    });
  };
  // 同名组点选保留哪份：同时切到「保留一份」
  const pickKeep = (item: number, k: number) => {
    setKeeps((prev) => prev.map((v, i) => (i === item ? k : v)));
    choose(item, 0);
  };
  const toggleIgnore = (item: number) =>
    setIgnored((prev) => {
      const next = new Set(prev);
      if (!next.delete(item)) next.add(item);
      return next;
    });

  // 批量：一次 setState 设好所有项。逐项调用 choose 在 5000 项时是 O(N²)，点一下会卡
  const chooseMany = (items: number[], option: number) => {
    const set = new Set(items);
    setChoices((prev) => prev.map((c, i) => (set.has(i) ? option : c)));
    setIgnored((prev) => {
      if (!items.some((i) => prev.has(i))) return prev;
      const next = new Set(prev);
      for (const i of items) next.delete(i);
      return next;
    });
  };
  const ignoreMany = (items: number[], on: boolean) =>
    setIgnored((prev) => {
      const next = new Set(prev);
      for (const i of items) {
        if (on) next.add(i);
        else next.delete(i);
      }
      return next;
    });

  const apply = async () => {
    if (!canWrite || changes === 0 || conflict || stale || inFlight.current) return;
    inFlight.current = true;
    setPhase('run');
    try {
      const r = await lynxApi.fix(ids, fixRules(plan.kind), trust, strip, ignoreRefs, reason);
      const applied = r.results.filter((x) => x.applied).length;
      const id = r.backup_dir ? r.backup_dir.split('/').pop()! : '';
      setResult({ applied, changed: changes, stripped: r.results.filter((x) => x.applied && x.action === 'strip-hidden').length, snapshot: id || '-', backupId: id });
      setPhase('done');
      onApplied(r.scan);
    } catch (err) {
      // 失败也可能已经写了一部分：主视图重新扫描，向导锁住应用按钮，提示关掉重开
      setStale(true);
      setPhase('edit');
      setStep(2);
      onApplied();
      toast(errorText(err, t));
    } finally {
      inFlight.current = false;
    }
  };

  /** 完成页回滚：用刚才那次写入的备份包把文件退回去。走与备份抽屉相同的恢复接口。 */
  const rollback = async () => {
    if (!result?.backupId || inFlight.current) return;
    inFlight.current = true;
    setRolling(true);
    try {
      const r = await lynxApi.restoreBackup(result.backupId, { dryRun: false, overwrite: true });
      const n = r.results.filter((x) => x.applied).length;
      setRolled(true);
      onApplied(r.scan);
      toast(t('bk.rolledToast', { n }));
    } catch (err) {
      toast(errorText(err, t));
    } finally {
      inFlight.current = false;
      setRolling(false);
    }
  };

  const finish = () => {
    onClose();
    toast(t('w.finished', { n: result?.applied ?? 0 }));
  };

  const rowState = (skipped: boolean): RowState => (skipped ? 'skipd' : phase === 'run' ? 'run' : '');
  const keepLabel = (n: string) => t('w.keepN', { n });
  const rows: Row[] = plan.items.map((it, i) => {
    const c = choices[i] ?? 0;
    // 引擎不能写、被锁定、或选了跳过，都不会改动：行状态要和汇总一致，不能显示成「将改动」
    const ign = ignored.has(i);
    const writes = changed[i];
    return {
      id: `${i}-${it.skillId}`,
      name: it.name,
      action: ign ? t('w.ign') : actionLabels(it, actions, keepLabel, keeps[i])[c] ?? '',
      state: rowState(!writes),
    };
  });

  const current = phase === 'edit' ? step : phase === 'run' ? 2 : 3;
  const note = (result?.stripped ?? 0) > 0 ? t('w.res.hidStrip') : undefined;

  let body: ReactNode;
  let footer: ReactNode;

  if (phase === 'done' && result) {
    body = (
      <DoneStep
        applied={result.applied}
        skipped={Math.max(plan.items.length - result.changed, 0)}
        snapshot={result.snapshot}
        note={note}
        rolled={rolled}
      />
    );
    footer = (
      <>
        <span className="ro" />
        {!rolled && result.backupId && (
          <button type="button" className="b-g" onClick={rollback} disabled={rolling}>
            {rolling ? t('w.rolling') : t('w.rollback')}
          </button>
        )}
        <button type="button" className="b-p" onClick={finish} disabled={rolling}>
          {rolled ? t('w.rolledClose') : t('w.fin')}
        </button>
      </>
    );
  } else if (phase === 'run') {
    body = <ProgressStep rows={rows} />;
    footer = (
      <>
        <span className="ro">{t('w.snap')}</span>
        <button type="button" className="b-p" disabled>
          {t('w.running')}
        </button>
      </>
    );
  } else if (step === 0) {
    body = <ReviewStep plan={plan} lead={guide.steps[0][1]} />;
    footer = (
      <>
        <button type="button" className="b-g" onClick={close}>
          {t('w.cancel')}
        </button>
        <span className="ro">{t('w.ro')}</span>
        <button type="button" className="b-p" onClick={() => setStep(1)}>
          {t('w.next')}
        </button>
      </>
    );
  } else if (step === 1) {
    body = <ChooseStep plan={plan} choices={choices} actions={actions} lead={guide.steps[1][1]} onChoose={choose} ignored={ignored} onIgnore={toggleIgnore} keeps={keeps} onKeep={pickKeep} onChooseMany={chooseMany} onIgnoreMany={ignoreMany} />;
    footer = (
      <>
        <button type="button" className="b-g" onClick={() => setStep(0)}>
          {t('w.back')}
        </button>
        <span className="ro">{t('w.ro')}</span>
        <button type="button" className="b-p" onClick={() => setStep(2)}>
          {t('w.next')}
        </button>
      </>
    );
  } else {
    body = (
      <>
        <ConfirmStep lead={guide.steps[2][1]} changes={changes} skips={skips} rows={rows} />
        {ignored.size > 0 && (
          <label className="wig-r">
            {t('w.ignReason')}
            <input value={reason} maxLength={200} placeholder={t('w.ignPh')} onChange={(e) => setReason(e.target.value)} />
          </label>
        )}
      </>
    );
    footer = (
      <>
        <button type="button" className="b-g" onClick={() => setStep(1)}>
          {t('w.back')}
        </button>
        <span className="ro">
          {stale ? t('w.stale') : !canWrite ? t('w.manual') : conflict ? t('w.conflict') : changes ? t('w.snap') : t('w.none')}
        </span>
        <button type="button" className="b-p" disabled={stale || !canWrite || changes === 0 || conflict} onClick={apply}>
          {t('w.applyN', { n: changes })}
        </button>
      </>
    );
  }

  return (
    <>
      <div className={entered ? 'scrim on' : 'scrim'} onClick={close} />
      <aside
        ref={panel}
        className={`wiz${entered ? ' on' : ''} t-${KIND_TONE[plan.kind]}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="wizT"
        tabIndex={-1}
      >
        <WizardHeader count={count} title={guide.title} desc={guide.desc} onClose={close} />
        <Stepper steps={guide.steps} current={current} />
        <div className="wb" key={`${phase}-${step}`}>
          {body}
        </div>
        <footer className="wf">{footer}</footer>
      </aside>
    </>
  );
}
