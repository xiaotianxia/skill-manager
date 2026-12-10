import type { ReactNode } from 'react';
import type { Tone } from '../../domain/kinds';
import { CountUp } from '../common/CountUp';
import { cssVars } from '../common/cssVars';

interface Props {
  tone: Tone;
  icon: ReactNode;
  value: number;
  label: string;
  delay: number;
  active: boolean;
  /** 有它才是可点的卡片（带悬浮动效）；没有就是纯展示 */
  onClick?: () => void;
}

export function KpiCard({ tone, icon, value, label, delay, active, onClick }: Props) {
  const cls = `k t-${tone} span3${onClick ? ' go' : ''}`;
  const style = cssVars({ '--d': delay });
  const body = (
    <>
      <span className="ki">{icon}</span>
      <div>
        <b>
          <CountUp value={value} active={active} />
        </b>
        <span>{label}</span>
      </div>
    </>
  );
  return onClick ? (
    <button type="button" className={cls} style={style} onClick={onClick}>
      {body}
    </button>
  ) : (
    <div className={cls} style={style}>
      {body}
    </div>
  );
}
