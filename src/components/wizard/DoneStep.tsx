import { useI18n } from '../../i18n/I18nProvider';
import { AlertIcon, CheckIcon, UndoIcon } from '../common/Icons';
import type { FixItem } from '../../api/types';
import { useProgressive } from '../../hooks/useProgressive';
import { MoreButton } from '../common/MoreButton';
import type { Row } from './ActionRows';
import { ActionRows } from './ActionRows';

interface Props {
  items: FixItem[];
  omitted: Row[];
  snapshot: string | null;
  rolled: boolean;
}

export function DoneStep({ items, omitted, snapshot, rolled }: Props) {
  const { t } = useI18n();
  const completed = items.filter((item) => item.applied);
  const ignored = items.filter((item) => item.status === 'skipped');
  const errors = items.filter((item) => !item.applied && item.status !== 'skipped');
  const { shown, rest, more } = useProgressive([...errors, ...ignored, ...completed]);
  const applied = completed.length;
  const skipped = ignored.length;
  const failed = errors.length;
  const stripped = items.some((item) => item.applied && item.action === 'strip-hidden');
  return (
    <div className="wdone">
      <span className={rolled ? 'bigc rolled' : 'bigc'}>
        {rolled ? <UndoIcon /> : failed || !applied ? <AlertIcon /> : <CheckIcon />}
      </span>
      <h4>{rolled ? t('w.rolledTitle') : t(failed ? 'w.partial' : applied ? 'w.done.t' : 'w.noApplied')}</h4>
      {rolled ? <p>{t('w.filesRestored')}</p> : (
        <>
          <p>{t('w.outcomes', { n: applied, m: skipped, k: failed })}</p>
          {stripped && <p>{t('w.res.hidStrip')}</p>}
          {items.length > 0 && (
            <details className="fix-details" open={failed + skipped > 0}>
              <summary>{t('bk.detail')}</summary>
              {shown.map((item, index) => (
                <p key={index} className={item.applied ? '' : 'fix-warning'}>
                  <b title={item.skill_id}>{item.skill}</b> · {t(item.applied ? 'w.applied' : item.status === 'skipped' ? 'w.skipped' : 'bk.s.failed')} · {item.detail}
                </p>
              ))}
              <MoreButton rest={rest} onMore={more} />
            </details>
          )}
          {omitted.length > 0 && (
            <details className="fix-details">
              <summary>{t('w.omitted', { n: omitted.length })}</summary>
              <ActionRows rows={omitted} />
            </details>
          )}
        </>
      )}
      {snapshot && <span className="snap">{t('w.sn')} {snapshot}</span>}
    </div>
  );
}
