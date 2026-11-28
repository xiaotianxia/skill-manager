import type { DiffLine } from '../../domain/plans';

const CLASS = { '+': 'p', '-': 'm', ' ': 'o' } as const;

/** 逐行 diff：+ 绿、- 红、空格为上下文 */
export function DiffView({ lines }: { lines: DiffLine[] }) {
  return (
    <div className="diff">
      {lines.map((l, i) => (
        <div key={i} className={CLASS[l.sign]}>
          {l.sign === ' ' ? <>&nbsp;</> : l.sign} {l.text}
        </div>
      ))}
    </div>
  );
}
