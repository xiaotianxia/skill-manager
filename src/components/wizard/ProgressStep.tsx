import { useEntered } from '../../hooks/useEntered';
import { useI18n } from '../../i18n/I18nProvider';
import { cssVars } from '../common/cssVars';
import { ActionRows, type Row } from './ActionRows';

/** 写盘中。引擎一次调用完成，没有分步进度，进度条只做过渡动画，真正的完成以接口返回为准。 */
export function ProgressStep({ rows }: { rows: Row[] }) {
  const { t } = useI18n();
  const entered = useEntered();
  return (
    <>
      <p className="wlead">{t('w.running')}</p>
      <div className="wbar" style={cssVars({ '--p': entered ? '90%' : '0%' })}>
        <i />
      </div>
      <ActionRows rows={rows} />
    </>
  );
}
