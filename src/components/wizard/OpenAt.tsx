import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { lynxApi } from '../../api/client';
import type { OpenTarget } from '../../domain/plans';
import { useI18n } from '../../i18n/I18nProvider';
import { useToast } from '../common/Toast';

const GAP = 8;
const MARGIN = 8;
const DELAY = 180;
let seq = 0;

/** 可点的「文件:行号」：点一下用编辑器打开并定位。悬停或聚焦时显示应用统一的深色提示，挂在 body 下，不会被滚动容器裁切 */
export function OpenAt({ skillId, at, children }: { skillId: string; at: OpenTarget; children: ReactNode }) {
  const { t } = useI18n();
  const toast = useToast();
  const [id] = useState(() => `oa-tip-${++seq}`);
  const [rect, setRect] = useState<DOMRect | null>(null);
  const [busy, setBusy] = useState(false);
  const tipRef = useRef<HTMLDivElement>(null);
  const timer = useRef<number | undefined>(undefined);

  const hide = () => {
    window.clearTimeout(timer.current);
    setRect(null);
  };
  // 稍等一下再出提示，鼠标扫过一列命中时不会闪成一片
  const show = (el: HTMLElement) => {
    window.clearTimeout(timer.current);
    const r = el.getBoundingClientRect();
    timer.current = window.setTimeout(() => setRect(r), DELAY);
  };

  useEffect(() => () => window.clearTimeout(timer.current), []);

  // 滚动后位置对不上，直接收起
  useEffect(() => {
    if (!rect) return;
    window.addEventListener('scroll', hide, true);
    return () => window.removeEventListener('scroll', hide, true);
  }, [rect]);

  // 默认在上方居中，放不下翻到下方，左右不出屏
  useLayoutEffect(() => {
    const el = tipRef.current;
    if (!rect || !el) return;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    const left = Math.min(Math.max(rect.left + rect.width / 2 - w / 2, MARGIN), window.innerWidth - w - MARGIN);
    const above = rect.top - h - GAP;
    el.style.left = `${left}px`;
    el.style.top = `${above >= MARGIN ? above : rect.bottom + GAP}px`;
  }, [rect]);

  const open = () => {
    hide();
    if (busy) return;
    setBusy(true);
    lynxApi
      .openFile(skillId, at)
      .then((r) => {
        if (!r.located) toast(t('w.openNoLine'));
      })
      .catch(() => toast(t('w.openFail')))
      .finally(() => setBusy(false));
  };

  const where = at.line ? t('w.oa.line', { n: at.line }) : at.anchor === 'version' ? t('w.oa.ver') : t('w.oa.desc');

  return (
    <>
      <button
        type="button"
        className={busy ? 'hl-a busy' : 'hl-a'}
        aria-describedby={rect ? id : undefined}
        onMouseEnter={(e) => show(e.currentTarget)}
        onMouseLeave={hide}
        onFocus={(e) => show(e.currentTarget)}
        onBlur={hide}
        onClick={open}
      >
        {children}
      </button>
      {rect &&
        createPortal(
          <div ref={tipRef} id={id} role="tooltip" className="tip on sk-tip is-hint oa-tip">
            <div className="tn">
              <svg viewBox="0 0 16 16" aria-hidden="true">
                <path
                  d="M9 3h4v4M13 3 7.5 8.5M11 9.5V13H3V5h3.5"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
              {t('w.oa.h')}
            </div>
            <p className="td">
              <code>{at.name}</code>
              <span>{where}</span>
            </p>
            <p className="tf">{t('w.oa.f')}</p>
          </div>,
          document.body,
        )}
    </>
  );
}
