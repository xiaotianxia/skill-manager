import { useCallback, useEffect, useRef, useState } from 'react';
import { lynxApi } from '../../api/client';
import type { BackupList, BackupRow, RestoreItem, ScanResult } from '../../api/types';
import { useEntered } from '../../hooks/useEntered';
import { useI18n } from '../../i18n/I18nProvider';
import type { UiKey } from '../../i18n/ui';
import { relTime } from '../../utils/reltime';
import { useToast } from '../common/Toast';
import { ChevronIcon, CloseIcon } from '../common/Icons';
import '../../styles/backup.css';

interface Props {
  onClose: () => void;
  /** 真正恢复了文件之后通知外层刷新：带了 scan 就直接用，没带才重扫 */
  onRestored: (scan?: ScanResult) => void;
}

interface Detail {
  row: BackupRow;
  items: RestoreItem[];
}

const OP_KEY: Record<string, UiKey> = {
  'add-version': 'bk.op.addVersion',
  'pre-restore': 'bk.op.preRestore',
  'fix-symlinks': 'bk.op.fixSymlinks',
  'disable-skill': 'bk.op.disableSkill',
  'disable-flagged': 'bk.op.disableFlagged',
  'strip-hidden': 'bk.op.stripHidden',
  'merge-hub': 'bk.op.mergeHub',
};

const ITEM_STATUS: Record<RestoreItem['status'], UiKey> = {
  ready: 'bk.s.ready',
  unchanged: 'bk.s.unchanged',
  conflict: 'bk.s.conflict',
  refused: 'bk.s.refused',
  restored: 'bk.s.restored',
  failed: 'bk.s.failed',
};

/** 引擎时间是 epoch 秒，relTime 要 ISO 串 */
const iso = (sec: number) => new Date(sec * 1000).toISOString();

