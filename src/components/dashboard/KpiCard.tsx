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
}

export function KpiCard({ tone, icon, value, label, delay, active }: Props) {
  return (
    <div className={`k t-${tone} span3`} style={cssVars({ '--d': delay })}>
      <span className="ki">{icon}</span>
      <div>
        <b>
          <CountUp value={value} active={active} />
        </b>
        <span>{label}</span>
      </div>
    </div>
  );
}
