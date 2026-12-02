import type { DiffLine } from '../../domain/plans';
import { useProgressive } from '../../hooks/useProgressive';
import { MoreButton } from '../common/MoreButton';

const CLASS = { '+': 'p', '-': 'm', ' ': 'o' } as const;

/** 逐行 diff：+ 绿、- 红、空格为上下文。行数多时分批显示，容器限高后内部滚动。 */
export function DiffView({ lines }: { lines: DiffLine[] }) {
  const { shown, rest, more } = useProgressive(lines, 40);
  return (
    <div className="diff">
      {shown.map((l, i) => (
        <div key={i} className={CLASS[l.sign]}>
          {l.sign === ' ' ? <>&nbsp;</> : l.sign} {l.text}
        </div>
      ))}
      <MoreButton rest={rest} onMore={more} />
    </div>
  );
}