function fmtSize(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** 只留路径最后两段，完整路径放在 title 里 */
const tail = (path: string) => path.split('/').filter(Boolean).slice(-2).join('/');

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

/** 备份与回滚抽屉：备份列表（行内详情/置顶/删除）→ 回滚预览 → 确认回滚。所有写盘动作都由用户点击触发。 */
export function BackupPanel({ onClose, onRestored }: Props) {
  const { lang, t } = useI18n();
  const toast = useToast();
  const entered = useEntered();
  const panel = useRef<HTMLElement>(null);

  const [list, setList] = useState<BackupList | null>(null);
  const [failed, setFailed] = useState(false);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [overwrite, setOverwrite] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmDel, setConfirmDel] = useState<string | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  /** 行内展开的「详情」：id → 该行的预览项（来自一次 dry-run） */
  const [expanded, setExpanded] = useState<Record<string, RestoreItem[]>>({});

  const load = useCallback(async () => {
    try {
      setList(await lynxApi.backups());
      setFailed(false);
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
      if (detail) setDetail(null);
      else onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, detail, onClose]);

  const guard = async (fn: () => Promise<void>) => {
    setBusy(true);
    try {
      await fn();
    } catch (err) {
      toast(message(err));
    } finally {
      setBusy(false);
    }
  };

  const preview = (id: string) => lynxApi.restoreBackup(id, { dryRun: true });

  const openRestore = (row: BackupRow) =>
    guard(async () => {
      const r = await preview(row.id);
      setOverwrite(false);
      setDetail({ row, items: r.results });
    });

  /** 行内「详情」展开：懒加载一次预览，之后复用。再点一次收起。 */
  const toggleExpand = (row: BackupRow) =>
    guard(async () => {
      if (expanded[row.id]) {
        setExpanded(({ [row.id]: _, ...rest }) => rest);
        return;
      }
      const r = await preview(row.id);
      setExpanded((prev) => ({ ...prev, [row.id]: r.results }));
    });

  const applyRestore = () => {
    if (!detail) return;
    return guard(async () => {
      const r = await lynxApi.restoreBackup(detail.row.id, { dryRun: false, overwrite });
      const n = r.results.filter((x) => x.applied).length;
      toast(t('bk.rolledToast', { n }));
      setDetail(null);
      setExpanded({});
      if (n > 0) onRestored(r.scan);
      await load();
    });
  };

  const togglePin = (row: BackupRow) =>
    guard(async () => {
      await lynxApi.pinBackup(row.id, !row.pinned);
      await load();
    });

  /** 删除要点两次：第一次变成「确认删除」，第二次才真删 */
  const remove = (row: BackupRow) => {
    if (confirmDel !== row.id) {
      setConfirmDel(row.id);
      return;
    }
    setConfirmDel(null);
    return guard(async () => {
      await lynxApi.deleteBackup(row.id);
      toast(t('bk.deleted'));
      await load();
    });
  };

  /** 清空历史数据（全部备份包，含置顶的）：和删除备份一样要点两次；第一次点后底栏显示要删多少、其中几个是收拢的 */
  const clearAll = () => {
    if (!confirmClear) {
      setConfirmClear(true);
      return;
    }
    setConfirmClear(false);
    return guard(async () => {
      const r = await lynxApi.clearBackups();
      toast(t('bk.clear.done', { n: r.deleted }));
      setExpanded({});
      setConfirmDel(null);
      await load();
    });
  };

  const openFolder = () =>
    guard(async () => {
      await lynxApi.openBackupFolder();
    });

  const opLabel = (row: BackupRow) => t(OP_KEY[row.op ?? ''] ?? 'bk.op.other');
  const rows = list?.backups ?? [];
  // 收拢的备份是撤销收拢的唯一途径，清空前单独提醒
  const hubCount = rows.filter((row) => row.op === 'merge-hub').length;
  const clearWarn = t('bk.clear.warn', { n: rows.length }) + (hubCount ? t('bk.clear.hub', { m: hubCount }) : '');
  const count = (s: RestoreItem['status']) => detail?.items.filter((i) => i.status === s).length ?? 0;
  const todo = count('ready') + (overwrite ? count('conflict') : 0);

  /** 详情行 diff 记号按引擎语义：unchanged=保留不动；ready 写回（原位置丢失）=新增；
   *  ready 还原（退掉改动）/conflict/refused=可能覆盖现有内容=删除；restored=刚被本包回滚过 */
  const diffTone = (it: RestoreItem): 'del' | 'add' | 'keep' => {
    if (it.status === 'unchanged' || it.status === 'restored') return 'keep';
    if (it.detail.startsWith('原位置已不存在')) return 'add';
    return 'del';
  };

  return (
    <>
      <div className={entered ? 'scrim on' : 'scrim'} onClick={close} />
      <aside
        ref={panel}
        className={`wiz bk${entered ? ' on' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="bkT"
        tabIndex={-1}
      >
        <header className="wh">
          <div>
            <h3 id="bkT">{detail ? t('bk.preview.h') : t('bk.h')}</h3>
            <p>{detail ? `${opLabel(detail.row)} · ${relTime(iso(detail.row.created), lang)}` : t('bk.sub')}</p>
          </div>
          <button type="button" className="wx" aria-label={t('usage.close')} onClick={close}>
            <CloseIcon />
          </button>
        </header>

        {detail ? (
          <>
            <div className="bk-body">
              <p className="bk-lead">{t('bk.preview.sub')}</p>
              <ul className="bk-items">
                {detail.items.map((it) => (
                  <li key={it.index} className="bk-item">
                    <span className={`bk-chip s-${it.status}`}>{t(ITEM_STATUS[it.status])}</span>
                    <div className="bk-ip">
                      <b title={it.path}>{tail(it.path)}</b>
                      <span>{it.detail}</span>
                    </div>
                  </li>
                ))}
              </ul>
              {count('conflict') > 0 && (
                <label className="bk-ow">
                  <input type="checkbox" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} />
                  <span>{t('bk.overwrite')}</span>
                </label>
              )}
            </div>
            <footer className="wf">
              <button type="button" className="b-g" disabled={busy} onClick={() => setDetail(null)}>
                {t('w.back')}
              </button>
              <span className="ro">{t('bk.safe')}</span>
              <button type="button" className="b-p" disabled={busy || todo === 0} onClick={applyRestore}>
                {todo ? t('bk.apply', { n: todo }) : t('bk.nothing')}
              </button>
            </footer>
          </>
        ) : (
          <>
            <div className="bk-body">
              {!list ? (
                <div className="bk-empty">{failed ? t('bk.loadFail') : t('loading')}</div>
              ) : rows.length === 0 ? (
                <div className="bk-empty">{t('bk.empty')}</div>
              ) : (
                <ul className="bk-list">
                  {rows.map((row) => {
                    const items = expanded[row.id];
                    const isExp = !!items;
                    return (
                      <li key={row.id} className={`bk-row${row.status === 'corrupt' ? ' bad' : ''}${isExp ? ' exp' : ''}`}>
                        <div className="bk-main">
                          <div className="bk-line">
                            <b>{opLabel(row)}</b>
                            {row.pinned && <span className="bk-tag pin">{t('bk.pinned')}</span>}
                            {row.status === 'restored' && <span className="bk-tag ok">{t('bk.rolledTag')}</span>}
                            {row.status === 'corrupt' && <span className="bk-tag bad">{t('bk.corrupt')}</span>}
                            {row.suggest_cleanup && (
                              <span className="bk-tag warn">
                                {t(row.suggest_cleanup === 'expired' ? 'bk.cleanup.expired' : 'bk.cleanup.restored')}
                              </span>
                            )}
                          </div>
                          <span className="bk-meta">
                            {relTime(iso(row.created), lang)} · {t('bk.items', { n: row.skills, m: row.entries })} ·{' '}
                            {fmtSize(row.size)}
                          </span>
                          {row.error && <span className="bk-err">{row.error}</span>}
                        </div>
                        <div className="bk-acts">
                          {row.status !== 'corrupt' && (
                            <button type="button" className="bk-b main" disabled={busy} onClick={() => openRestore(row)}>
                              {row.status === 'restored' ? t('bk.restoreAgain') : t('bk.restore')}
                            </button>
                          )}
                          <button
                            type="button"
                            className={`bk-b${isExp ? ' on' : ''}`}
                            disabled={busy || row.status === 'corrupt'}
                            onClick={() => toggleExpand(row)}
                          >
                            {t('bk.detail')}
                            <ChevronIcon />
                          </button>
                        </div>
                        {isExp && (
                          <div className="bk-x">
                            {items.map((it) => (
                              <div key={it.index} className={`dv ${diffTone(it)}`} title={it.path}>
                                <i>{diffTone(it) === 'add' ? '+' : diffTone(it) === 'del' ? '−' : '·'}</i>
                                <b>{tail(it.path)}</b>
                                <span>{it.detail}</span>
                              </div>
                            ))}
                            <div className="bk-x-acts">
                              <button type="button" className="bk-b" disabled={busy} onClick={() => togglePin(row)}>
                                {row.pinned ? t('bk.unpin') : t('bk.pin')}
                              </button>
                              <button
                                type="button"
                                className={`bk-b${confirmDel === row.id ? ' danger' : ''}`}
                                disabled={busy || row.pinned}
                                title={row.pinned ? t('bk.pinnedNoDel') : undefined}
                                onClick={() => remove(row)}
                                onBlur={() => setConfirmDel((cur) => (cur === row.id ? null : cur))}
                              >
                                {confirmDel === row.id ? t('bk.delConfirm') : t('bk.del')}
                              </button>
                            </div>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
            <footer className="wf">
              <span className={`ro${confirmClear ? ' bk-warn' : ''}`}>
                {confirmClear
                  ? clearWarn
                  : list
                  ? t('bk.total', { n: rows.length, size: fmtSize(list.total_bytes) }) +
                    (list.size_warning ? ` · ${t('bk.warn')}` : '')
                  : ''}
              </span>
              <button
                type="button"
                className={`b-g${confirmClear ? ' danger' : ''}`}
                disabled={busy || rows.length === 0}
                title={t('bk.clear.tip')}
                onClick={clearAll}
                onBlur={() => setConfirmClear(false)}
              >
                {confirmClear ? t('bk.clear.confirm') : t('bk.clear')}
              </button>
              <button type="button" className="b-g" disabled={busy} onClick={openFolder}>
                {t('bk.openFolder')}
              </button>
            </footer>
          </>
        )}
      </aside>
    </>
  );
}
