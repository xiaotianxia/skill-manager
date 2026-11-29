import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { KIND_TONE } from '../../domain/kinds';
import type { SkillView } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { GUIDES, sourceLabel } from '../../i18n/guides';
import { cssVars } from '../common/cssVars';

interface Hover {
  skill: SkillView;
  rect: DOMRect;
}

interface Props {
  skills: SkillView[];
  lit: number;
  flagged: number;
  risky: number;
  /** 跳到总览页并定位到这个 skill */
  onOpenSkill: (id: string) => void;
}

const GAP = 10;
const MARGIN = 8;
/** 鼠标从圆点移向卡片要跨过一段空隙，给一点宽限时间，卡片才不会在半路消失 */
const HIDE_DELAY = 220;

/** 每个 skill 一个点：亮 = 没问题，红 = 有安全风险。悬浮显示该 skill 的具体信息，卡片可进入、可跳转。 */
export function DotGrid({ skills, lit, flagged, risky, onOpenSkill }: Props) {
  const { lang, t } = useI18n();
  const [hover, setHover] = useState<Hover | null>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const timer = useRef<number | undefined>(undefined);

  const cancelHide = () => window.clearTimeout(timer.current);
  const hideNow = () => {
    cancelHide();
    setHover(null);
  };
  const scheduleHide = () => {
    cancelHide();
    timer.current = window.setTimeout(() => setHover(null), HIDE_DELAY);
  };
  const show = (skill: SkillView, el: HTMLElement) => {
    cancelHide();
    setHover({ skill, rect: el.getBoundingClientRect() });
  };

  useEffect(() => () => window.clearTimeout(timer.current), []);

  // 页面滚动后卡片位置就对不上圆点了，直接收起
  useEffect(() => {
    if (!hover) return;
    const onScroll = () => setHover(null);
    window.addEventListener('scroll', onScroll, true);
    return () => window.removeEventListener('scroll', onScroll, true);
  }, [hover]);

  // 测量 tooltip 实际尺寸后再定位：默认在圆点上方居中，放不下就翻到下方，左右不出屏
  useLayoutEffect(() => {
    const el = tipRef.current;
    if (!hover || !el) return;
    const { rect } = hover;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    const left = Math.min(Math.max(rect.left + rect.width / 2 - w / 2, MARGIN), window.innerWidth - w - MARGIN);
    const above = rect.top - h - GAP;
    const top = above >= MARGIN ? above : rect.bottom + GAP;
    el.style.left = `${left}px`;
    el.style.top = `${top}px`;
  }, [hover]);

  return (
    <div className="c span4" style={cssVars({ '--d': 6 })}>
      <div className="dh">
        <div>
          <h3>{t('dots.h', { total: skills.length })}</h3>
          <p className="sub">{t('dots.sub')}</p>
        </div>
        <div className="legend">
          <span>
            <i className="l1" />
            <span>{t('lg1', { lit })}</span>
          </span>
          <span>
            <i className="l2" />
            <span>{t('lg2', { dark: flagged })}</span>
          </span>
          <span>
            <i className="l3" />
            <span>{t('lg3', { risk: risky })}</span>
          </span>
        </div>
      </div>
      <div className="dotgrid" onMouseLeave={scheduleHide}>
        {skills.map((s, i) => {
          const cls = [s.kinds.length ? '' : 'lit', s.kinds.includes('sec') ? 'risk' : ''].filter(Boolean).join(' ');
          return (
            <i
              key={s.id}
              className={cls}
              style={cssVars({ '--i': i })}
              aria-label={s.name}
              onMouseEnter={(e) => show(s, e.currentTarget)}
              onClick={(e) => show(s, e.currentTarget)}
            />
          );
        })}
      </div>
      {hover &&
        createPortal(
          // 名称、描述、版本都来自磁盘，一律按普通文本渲染
          <div
            ref={tipRef}
            className="tip on sk-tip"
            role="tooltip"
            onMouseEnter={cancelHide}
            onMouseLeave={scheduleHide}
          >
            <div className="tn">{hover.skill.name}</div>
            <div className={`ts s-${hover.skill.status}`}>
              <i />
              {t(`f.${hover.skill.status}`)}
            </div>
            <p className="td">{hover.skill.description || t('desc.none')}</p>
            {hover.skill.kinds.length > 0 && (
              <div className="tk">
                {hover.skill.kinds.map((k) => (
                  <span key={k} className={`tg t-${KIND_TONE[k]}`}>
                    {GUIDES[k][lang].title}
                  </span>
                ))}
              </div>
            )}
            <div className="tm">
              <div>
                <label>{t('lbl.files')}</label>
                <em>{hover.skill.files}</em>
              </div>
              <div>
                <label>{t('lbl.ver')}</label>
                <em>{hover.skill.version || t('none')}</em>
              </div>
              <div>
                <label>{t('lbl.src')}</label>
                <em>{sourceLabel(hover.skill.source, lang)}</em>
              </div>
            </div>
            <button
              type="button"
              className="tgo"
              onClick={() => {
                const id = hover.skill.id;
                hideNow();
                onOpenSkill(id);
              }}
            >
              {t('tip.open')} →
            </button>
          </div>,
          document.body,
        )}
    </div>
  );
}
