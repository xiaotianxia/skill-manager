import { useEffect, useRef, useState } from 'react';
import { lynxApi } from '../../api/client';
import type { RestoreItem, ScanResult } from '../../api/types';
import { useI18n } from '../../i18n/I18nProvider';
import { errorText } from '../../utils/errorText';
import '../../styles/backup.css';

interface Props {
  id: string;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onBack: () => void;
  onRestored: (scan: ScanResult | undefined, complete: boolean, count: number) => void;
}

export function RestorePreview({ id, busy, setBusy, onBack, onRestored }: Props) {
  const { t } = useI18n();
  const [items, setItems] = useState<RestoreItem[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [attempt, setAttempt] = useState(0);
  const [review, setReview] = useState(false);
  const [error, setError] = useState('');
  const pending = useRef(false);

  useEffect(() => {
    let active = true;
    setItems([]);
    setSelected([]);
    setReview(false);
    setError('');
    lynxApi.restoreBackup(id, { dryRun: true }).then((response) => {
      if (!active) return;
      if (response.results.some((item) => !item.revision && (item.status === 'ready' || item.status === 'conflict'))) {
        setError(t('err.oldEngine'));
        return;
      }
      setItems(response.results);
    }).catch((err) => {
      if (active) setError(errorText(err, t));
    });
    return () => { active = false; };
  }, [id, attempt, t]);

  const approved = items.filter((item) => item.revision && (item.status === 'ready' ||
    (item.status === 'conflict' && selected.includes(item.index))));
  const apply = async () => {
    if (pending.current || !approved.length || review) return;
    pending.current = true;
    setBusy(true);
    try {
      const approvals = Object.fromEntries(approved.map((item) => [item.index, item.revision!]));
      const response = await lynxApi.restoreBackup(id, { dryRun: false, approvals });
      const count = response.results.filter((item) => item.applied).length;
      const complete = response.results.length > 0 && response.results.every((item) =>
        item.status === 'restored' || item.status === 'unchanged');
      setReview(true);
      setItems(response.results);
      onRestored(response.scan, complete, count);
    } catch (err) {
      setError(errorText(err, t));
      setReview(true);
    } finally {
      setBusy(false);
      pending.current = false;
    }
  };

  return (
    <>
      <div className="bk-body">
        <p className="bk-lead" role="status">
          {error || (review ? t('bk.partial') : items.length ? t('bk.preview.sub') : t('loading'))}
        </p>
        <ul className="bk-items">
          {items.map((item) => (
            <li key={item.index} className="bk-item">
              <span className={`bk-chip s-${item.status}`}>{t(`bk.s.${item.status}`)}</span>
              <div className="bk-ip">
                <b>{item.path}</b>
                {item.status !== 'restored' && <span>{item.detail}</span>}
                {!review && item.status === 'conflict' && (
                  <label className="bk-ow">
                    <input type="checkbox" disabled={busy} checked={selected.includes(item.index)}
                      onChange={(event) => setSelected(event.target.checked
                        ? [...selected, item.index] : selected.filter((index) => index !== item.index))} />
                    {t('bk.overwriteOne')}
                  </label>
                )}
              </div>
            </li>
          ))}
        </ul>
      </div>
      <footer className="wf">
        <button type="button" className="b-g" disabled={busy} onClick={onBack}>{t('w.back')}</button>
        <span className="ro">{t('bk.safe')}</span>
        {review || error ? (
          <button type="button" className="b-p" disabled={busy} onClick={() => setAttempt((value) => value + 1)}>
            {t('bk.previewAgain')}
          </button>
        ) : (
          <button type="button" className="b-p" disabled={busy || !approved.length} onClick={apply}>
            {busy ? t('w.rolling') : approved.length ? t('bk.apply', { n: approved.length }) : t('bk.nothing')}
          </button>
        )}
      </footer>
    </>
  );
}
