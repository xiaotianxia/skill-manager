import type { Guide } from '../../i18n/guides';
import { CheckIcon } from '../common/Icons';

/** 三步进度条。current 为 3 表示全部完成 */
export function Stepper({ steps, current }: { steps: Guide['steps']; current: number }) {
  return (
    <ol className="wst">
      {steps.map(([title], i) => (
        <li key={title} className={i < current ? 'done' : i === current ? 'on' : ''}>
          <span className="n">{i < current ? <CheckIcon /> : i + 1}</span>
          <b>{title}</b>
        </li>
      ))}
    </ol>
  );
}
