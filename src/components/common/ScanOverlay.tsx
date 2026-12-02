import { useI18n } from '../../i18n/I18nProvider';
import { LynxFace } from '../dashboard/LynxFace';
import { ScanProgress } from './ScanProgress';

/** 扫描时的全屏半透明遮罩：盖住看板、挡住误操作，中间一张进度卡。猞猁头像专注地左右扫视；进度复用 ScanProgress（挂载时才向引擎要进度）。启动时的首次扫描和手动重扫共用。 */
export function ScanOverlay() {
  const { t } = useI18n();
  return (
    <div className="scan-ov" aria-busy="true">
      <div className="scan-ov-card">
        <LynxFace scanning className="scan-ov-face" />
        <h2>{t('scanning')}</h2>
        <ScanProgress active />
      </div>
    </div>
  );
}
