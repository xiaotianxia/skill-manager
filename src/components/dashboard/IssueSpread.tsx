import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type { Kind } from '../../domain/kinds';
import type { KindSummary } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { GUIDES } from '../../i18n/guides';
import { cssVars } from '../common/cssVars';

const GAP = 10;
const MARGIN = 8;

interface Hover {
  item: KindSummary;
  pct: number;
  rect: DOMRect;
}

/** 问题分布：一条按数量分段的色条 + 一份可点击的分类清单；悬浮/聚焦显示这类问题的说明和占比 */
export function IssueSpread({ kinds, onGo }: { kinds: KindSummary[]; onGo: (kind: Kind) => void }) {
  const { lang, t } = useI18n();
  const total = kinds.reduce((sum, k) => sum + k.count, 0) || 1;
  const [hover, setHover] = useState<Hover | null>(null);
  const tipRef = useRef<HTMLDivElement>(null);

  const show = (item: KindSummary, el: HTMLElement) =>
    setHover({ item, pct: Math.round((item.count / total) * 100), rect: el.getBoundingClientRect() });
  const hide = () => setHover(null);

  // 页面或列表滚动后位置会对不上，直接收起
  useEffect(() => {
    if (!hover) return;
    window.addEventListener('scroll', hide, true);
    return () => window.removeEventListener('scroll', hide, true);
  }, [hover]);

  // 测量实际尺寸后再定位：默认在条目上方居中，放不下翻到下方，左右不出屏
  useLayoutEffect(() => {
    const el = tipRef.current;
    if (!hover || !el) return;
    const { rect } = hover;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    const left = Math.min(Math.max(rect.left + rect.width / 2 - w / 2, MARGIN), window.innerWidth - w - MARGIN);
    const above = rect.top - h - GAP;
    el.style.left = `${left}px`;
    el.style.top = `${above >= MARGIN ? above : rect.bottom + GAP}px`;
  }, [hover]);

  const hg = hover ? GUIDES[hover.item.kind][lang] : null;

  return (
    <div className="c span4 fillc" style={cssVars({ '--d': 7 })}>
      <h3>{t('iss.h')}</h3>
      <p className="sub">{t('iss.sub')}</p>
      <div className="ilist" onMouseLeave={hide}>
        {kinds.map((k, i) => {
          const g = GUIDES[k.kind][lang];
          // 占比色块：宽度 = 该类问题占全部问题的比例（至少 4%，免得小类看不见）
          const pct = Math.max(4, Math.round((k.count / total) * 100));
          return (
            <button
              key={k.kind}
              type="button"
              className={`ir ir-fill t-${k.tone}`}
              style={cssVars({ '--p': pct, '--j': i })}
              aria-describedby={hover?.item.kind === k.kind ? 'iss-tip' : undefined}
              onMouseEnter={(e) => show(k, e.currentTarget)}
              onFocus={(e) => show(k, e.currentTarget)}
              onBlur={hide}
              onClick={() => {
                hide();
                onGo(k.kind);
              }}
            >
              <span className="dc" />
              <span className="tx">
                <b>{g.title}</b>
                <em>{g.why}</em>
              </span>
              <span className="cnt">{k.count}</span>
            </button>
          );
        })}
      </div>
      {hover &&
        hg &&
        createPortal(
          <div ref={tipRef} id="iss-tip" role="tooltip" className={`tip on sk-tip is-hint t-${hover.item.tone}`}>
            <div className="tn">
              <i className="dc" />
              {hg.title}
            </div>
            <p className="td">{hg.desc}</p>
            <div className="ib">
              <i style={{ width: `${Math.max(4, hover.pct)}%` }} />
            </div>
            <div className="im">
              <span>{t('iss.count', { n: hover.item.count })}</span>
              <span>{t('iss.share', { p: hover.pct })}</span>
            </div>
            <div className="ig">{t('iss.go')} →</div>
          </div>,
          document.body,
        )}
    </div>
  );
}
