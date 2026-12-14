import { useEffect, useRef } from 'react';
import type { Kind, Tone } from '../../domain/kinds';
import { useI18n } from '../../i18n/I18nProvider';
import { GUIDES } from '../../i18n/guides';
import { format } from '../../i18n/ui';
import { cssVars } from '../common/cssVars';
import { ChevronIcon } from '../common/Icons';
import { Rich } from '../common/Rich';
import { useRevealOnOpen } from '../common/useRevealOnOpen';

/** 这类问题涉及的一个 skill：点它跳到卡片 */
export interface Affected {
  id: string;
  label: string;
}

interface Props {
  kind: Kind;
  tone: Tone;
  count: number;
  index: number;
  open: boolean;
  /** 前几个涉及的 skill */
  affected: Affected[];
  /** 没列出来的还有几个 */
  more: number;
  onToggle: () => void;
  onRun: () => void;
  onLocate: (id: string) => void;
}

/** 一类问题：折叠标题 + 三步处理说明 + 涉及的 skill + 进入向导的按钮 */
export function IssueCard({ kind, tone, count, index, open, affected, more, onToggle, onRun, onLocate }: Props) {
  const { lang, t } = useI18n();
  const g = GUIDES[kind][lang];
  const ref = useRevealOnOpen<HTMLElement>(open);
  // 收起时内容只是高度为 0，里面的按钮仍在 Tab 序列里：加 inert，键盘和读屏都跳过它
  const bodyRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    bodyRef.current?.toggleAttribute('inert', !open);
  }, [open]);

  return (
    <article ref={ref} className={`iss t-${tone}${open ? ' open' : ''}`} id={`iss-${kind}`} style={cssVars({ '--i': index })}>
      <button type="button" className="ih" aria-expanded={open} aria-controls={`iss-${kind}-b`} onClick={onToggle}>
        <span className="in">{count}</span>
        <span className="it">
          <b>{g.title}</b>
          <em>{g.desc}</em>
        </span>
        <span className="ch">
          <ChevronIcon />
        </span>
      </button>
      <div className="ib" id={`iss-${kind}-b`} ref={bodyRef}>
        <div className="ibi">
          <div className="pad">
            <ol className="steps">
              {g.steps.map(([title, body], j) => (
                <li key={title}>
                  <span className="sn">{t('step.n', { n: j + 1 })}</span>
                  <h4>{title}</h4>
                  <Rich as="p" html={body} />
                </li>
              ))}
            </ol>
            {affected.length > 0 && (
              <div className="aff">
                <span>{t('gov.aff')}</span>
                {affected.map((a, j) => (
                  <button key={`${a.id}-${j}`} type="button" title={t('gov.affTip')} onClick={() => onLocate(a.id)}>
                    {a.label}
                  </button>
                ))}
                {more > 0 && <em>{t('gov.affMore', { n: more })}</em>}
              </div>
            )}
            <div className="cta">
              <button type="button" className="b-p" onClick={onRun}>
                {format(g.cta, { n: count })}
              </button>
            </div>
          </div>
        </div>
      </div>
    </article>
  );
}
