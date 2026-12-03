import { useCallback, useEffect, useRef, useState } from 'react';
import { lynxApi } from '../../api/client';
import type { BackupList, BackupRow, RestoreItem } from '../../api/types';
import { useEntered } from '../../hooks/useEntered';
import { useI18n } from '../../i18n/I18nProvider';
import type { UiKey } from '../../i18n/ui';
import { relTime } from '../../utils/reltime';
import { useToast } from '../common/Toast';
import '../../styles/backup.css';

interface Props {
  onClose: () => void;
  /** 真正恢复了文件之后通知外层重新扫描 */
  onRestored: () => void;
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

/** 备份与恢复抽屉：备份列表 → 恢复预览 → 确认恢复。所有写盘动作都由用户点击触发。 */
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

  const openRestore = (row: BackupRow) =>
    guard(async () => {
      const r = await lynxApi.restoreBackup(row.id, { dryRun: true });
      setOverwrite(false);
      setDetail({ row, items: r.results });
    });

  const applyRestore = () => {
    if (!detail) return;
    return guard(async () => {
      const r = await lynxApi.restoreBackup(detail.row.id, { dryRun: false, overwrite });
      const n = r.results.filter((x) => x.applied).length;
      toast(t('bk.restored', { n }));
      setDetail(null);
      if (n > 0) onRestored();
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

  const openFolder = () =>
    guard(async () => {
      await lynxApi.openBackupFolder();
    });

  const opLabel = (row: BackupRow) => t(OP_KEY[row.op ?? ''] ?? 'bk.op.other');
  const rows = list?.backups ?? [];
  const count = (s: RestoreItem['status']) => detail?.items.filter((i) => i.status === s).length ?? 0;
  const todo = count('ready') + (overwrite ? count('conflict') : 0);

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
        <header className="bk-head">
          <div className="bk-t">
            <h3 id="bkT">{detail ? t('bk.preview.h') : t('bk.h')}</h3>
            <p>{detail ? `${opLabel(detail.row)} · ${relTime(iso(detail.row.created), lang)}` : t('bk.sub')}</p>
          </div>
          <button type="button" className="um-x" aria-label={t('usage.close')} title={t('usage.close')} onClick={close}>
            ×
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
                  {rows.map((row) => (
                    <li key={row.id} className={`bk-row${row.status === 'corrupt' ? ' bad' : ''}`}>
                      <div className="bk-main">
                        <div className="bk-line">
                          <b>{opLabel(row)}</b>
                          {row.pinned && <span className="bk-tag pin">{t('bk.pinned')}</span>}
                          {row.status === 'restored' && <span className="bk-tag ok">{t('bk.restoredTag')}</span>}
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
                            {t('bk.restore')}
                          </button>
                        )}
                        {row.status !== 'corrupt' && (
                          <button type="button" className="bk-b" disabled={busy} onClick={() => togglePin(row)}>
                            {row.pinned ? t('bk.unpin') : t('bk.pin')}
                          </button>
                        )}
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
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <footer className="wf">
              <span className="ro">
                {list
                  ? t('bk.total', { n: rows.length, size: fmtSize(list.total_bytes) }) +
                    (list.size_warning ? ` · ${t('bk.warn')}` : '')
                  : ''}
              </span>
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
