import { useEffect, useRef, useState } from 'react';
import type { Model } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { cssVars } from '../common/cssVars';
import { RescanIcon } from '../common/Icons';
import { Rich } from '../common/Rich';
import { LynxFace } from './LynxFace';

interface Props {
  model: Model;
  scanning: boolean;
  refreshFailed: boolean;
  onRescan: () => void;
  onGovern: () => void;
}

export function Hero({ model, scanning, refreshFailed, onRescan, onGovern }: Props) {
  const { t, lang } = useI18n();
  const last = model.scannedAt ? new Date(model.scannedAt * 1000).toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US', {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
  }) : '';
  const { stats, level } = model;
  const btnRef = useRef<HTMLButtonElement>(null);
  const heroRef = useRef<HTMLDivElement>(null);
  const [heroClass, setHeroClass] = useState('');
  const [btnClass, setBtnClass] = useState('');
  const scanningRef = useRef(scanning);

  useEffect(() => {
    scanningRef.current = scanning;
  }, [scanning]);

  // 扫描状态变化时的动画触发
  useEffect(() => {
    const hero = heroRef.current;
    const btn = btnRef.current;
    if (!hero || !btn) return;

    if (scanning) {
      // 开始扫描：hero 呼吸光晕 + 扫光，按钮爆发动画
      setHeroClass('scanning');
      setBtnClass('scanning-start');
      // 爆发动画结束后移除类，避免重复触发
      const t1 = setTimeout(() => setBtnClass(''), 600);
      return () => clearTimeout(t1);
    } else {
      // 扫描完成：庆祝动画
      setHeroClass('scan-done');
      setBtnClass('scan-done');
      const t2 = setTimeout(() => {
        setHeroClass('');
        setBtnClass('');
      }, 900);
      return () => clearTimeout(t2);
    }
  }, [scanning]);

  // 组合 className
  const baseClass = 'c hero span8';
  const scanningClass = scanning ? 'scanning' : '';
  const finalHeroClass = [baseClass, scanningClass, heroClass].filter(Boolean).join(' ');

  return (
    <div ref={heroRef} className={finalHeroClass} id="hero" style={cssVars({ '--d': 0 })}>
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
        <p role="status">{last && t('hero.last', { time: last })} {refreshFailed && t('hero.refreshFail')}</p>
        <div className="row">
          {/* id 被托盘菜单的「重新扫描」用 getElementById 触发，不要改 */}
          <button type="button" className={`btn-w ${btnClass}`} id="rescan" disabled={scanning} onClick={onRescan} ref={btnRef}>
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
