import type { ReactNode } from 'react';
import type { DiffLine } from '../../domain/plans';
import { useProgressive } from '../../hooks/useProgressive';
import { MoreButton } from '../common/MoreButton';
import { OpenAt } from './OpenAt';

const CLASS = { '+': 'p', '-': 'm', ' ': 'o' } as const;

/** 行文本以可打开的位置开头时（如 `SKILL.md:4`、`description`），那一段做成可点的 */
function body(l: DiffLine, skillId?: string): ReactNode {
  const at = l.at;
  if (!at || !skillId || !l.text.startsWith(at.label)) return l.text;
  return (
    <>
      <OpenAt skillId={skillId} at={at}>
        {at.label}
      </OpenAt>
      {l.text.slice(at.label.length)}
    </>
  );
}

/** 逐行 diff：+ 绿、- 红、空格为上下文。行数多时分批显示，容器限高后内部滚动。 */
export function DiffView({ lines, skillId }: { lines: DiffLine[]; skillId?: string }) {
  const { shown, rest, more } = useProgressive(lines, 40);
  return (
    <div className="diff">
      {shown.map((l, i) => (
        <div key={i} className={CLASS[l.sign]}>
          {l.sign === ' ' ? <>&nbsp;</> : l.sign} {body(l, skillId)}
        </div>
      ))}
      <MoreButton rest={rest} onMore={more} />
    </div>
  );
}
