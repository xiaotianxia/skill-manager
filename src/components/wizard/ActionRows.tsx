import { useProgressive } from '../../hooks/useProgressive';
import { useI18n } from '../../i18n/I18nProvider';
import { CheckIcon } from '../common/Icons';
import { MoreButton } from '../common/MoreButton';

export type RowState = '' | 'skipd' | 'ok' | 'run';

export interface Row {
  id: string;
  name: string;
  action: string;
  state: RowState;
}

/** 确认页和执行页共用的清单：每个 skill 对应哪个动作、是否被跳过。条数多时分批显示。 */
export function ActionRows({ rows }: { rows: Row[] }) {
  const { t } = useI18n();
  const { shown, rest, more } = useProgressive(rows, 60);
  return (
    <>
      {shown.map((r) => (
        <div key={r.id} className={`wrow ${r.state || 'chg'}`}>
          {/* 将改动（chg）和已完成（ok）都显示绿色对勾；跳过是虚线空框，执行中是转圈 */}
          <span className="ic">{r.state === 'ok' || r.state === '' ? <CheckIcon /> : null}</span>
          <span className="nm" title={r.name}>
            {r.name}
          </span>
          <span className="ac">{r.state === 'skipd' ? t('w.skip') : r.action}</span>
        </div>
      ))}
      <MoreButton rest={rest} onMore={more} />
    </>
  );
}
