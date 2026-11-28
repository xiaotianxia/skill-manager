import { useI18n } from '../../i18n/I18nProvider';
import { CheckIcon } from '../common/Icons';

interface Props {
  applied: number;
  skipped: number;
  snapshot: string;
  note?: string;
}

export function DoneStep({ applied, skipped, snapshot, note }: Props) {
  const { t } = useI18n();
  return (
    <div className="wdone">
      <span className="bigc">
        <CheckIcon />
      </span>
      <h4>{t('w.done.t')}</h4>
      <p>{t('w.done.s', { n: applied, m: skipped })}</p>
      {note && <p>{note}</p>}
      <span className="snap">
        {t('w.sn')} {snapshot}
      </span>
    </div>
  );
}
