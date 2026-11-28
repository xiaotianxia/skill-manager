import { useI18n } from '../../i18n/I18nProvider';
import { Rich } from '../common/Rich';
import { ActionRows, type Row } from './ActionRows';

interface Props {
  lead: string;
  changes: number;
  skips: number;
  rows: Row[];
}

/** 第 3 步：汇总改动数量并列出每项动作，确认后才写盘 */
export function ConfirmStep({ lead, changes, skips, rows }: Props) {
  const { t } = useI18n();
  return (
    <>
      <Rich as="p" className="wlead" html={lead} />
      <div className="wsum">
        <div>
          <b>{changes}</b>
          <span>{t('w.chg')}</span>
        </div>
        <div>
          <b>{skips}</b>
          <span>{t('w.skip')}</span>
        </div>
        <div>
          <b className="sm">{t('w.auto')}</b>
          <span>{t('w.sn')}</span>
        </div>
      </div>
      <ActionRows rows={rows} />
    </>
  );
}
