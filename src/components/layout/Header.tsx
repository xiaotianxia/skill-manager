import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ComponentType } from 'react';
import logo from '../../assets/logo.svg';
import type { View } from '../../domain/view';
import { useI18n } from '../../i18n/I18nProvider';
import type { UiKey } from '../../i18n/ui';
import { BoxIcon, DashIcon, HistoryIcon, MoonIcon, ShieldCheckIcon, SunIcon } from '../common/Icons';

const TABS: ReadonlyArray<{ view: View; label: UiKey; Icon: ComponentType }> = [
  { view: 'dash', label: 'nav.dash', Icon: DashIcon },
  { view: 'inv', label: 'nav.inv', Icon: BoxIcon },
  { view: 'gov', label: 'nav.gov', Icon: ShieldCheckIcon },
];

interface Props {
  view: View;
  onView: (view: View) => void;
  counts: { inv: number; gov: number };
  onToggleTheme: () => void;
  onBackups: () => void;
}

/** 顶栏：品牌、三个视图的分段导航（带滑动指示条）、语言和主题开关 */
export function Header({ view, onView, counts, onToggleTheme, onBackups }: Props) {
  const { lang, toggleLang, t } = useI18n();
  const buttons = useRef<Record<View, HTMLButtonElement | null>>({ dash: null, inv: null, gov: null });
  const [pos, setPos] = useState({ w: 0, x: 0 });

  const measure = useCallback(() => {
    const b = buttons.current[view];
    if (b) setPos({ w: b.offsetWidth, x: b.offsetLeft });
  }, [view]);

  // 文案换语言、角标数字变化都会改变按钮宽度
  useLayoutEffect(measure, [measure, lang, counts.inv, counts.gov]);

  useEffect(() => {
    window.addEventListener('resize', measure);
    void document.fonts?.ready.then(measure);
    return () => window.removeEventListener('resize', measure);
  }, [measure]);

  return (
    <header className="top" data-tauri-drag-region>
      <div className="brand" tabIndex={0}>
        <img src={logo} alt="Lynx" />
        <b>Lynx</b>
        <div className="brand-tip" role="tooltip">
          <p className="bt-h">{t('brand.tip.1')}</p>
          <p>{t('brand.tip.2')}</p>
          <p className="bt-f">{t('brand.tip.3')}</p>
        </div>
      </div>

      <nav className="seg">
        <i className="ind" style={{ width: pos.w, transform: `translateX(${pos.x}px)` }} />
        {TABS.map(({ view: v, label, Icon }) => (
          <button
            key={v}
            type="button"
            data-view={v}
            className={view === v ? 'on' : ''}
            ref={(el) => {
              buttons.current[v] = el;
            }}
            onClick={() => onView(v)}
          >
            <Icon />
            <span>{t(label)}</span>
            {v !== 'dash' && <span className="nb">{counts[v]}</span>}
          </button>
        ))}
      </nav>

      <div className="ctl">
        <button type="button" id="bk" className="rb rb-l" title={t('bk.title')} onClick={onBackups}>
          <HistoryIcon />
          <span>{t('bk.short')}</span>
        </button>
        <button type="button" id="lang" className="rb" title={t('lang.title')} onClick={toggleLang}>
          {lang === 'zh' ? 'EN' : '中'}
        </button>
        <button type="button" id="theme" className="rb" title={t('theme.title')} onClick={onToggleTheme}>
          <SunIcon className="sun" />
          <MoonIcon className="moon" />
        </button>
      </div>
    </header>
  );
}
