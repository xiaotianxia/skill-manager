import { useI18n } from '../../i18n/I18nProvider';
import { CheckIcon, UndoIcon } from '../common/Icons';

interface Props {
  applied: number;
  skipped: number;
  snapshot: string;
  note?: string;
  /** 已回滚：整套改动已被撤销，只剩查看 */
  rolled: boolean;
}

export function DoneStep({ applied, skipped, snapshot, note, rolled }: Props) {
  const { t } = useI18n();
  return (
    <div className="wdone">
      <span className={rolled ? 'bigc rolled' : 'bigc'}>
        {rolled ? <UndoIcon /> : <CheckIcon />}
      </span>
      <h4>{rolled ? t('w.rolledTitle') : t('w.done.t')}</h4>
      <p>{rolled ? t('w.rolled', { s: snapshot }) : t('w.done.s', { n: applied, m: skipped })}</p>
      {note && !rolled && <p>{note}</p>}
      <span className="snap">
        {t('w.sn')} {snapshot}
      </span>
    </div>
  );
}
