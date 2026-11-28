import { useEffect, useMemo, useState } from 'react';
import type { HealthLevel } from '../../domain/model';
import { useI18n } from '../../i18n/I18nProvider';
import { CountUp } from '../common/CountUp';
import { cssVars } from '../common/cssVars';

const TICKS = 60;

interface Props {
  health: number;
  level: HealthLevel;
  active: boolean;
}

/** 60 根刻度组成的健康环：按分数依次点亮，颜色从蓝渐变到青 */
export function HealthRing({ health, level, active }: Props) {
  const { t } = useI18n();
  const [lit, setLit] = useState(0);

  const ticks = useMemo(
    () =>
      Array.from({ length: TICKS }, (_, i) => {
        const a = (i / TICKS) * 2 * Math.PI - Math.PI / 2;
        const big = i % 5 === 0;
        const r2 = big ? 114 : 107;
        return {
          i,
          big,
          x1: (120 + Math.cos(a) * 92).toFixed(1),
          y1: (120 + Math.sin(a) * 92).toFixed(1),
          x2: (120 + Math.cos(a) * r2).toFixed(1),
          y2: (120 + Math.sin(a) * r2).toFixed(1),
        };
      }),
    [],
  );

  // 每次切回大盘、或分数变化都从 0 重新点亮
  useEffect(() => {
    setLit(0);
    if (!active) return;
    const frame = requestAnimationFrame(() => setLit(Math.round((health / 100) * TICKS)));
    return () => cancelAnimationFrame(frame);
  }, [health, active]);

  return (
    <div className="c health span4" style={cssVars({ '--d': 1 })}>
      <div className="ringbox">
        <svg id="ring" viewBox="0 0 240 240">
          {ticks.map((k) => {
            const f = lit > 1 ? k.i / (lit - 1) : 0;
            const style =
              k.i < lit
                ? {
                    transition: `stroke .35s ${k.i * 18}ms`,
                    stroke: `rgb(${Math.round(47 - 47 * f)},${Math.round(107 + 87 * f)},255)`,
                  }
                : undefined;
            return (
              <line
                key={k.i}
                x1={k.x1}
                y1={k.y1}
                x2={k.x2}
                y2={k.y2}
                strokeWidth={k.big ? 5 : 4}
                strokeLinecap="round"
                style={style}
              />
            );
          })}
        </svg>
        <div className="rc">
          <b>
            <CountUp value={health} active={active} />
          </b>
          <span>{t('ring.l')}</span>
        </div>
      </div>
      <span className="badge">{t(`badge.${level}`)}</span>
    </div>
  );
}
