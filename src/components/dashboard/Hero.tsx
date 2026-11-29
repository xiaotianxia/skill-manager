import type { Model } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { cssVars } from '../common/cssVars';
import { RescanIcon } from '../common/Icons';
import { Rich } from '../common/Rich';
import { LynxFace } from './LynxFace';

interface Props {
  model: Model;
  scanning: boolean;
  onRescan: () => void;
  onGovern: () => void;
}

export function Hero({ model, scanning, onRescan, onGovern }: Props) {
  const { t } = useI18n();
  const { stats, level } = model;

  return (
    <div className={scanning ? 'c hero span8 scanning' : 'c hero span8'} id="hero" style={cssVars({ '--d': 0 })}>
      <svg className="poly" viewBox="0 0 640 360" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
        <polygon points="640,0 430,0 640,170" fill="#fff" opacity=".07" />
        <polygon points="430,0 640,170 520,230" fill="#8FE6FF" opacity=".10" />
        <polygon points="640,170 520,230 640,360" fill="#0B1F4D" opacity=".10" />
        <polygon points="520,230 400,360 640,360" fill="#fff" opacity=".08" />
        <polygon points="300,360 400,360 340,290" fill="#00C2FF" opacity=".2" />
        <polygon points="0,360 140,360 60,250" fill="#0B1F4D" opacity=".10" />
        <polygon points="0,0 120,0 0,110" fill="#fff" opacity=".08" />
        <polygon points="430,0 520,0 470,70" fill="#fff" opacity=".10" />
      </svg>
      <LynxFace scanning={scanning} />
      <div className="hero-in">
        <Rich as="h1" html={t('hero.h1', { total: stats.total, verdict: t(`verdict.${level}`) })} />
        <p>{t('hero.lead', { roots: stats.roots, findings: stats.findings })}</p>
        <div className="row">
          {/* id 被托盘菜单的「重新扫描」用 getElementById 触发，不要改 */}
          <button type="button" className="btn-w" id="rescan" disabled={scanning} onClick={onRescan}>
            <RescanIcon />
            <span>{scanning ? t('scanning') : t('hero.scan')}</span>
          </button>
          <button type="button" className="btn-g" onClick={onGovern}>
            <span>{t('hero.go')}</span> →
          </button>
        </div>
      </div>
    </div>
  );
}
